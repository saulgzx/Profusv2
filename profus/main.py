"""
profus/main.py — Loop principal asyncio de Profus v2.

Conecta todos los módulos:
  Sources → Pipeline → Brain → Effects → IPC

Uso:
    python -m profus.main
    python -m profus.main --config config/bot.yaml --route routes/trool_farming.json
"""

from __future__ import annotations

import asyncio
import logging
import signal
import time
from pathlib import Path

logger = logging.getLogger(__name__)


async def run(config_dir: str = "config", route_name: str | None = None) -> None:
    """Función principal del bot v2."""
    from profus.core.event_bus import EventBus
    from profus.config.loader import ConfigLoader
    from profus.domain.state import RuntimeState
    from profus.projection.projector import apply
    from profus.projection.grid_projector import GridConfig, GridProjector
    from profus.projection.map_entity_tracker import MapEntityTracker
    from profus.ingestion.sniffer_adapter import SnifferAdapter, SnifferConfig, FakeSnifferAdapter
    from profus.ingestion.vision_adapter import VisionAdapter, VisionConfig, FakeVisionAdapter
    from profus.coordinators.combat import CombatCoordinator, CombatConfig
    from profus.coordinators.farming import FarmingCoordinator, FarmingConfig, FarmingNavConfig
    from profus.coordinators.navigation import NavigationCoordinator, NavigationConfig
    from profus.coordinators.safety import SafetyCoordinator, SafetyConfig
    from profus.coordinators.banking import BankingCoordinator, BankingConfig
    from profus.combat.sadida_v2 import SadidaProfile
    from profus.executor.action_executor import ActionExecutor, ExecutorConfig
    from profus.ipc.ws_server import WebSocketServer, IPCConfig
    from profus.stats.tracker import StatsTracker

    # ── Cargar config ────────────────────────────────────────────────
    bus = EventBus()
    state = RuntimeState.initial()

    config_loader = ConfigLoader(config_dir, emit=bus.publish)
    cfg = config_loader.load_all()
    config_loader.start_watch()

    # ── State holder ─────────────────────────────────────────────────
    class StateHolder:
        """Mantiene el RuntimeState mutable en este scope."""
        def __init__(self):
            self.current = RuntimeState.initial()

        def update(self, event):
            self.current = apply(self.current, event)

    holder = StateHolder()

    # ── EventBus → StateHolder ───────────────────────────────────────
    async def state_updater(event):
        holder.update(event)

    bus.subscribe_all(state_updater)

    # ── Grid Projector ───────────────────────────────────────────────
    calib = cfg.get("cell_calibration", {})
    grid_config = GridConfig(
        slopes=calib.get("slopes", {}),
        map_origins=calib.get("map_origins", []),
        map_origins_by_fingerprint=calib.get("map_origins_by_fingerprint", {}),
        map_origins_by_map_id=calib.get("map_origins_by_map_id", {}),
    )
    grid = GridProjector(grid_config, emit=bus.publish)

    # ── MapEntityTracker ─────────────────────────────────────────────
    tracker = MapEntityTracker(
        config=cfg,
        emit=bus.publish,
        grid_projector=grid,
    )

    # Suscribir tracker a eventos relevantes
    bus.subscribe("map.actor", lambda e: tracker.on_map_actor(e))
    bus.subscribe("map.loaded", lambda e: tracker.on_map_loaded(e))
    bus.subscribe("char.pods_update", lambda e: tracker.on_pods_update(e))

    # Suscribir grid a eventos relevantes
    bus.subscribe("arena.state", lambda e: grid.on_arena_state(e))
    bus.subscribe("map.loaded", lambda e: grid.on_map_loaded(e))
    bus.subscribe("combat.fighter_moved", lambda e: grid.on_fighter_moved(e))
    bus.subscribe("combat.actor_stats", lambda e: grid.on_actor_stats(e))

    # ── Adapters ─────────────────────────────────────────────────────
    test_mode = cfg.get("bot", {}).get("test_mode", False)

    if test_mode:
        sniffer = FakeSnifferAdapter(emit=bus.publish, events=[])
        vision = FakeVisionAdapter(emit=bus.publish)
        logger.info("Profus v2: modo TEST (sniffer y visión fake)")
    else:
        sniffer_cfg = SnifferConfig(
            debug_mode=cfg.get("bot", {}).get("debug_mode", False),
        )
        sniffer = SnifferAdapter(config=sniffer_cfg, emit=bus.publish)
        vision_cfg = VisionConfig(
            poll_interval_ms=cfg.get("bot", {}).get("vision_poll_ms", 200),
            ui_threshold=cfg.get("bot", {}).get("ui_threshold", 0.85),
        )
        vision = VisionAdapter(config=vision_cfg, emit=bus.publish)

    # ── Coordinadores ────────────────────────────────────────────────
    profile = SadidaProfile()
    combat_coord = CombatCoordinator(
        profile=profile,
        grid=grid,
        config=CombatConfig(
            combat_timeout_s=cfg.get("thresholds", {}).get("combat_timeout_s", 45.0),
        ),
    )

    farming_coord = FarmingCoordinator(
        config=FarmingConfig(
            mode=cfg.get("farming", {}).get("mode", "resource"),
            nav=FarmingNavConfig(
                enabled=True,
                empty_scans_before_move=cfg.get("thresholds", {}).get("empty_scans_before_move", 3),
            ),
        ),
        tracker=tracker,
    )

    nav_coord = NavigationCoordinator(config=NavigationConfig(
        nav_timeout_s=cfg.get("thresholds", {}).get("nav_timeout_s", 30.0),
    ))

    safety_coord = SafetyCoordinator(config=SafetyConfig(
        nav_timeout_s=cfg.get("thresholds", {}).get("nav_timeout_s", 30.0),
        combat_timeout_s=cfg.get("thresholds", {}).get("combat_timeout_s", 45.0),
        hp_flee_threshold_pct=cfg.get("thresholds", {}).get("hp_flee_pct", 20.0),
    ))

    banking_coord = BankingCoordinator(config=BankingConfig(
        trigger_pods_pct=cfg.get("thresholds", {}).get("pods_trigger_pct", 90.0),
    ))

    # ── ActionExecutor ───────────────────────────────────────────────
    executor = ActionExecutor(
        bus=bus,
        config=ExecutorConfig(
            max_actions_per_second=cfg.get("safety", {}).get("max_actions_per_second", 5),
        ),
        dry_run=test_mode,
    )

    # ── IPC Server ───────────────────────────────────────────────────
    ipc_cfg = cfg.get("ipc", {})
    ws_server = WebSocketServer(
        config=IPCConfig(
            host=ipc_cfg.get("host", "localhost"),
            port=ipc_cfg.get("port", 8765),
            token=ipc_cfg.get("token", ""),
        ),
        bus=bus,
        state_getter=lambda: holder.current,
    )

    # ── Stats Tracker ────────────────────────────────────────────────
    stats = StatsTracker(bus=bus)

    # ── Suscribir combat events a CombatCoordinator lifecycle ────────
    async def on_turn_start(event):
        if event.actor_id == holder.current.bot.actor_id:
            combat_coord.on_turn_start()

    async def on_turn_end(event):
        combat_coord.on_turn_end()

    async def on_fight_end(event):
        combat_coord.on_fight_end()

    bus.subscribe("combat.turn_start", on_turn_start)
    bus.subscribe("combat.turn_end", on_turn_end)
    bus.subscribe("combat.fight_end", on_fight_end)

    # ── Arrancar todo ────────────────────────────────────────────────
    await sniffer.start()
    await vision.start()
    await ws_server.start()

    logger.info("Profus v2: sistema arrancado")

    # ── Loop principal ───────────────────────────────────────────────
    try:
        while True:
            current = holder.current

            if current.bot.paused:
                await asyncio.sleep(0.5)
                continue

            # Safety tiene prioridad máxima
            safety_intents = safety_coord.decide(current)
            if safety_intents:
                await executor.execute_batch(safety_intents, current)
                await asyncio.sleep(0.05)
                continue

            # Banking si pods alto
            if banking_coord.should_trigger(current) and not current.bot.state.startswith("unloading_"):
                from profus.domain.events import BotStateChangedEvent
                await bus.publish(BotStateChangedEvent(new_state="unloading_start"))
                await asyncio.sleep(0.1)
                continue

            # Dispatching por modo
            intents = []
            state_name = current.bot.state

            if current.combat.in_combat:
                intents = combat_coord.decide(current)
            elif state_name.startswith("unloading_"):
                intents = banking_coord.decide(current)
            elif state_name == "change_map":
                intents = nav_coord.decide(current)
            else:
                intents = farming_coord.decide(current)

            if intents:
                await executor.execute_batch(intents, current)
            else:
                await asyncio.sleep(0.1)

            # LiveMap snapshot periódico
            await grid.emit_livemap_snapshot()

    except asyncio.CancelledError:
        logger.info("Profus v2: loop cancelado")
    finally:
        await sniffer.stop()
        await vision.stop()
        await ws_server.stop()
        config_loader.stop_watch()
        logger.info("Profus v2: detenido limpiamente")


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Profus v2 Bot")
    parser.add_argument("--config", default="config", help="Directorio de config")
    parser.add_argument("--route", default=None, help="Nombre de ruta activa")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    try:
        asyncio.run(run(config_dir=args.config, route_name=args.route))
    except KeyboardInterrupt:
        logger.info("Profus v2: interrumpido por usuario")


if __name__ == "__main__":
    main()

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
        screen_warp_samples_by_map_id=calib.get("screen_warp_samples_by_map_id", {}),
    )
    grid = GridProjector(grid_config, emit=bus.publish)

    # ── MapEntityTracker ─────────────────────────────────────────────
    tracker = MapEntityTracker(
        config=cfg,
        emit=bus.publish,
        grid_projector=grid,
    )

    # Suscribir tracker a eventos relevantes + registrar entidades en grid para livemap
    def _on_map_actor(event):
        tracker.on_map_actor(event)
        if event.operation == "+" and event.cell_id >= 0:
            # Guardar datos completos para el panel de entidades
            grid.register_map_actor(event.actor_id, {
                "actor_id":       event.actor_id,
                "entity_kind":    event.entity_kind,
                "cell_id":        event.cell_id,
                "direction":      event.direction,
                "template_ids":   list(event.template_ids),
                "mob_signature":  event.mob_signature,
                "total_monsters": event.total_monsters,
                "total_level":    event.total_level,
                "levels":         list(event.levels),
                "sprite_type":    event.sprite_type,
                "extras":         event.extras,
                "raw":            event.raw,
                "operation":      event.operation,
            })
            if event.entity_kind == "mob_group":
                # Mobs = equipo 0 (enemigo, rojo en el mapa)
                grid.register_fighter(
                    fighter_id=event.actor_id,
                    team=0,
                    cell_id=event.cell_id,
                    hp=0,
                    entity_kind="mob_group",
                )
                logger.debug("MAP_ACTOR mob_group registered: actor=%s cell=%s fighters_count=%d",
                             event.actor_id, event.cell_id, len(grid._fighters))
            elif event.entity_kind in {"player", "npc", "other"}:
                player_id = holder.current.bot.actor_id
                if player_id and event.actor_id == player_id:
                    team = 1
                    entity_kind = "player"
                elif event.entity_kind == "npc":
                    team = 3
                    entity_kind = "npc"
                else:
                    team = 2
                    entity_kind = event.entity_kind or "other"
                grid.register_fighter(
                    fighter_id=event.actor_id,
                    team=team,
                    cell_id=event.cell_id,
                    hp=100,
                    entity_kind=entity_kind,
                )
                logger.info("MAP_ACTOR %s→fighter: actor=%s cell=%s team=%d total_fighters=%d",
                            entity_kind, event.actor_id, event.cell_id, team, len(grid._fighters))
        elif event.operation in ("-", "~") or event.cell_id < 0 or event.entity_kind == "removed":
            logger.info("MAP_ACTOR remove: actor=%s kind=%s", event.actor_id, event.entity_kind)
            grid.unregister_actor(event.actor_id)

    bus.subscribe("map.actor", _on_map_actor)
    bus.subscribe("map.loaded", lambda e: tracker.on_map_loaded(e))
    bus.subscribe("char.pods_update", lambda e: tracker.on_pods_update(e))

    # Suscribir grid a eventos relevantes
    bus.subscribe("arena.state", lambda e: grid.on_arena_state(e))
    bus.subscribe("map.loaded", lambda e: grid.on_map_loaded(e))
    bus.subscribe("combat.fighter_moved", lambda e: grid.on_fighter_moved(e))
    bus.subscribe("combat.actor_stats", lambda e: grid.on_actor_stats(e))

    # Registrar fighters en el grid cuando se unen al combate (GJK)
    def _on_join_fighter(event):
        try:
            team = int(event.team_id)
        except (ValueError, TypeError):
            team = 0
        grid.register_fighter(
            fighter_id=event.fighter_id,
            team=team,
            cell_id=event.cell_id,
            entity_kind="fighter",
        )
    bus.subscribe("combat.join_fighter", _on_join_fighter)

    # Inicializar map_data con la raíz del proyecto
    from profus.config.map_data import init as init_map_data
    init_map_data(Path(config_dir).parent if Path(config_dir).name == "config" else Path(config_dir))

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
    def _sniffer_snapshot() -> dict:
        status = sniffer.status()
        return {
            "sniffer_running": status.running,
            "sniffer_packets_captured": status.packets_captured,
            "sniffer_events_emitted": status.events_emitted,
            "sniffer_last_event_ts": status.last_event_ts,
            "sniffer_last_packet_type": status.last_packet_type,
            "sniffer_actor_id": status.actor_id,
            "sniffer_error": status.error,
            "sniffer_recent_events": list(status.recent_events),
        }
    ws_server = WebSocketServer(
        config=IPCConfig(
            host=ipc_cfg.get("host", "localhost"),
            port=ipc_cfg.get("port", 8765),
            token=ipc_cfg.get("token", ""),
        ),
        bus=bus,
        state_getter=lambda: holder.current,
        diagnostics_getter=_sniffer_snapshot,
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

    async def on_ws_command(event):
        if event.key != "ws_command" or not isinstance(event.value, dict):
            return

        payload = dict(event.value)
        command = str(payload.get("command", "") or "")
        params = payload.get("params", {}) or {}

        if command == "save_calibration":
            map_id = holder.current.map.map_id
            origin = grid.current_origin()
            if map_id >= 0 and origin is not None:
                config_loader.save_map_origin(map_id, origin)
                logger.info("Calibration saved for map_id=%s origin=%s", map_id, origin)
            return

        if command == "grid.capture_sample":
            try:
                map_id = int(params.get("map_id", holder.current.map.map_id))
                cell_id = int(params.get("cell_id", -1))
                screen_x = int(params.get("screen_x"))
                screen_y = int(params.get("screen_y"))
            except (TypeError, ValueError):
                logger.warning("Invalid calibration sample payload: %s", params)
                return

            sample = grid.add_screen_warp_sample(
                map_id=map_id,
                cell_id=cell_id,
                screen_x=screen_x,
                screen_y=screen_y,
                actor_id=str(params.get("actor_id", "") or ""),
                entity_kind=str(params.get("entity_kind", "") or ""),
            )
            if sample is not None:
                config_loader.save_screen_warp_sample(map_id, sample)
            return

        if command == "grid.clear_samples":
            try:
                map_id = int(params.get("map_id", holder.current.map.map_id))
            except (TypeError, ValueError):
                logger.warning("Invalid clear_samples payload: %s", params)
                return
            grid.clear_screen_warp_samples(map_id)
            config_loader.clear_screen_warp_samples(map_id)
            logger.info("Calibration samples cleared for map_id=%s", map_id)
            return

        if command == "grid.set_default_origin":
            # Copiar muestras screen_warp del mapa actual como fallback global
            default_samples = grid.set_as_default_samples()
            if default_samples:
                config_loader.save_default_warp_samples(default_samples)
                logger.info("Default warp samples set from map_id=%s (%d samples)", grid._current_map_id, len(default_samples))
            else:
                # Sin muestras suficientes: guardar al menos el origen simple
                origin = grid.current_origin()
                if origin is not None:
                    config_loader.save_default_origin(origin)
                    # Actualizar en memoria para efecto inmediato
                    if grid._config.map_origins:
                        grid._config.map_origins[0] = list(origin)
                    else:
                        grid._config.map_origins.append(list(origin))
                    logger.info("Default origin set to %s for all maps", origin)
                else:
                    logger.warning("grid.set_default_origin: no active origin or samples to save")
            return

    bus.subscribe("bot.flags_update", on_ws_command)

    # ── Arrancar todo ────────────────────────────────────────────────
    await sniffer.start()
    await vision.start()
    await ws_server.start()

    logger.info("=== Profus v2 arrancado — LiveMap task activa ===")

    # ── Tarea independiente: LiveMap snapshot cada 500ms ─────────────
    # Se ejecuta SIEMPRE, sin importar lo que haga el loop principal.
    async def _livemap_task() -> None:
        _last_diag = 0.0
        while True:
            try:
                grid.set_monitor_region(vision.monitor_region())
            except Exception:
                pass
            cur_map_id = holder.current.map.map_id
            all_resources = [
                {
                    "cell_id":       r.cell_id,
                    "resource_name": r.resource_name,
                    "screen_xy":     list(r.screen_xy) if r.screen_xy else [],
                    "available":     r.available,
                }
                for r in tracker._resource_nodes.get(cur_map_id, [])
            ]
            grid.set_resources(all_resources)
            await grid.emit_livemap_snapshot()

            # Log de diagnóstico cada 15s
            now = time.time()
            if now - _last_diag >= 15.0:
                _last_diag = now
                fighter_summary = ", ".join(
                    f"actor={fid} cell={f.cell_id} team={f.team}"
                    for fid, f in list(grid._fighters.items())[:8]
                )
                logger.info(
                    "[LiveMap] map=%d fighters=%d map_actors=%d | %s",
                    cur_map_id, len(grid._fighters), len(grid._map_actors),
                    fighter_summary or "ninguno",
                )
            await asyncio.sleep(0.5)

    livemap_loop = asyncio.create_task(_livemap_task())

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

    except asyncio.CancelledError:
        logger.info("Profus v2: loop cancelado")
    finally:
        livemap_loop.cancel()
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

"""
profus/ingestion/sniffer_adapter.py — Envuelve DofusSniffer de v1 con la interfaz del EventBus.

Protocolo: Dofus Retro 1.x, TCP puerto 443, sin TLS.
Requiere: Npcap instalado + permisos de red (admin en Windows).

IMPORTANTE: Este adapter NO modifica la lógica de parseo de sniffer.py.
Solo cambia la interfaz: en vez de emitir a un queue, llama emit(event).
Toda la lógica de parseo de GTS, GTF, GJK, GM, GIC, GDM, GTM, Ow, etc.
se mantiene idéntica a sniffer.py de v1.

Para tests: usar FakeSnifferAdapter en lugar de SnifferAdapter.
"""

from __future__ import annotations

import asyncio
from collections import deque
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from profus.domain.events import (
    ActorStatsEvent,
    ArenaStateEvent,
    BotEvent,
    FightEndEvent,
    FighterMovedEvent,
    GameActionEvent,
    InfoMsgEvent,
    JoinFighterEvent,
    MapActorEvent,
    MapLoadedEvent,
    MapReadyEvent,
    PaUpdateEvent,
    PlacementEvent,
    PlayerProfileEvent,
    PodsUpdateEvent,
    RawPacketEvent,
    SpellCooldownEvent,
    TurnEndEvent,
    TurnStartEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class SnifferConfig:
    actor_id: str = ""
    debug_mode: bool = False
    port: int = 443
    interface: str = ""          # vacío = auto-detect
    filter_own_packets: bool = True


@dataclass
class SnifferStatus:
    running: bool = False
    packets_captured: int = 0
    events_emitted: int = 0
    last_event_ts: float = 0.0
    error: str = ""
    last_packet_type: str = ""
    actor_id: str = ""
    recent_events: tuple[dict, ...] = ()


class SnifferAdapter:
    """
    Adapter que envuelve DofusSniffer de v1 con la interfaz del EventBus.

    El sniffer v1 emite eventos a un queue interno. Este adapter lee ese queue
    y los convierte a BotEvents tipados que emite vía la función emit().

    En modo debug, también emite RawPacketEvent con el payload crudo.
    """

    def __init__(self, config: SnifferConfig, emit: Callable[[BotEvent], Awaitable[None]]) -> None:
        self._config = config
        self._emit = emit
        self._status = SnifferStatus()
        self._running = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None

        # El DofusSniffer de v1 se importa solo si está disponible
        # En modo test, no se importa (FakeSnifferAdapter lo reemplaza)
        self._sniffer = None
        self._recent_events: deque[dict] = deque(maxlen=40)

    async def start(self) -> None:
        """Idempotente: llamar dos veces no rompe."""
        if self._running:
            logger.debug("SnifferAdapter: ya está corriendo, ignorando start()")
            return
        self._running = True
        self._loop = asyncio.get_running_loop()
        self._status = SnifferStatus(running=True)
        logger.info("SnifferAdapter: iniciando sniffer en puerto %d", self._config.port)
        await self._start_sniffer()

    async def stop(self) -> None:
        """Idempotente: llamar dos veces no rompe."""
        if not self._running:
            return
        self._running = False
        if self._sniffer:
            try:
                self._sniffer.stop()
            except Exception:
                pass
        self._status = SnifferStatus(running=False)
        logger.info("SnifferAdapter: detenido")

    def status(self) -> SnifferStatus:
        packets_captured = self._status.packets_captured
        last_packet_type = self._status.last_packet_type
        actor_id = self._status.actor_id
        if self._sniffer is not None:
            packets_captured = int(getattr(self._sniffer, "packets_captured", packets_captured))
            last_packet_type = str(getattr(self._sniffer, "last_packet_type", last_packet_type))
            actor_id = str(getattr(self._sniffer, "my_actor_id", actor_id))
        return SnifferStatus(
            running=self._running,
            packets_captured=packets_captured,
            events_emitted=self._status.events_emitted,
            last_event_ts=self._status.last_event_ts,
            error=self._status.error,
            last_packet_type=last_packet_type,
            actor_id=actor_id,
            recent_events=tuple(self._recent_events),
        )

    async def _start_sniffer(self) -> None:
        """
        Importa y arranca DofusSniffer nativo (Scapy).
        Requiere Npcap instalado y privilegios de administrador en Windows.
        """
        try:
            from profus.ingestion.dofus_sniffer import DofusSniffer
            self._sniffer = DofusSniffer(
                port=self._config.port,
                interface=self._config.interface or None,
                on_event=self._on_queue_event,
                debug_mode=self._config.debug_mode,
            )
            # Arrancar en hilo separado (Scapy bloquea)
            self._thread = threading.Thread(
                target=self._sniffer_thread,
                daemon=True,
                name="DofusSniffer",
            )
            self._thread.start()
            logger.info("SnifferAdapter: hilo DofusSniffer arrancado en puerto %d", self._config.port)
        except ImportError as e:
            self._status.error = f"DofusSniffer no disponible: {e}"
            logger.warning("SnifferAdapter: %s (usar FakeSnifferAdapter en tests)", self._status.error)
        except Exception as e:
            self._status.error = str(e)
            logger.error("SnifferAdapter: error al iniciar sniffer: %s", e)

    def _sniffer_thread(self) -> None:
        """
        Hilo que lee del queue del sniffer v1 y despacha al event loop.
        El sniffer v1 deposita eventos en un queue interno como dicts con
        claves 'type' y 'data'.
        """
        try:
            self._sniffer.start()  # type: ignore — bloquea hasta stop()
        except Exception as e:
            logger.error("SnifferAdapter: error en hilo sniffer: %s", e)
        finally:
            self._running = False

    def _on_queue_event(self, event_type: str, data: dict) -> None:
        """
        Convierte eventos del queue de v1 a BotEvents tipados.
        Llamado desde el hilo del sniffer, usa asyncio.run_coroutine_threadsafe.
        """
        self._remember_event(event_type, data)
        event = self._map_event(event_type, data)
        if event is None:
            return
        self._status.events_emitted += 1
        self._status.last_event_ts = time.time()
        if self._loop and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._emit(event), self._loop)

    def _remember_event(self, event_type: str, data: dict) -> None:
        self._status.last_packet_type = event_type
        actor_id = str(data.get("actor_id", "") or "")
        if actor_id:
            self._status.actor_id = actor_id
        self._recent_events.append({
            "ts": time.time(),
            "event_type": event_type,
            "summary": self._summarize_event(event_type, data),
        })

    @staticmethod
    def _summarize_event(event_type: str, data: dict) -> str:
        if event_type == "map_loaded":
            return f"map_id={data.get('map_id', -1)} coords={data.get('coords', '')}"
        if event_type in {"turn_start", "turn_end"}:
            return f"actor={data.get('actor_id', '')}"
        if event_type == "actor_stats":
            return (
                f"actor={data.get('actor_id', '')} hp={data.get('hp', 0)} "
                f"pa={data.get('pa', 0)} pm={data.get('pm', 0)} cell={data.get('cell_id', -1)}"
            )
        if event_type == "spell_cooldown":
            return (
                f"spell={data.get('spell_id', 0)} cd={data.get('turns_remaining', 0)} "
                f"actor={data.get('actor_id', '')}"
            )
        if event_type == "map_actor":
            return (
                f"actor={data.get('actor_id', '')} kind={data.get('entity_kind', '')} "
                f"cell={data.get('cell_id', -1)} op={data.get('operation', '')}"
            )
        if event_type == "raw_packet":
            return str(data.get("data", ""))[:120]
        return ", ".join(f"{k}={v}" for k, v in list(data.items())[:4])

    def _map_event(self, event_type: str, data: dict) -> BotEvent | None:
        """
        Mapeo de eventos v1 → v2.

        Preserva todos los fixes de v1:
        - GJK split por "|" (no ";")
        - GTM hp = parts[7] si existe, sino parts[2]
        - Muerte: hp < 0
        """
        ts = time.time()
        match event_type:
            case "turn_start":
                return TurnStartEvent(actor_id=data.get("actor_id", ""), timestamp=ts)
            case "turn_end":
                return TurnEndEvent(actor_id=data.get("actor_id", ""), timestamp=ts)
            case "fight_end":
                return FightEndEvent(raw=data.get("raw", ""), timestamp=ts)
            case "placement":
                return PlacementEvent(raw=data.get("raw", ""), timestamp=ts)
            case "game_action":
                raw_params = data.get("params", "")
                if isinstance(raw_params, str):
                    params_tuple = (raw_params,) if raw_params else ()
                else:
                    params_tuple = tuple(raw_params)
                return GameActionEvent(
                    actor_id=data.get("actor_id", ""),
                    action_id=str(data.get("action_id", "")),
                    params=params_tuple,
                    timestamp=ts,
                )
            case "pa_update":
                return PaUpdateEvent(
                    actor_id=data.get("actor_id", ""),
                    pa=int(data.get("pa", 0)),
                    pm=int(data.get("pm", 0)),
                    timestamp=ts,
                )
            case "pods_update":
                return PodsUpdateEvent(
                    current=int(data.get("current", 0)),
                    max=int(data.get("max", 0)),
                    timestamp=ts,
                )
            case "player_profile":
                return PlayerProfileEvent(
                    actor_id=data.get("actor_id", ""),
                    name=data.get("name", ""),
                    timestamp=ts,
                )
            case "info_msg":
                return InfoMsgEvent(
                    msg_id=str(data.get("msg_id", "")),
                    args=str(data.get("args", "")),
                    timestamp=ts,
                )
            case "join_fighter":
                # GJK: split por "|", NO por ";"
                return JoinFighterEvent(
                    fighter_id=str(data.get("fighter_id", "")),
                    team_id=str(data.get("team_id", "0")),
                    cell_id=int(data.get("cell_id", -1)),
                    timestamp=ts,
                )
            case "fighter_moved":
                return FighterMovedEvent(
                    actor_id=str(data.get("actor_id", "")),
                    cell_id=int(data.get("cell_id", -1)),
                    timestamp=ts,
                )
            case "actor_stats":
                # GTM: hp = parts[7] si existe, sino parts[2]
                return ActorStatsEvent(
                    actor_id=str(data.get("actor_id", "")),
                    hp=int(data.get("hp", 0)),
                    pa=int(data.get("pa", 0)),
                    pm=int(data.get("pm", 0)),
                    cell_id=int(data.get("cell_id", -1)),
                    timestamp=ts,
                )
            case "arena_state":
                # GIC: construir fingerprint con cell_ids ordenados
                fighters_data = data.get("fighters", [])
                cell_ids = sorted(f.get("cell_id", 0) for f in fighters_data)
                fingerprint = ",".join(str(c) for c in cell_ids)
                return ArenaStateEvent(
                    fighters=tuple(fighters_data),
                    fingerprint=fingerprint,
                    timestamp=ts,
                )
            case "map_loaded":
                return MapLoadedEvent(
                    map_id=int(data.get("map_id", -1)),
                    coords=str(data.get("coords", "")),
                    timestamp=ts,
                )
            case "map_ready":
                return MapReadyEvent(timestamp=ts)
            case "map_actor":
                return MapActorEvent(
                    actor_id=str(data.get("actor_id", "")),
                    entity_kind=str(data.get("entity_kind", "other")),
                    cell_id=int(data.get("cell_id", -1)),
                    direction=int(data.get("direction", 0)),
                    template_ids=tuple(data.get("template_ids", [])),
                    mob_signature=str(data.get("mob_signature", "")),
                    total_monsters=int(data.get("total_monsters", 0)),
                    total_level=int(data.get("total_level", 0)),
                    levels=tuple(data.get("levels", [])),
                    leader_template_id=data.get("leader_template_id"),
                    sprite_type=str(data.get("sprite_type", "")),
                    extras=str(data.get("extras", "")),
                    operation=str(data.get("operation", "+")),
                    raw=str(data.get("raw", "")),
                    timestamp=ts,
                )
            case "spell_cooldown":
                return SpellCooldownEvent(
                    actor_id=str(data.get("actor_id", "")),
                    spell_id=int(data.get("spell_id", 0)),
                    turns_remaining=int(data.get("turns_remaining", 0)),
                    timestamp=ts,
                )
            case "raw_packet":
                return None
            case _:
                if self._config.debug_mode:
                    logger.debug("SnifferAdapter: evento desconocido: %s = %s", event_type, data)
                return None


# ---------------------------------------------------------------------------
# FakeSnifferAdapter — para tests (sin Scapy, sin red)
# ---------------------------------------------------------------------------

class FakeSnifferAdapter:
    """
    Emite una lista predefinida de eventos (para tests y modo simulación).
    Mismo contrato de interfaz que SnifferAdapter.

    Uso:
        events = [TurnStartEvent(actor_id="123"), ...]
        fake = FakeSnifferAdapter(emit=bus.publish, events=events)
        await fake.start()
        # Los eventos se emiten en orden, con delay_ms entre cada uno
    """

    def __init__(
        self,
        emit: Callable[[BotEvent], Awaitable[None]],
        events: list[BotEvent] | None = None,
        delay_ms: float = 10.0,
        loop_events: bool = False,
    ) -> None:
        self._emit = emit
        self._events: list[BotEvent] = list(events or [])
        self._delay_ms = delay_ms
        self._loop_events = loop_events
        self._running = False
        self._task: asyncio.Task | None = None
        self._status = SnifferStatus()

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._status = SnifferStatus(running=True)
        self._task = asyncio.create_task(self._emit_loop())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._status = SnifferStatus(running=False)

    def status(self) -> SnifferStatus:
        return SnifferStatus(
            running=self._running,
            events_emitted=self._status.events_emitted,
        )

    def add_event(self, event: BotEvent) -> None:
        """Añade un evento a la cola (útil para tests interactivos)."""
        self._events.append(event)

    def set_events(self, events: list[BotEvent]) -> None:
        """Reemplaza la lista de eventos."""
        self._events = list(events)

    async def emit_now(self, event: BotEvent) -> None:
        """Emite un evento inmediatamente (sin esperar el loop)."""
        await self._emit(event)
        self._status.events_emitted += 1

    async def _emit_loop(self) -> None:
        idx = 0
        events = self._events
        while self._running:
            if idx >= len(events):
                if self._loop_events and events:
                    idx = 0
                else:
                    break
            event = events[idx]
            await self._emit(event)
            self._status.events_emitted += 1
            self._status.last_event_ts = time.time()
            idx += 1
            if self._delay_ms > 0:
                await asyncio.sleep(self._delay_ms / 1000.0)
        self._running = False

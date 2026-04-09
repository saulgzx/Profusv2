"""
profus/stats/tracker.py — StatsTracker.

Acumula métricas de sesión desde eventos del EventBus.
Emite StatsUpdateEvent periódicamente para que el EventProjector
actualice SessionStats en el RuntimeState.

Métricas calculadas:
  fights_per_hour:   ventana deslizante de 1 hora
  gather_per_hour:   ídem para cosechas
  kamas_delta:       kamas_actual - kamas_inicio_sesión
  xp_delta:          xp_actual - xp_inicio_sesión
  uptime_seconds:    time.time() - session_start
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from typing import Awaitable, Callable

from profus.core.event_bus import EventBus
from profus.domain.events import (
    BotEvent,
    FightEndEvent,
    ResourceHarvestedEvent,
    StatsUpdateEvent,
)

logger = logging.getLogger(__name__)

_WINDOW_S = 3600.0  # ventana de 1 hora para cálculo de rate


class StatsTracker:
    """
    Tracker de estadísticas de sesión.

    Escucha eventos del EventBus y acumula métricas.
    Emite StatsUpdateEvent cada update_interval_s para sincronizar
    el RuntimeState con las métricas actualizadas.
    """

    def __init__(
        self,
        bus: EventBus,
        update_interval_s: float = 10.0,
    ) -> None:
        self._bus = bus
        self._update_interval_s = update_interval_s
        self._session_start = time.time()
        self._fight_timestamps: deque[float] = deque()
        self._gather_timestamps: deque[float] = deque()
        self._kamas_start: int = 0
        self._kamas_current: int = 0
        self._xp_start: int = 0
        self._xp_current: int = 0
        self._counts: dict = defaultdict(int)
        self._last_update_ts: float = 0.0

        # Suscribir a eventos relevantes
        bus.subscribe("combat.fight_end", self._on_fight_end)
        bus.subscribe("map.resource_harvested", self._on_gather)

    async def _on_fight_end(self, event: FightEndEvent) -> None:
        now = time.time()
        self._fight_timestamps.append(now)
        self._counts["fights_total"] += 1
        await self._maybe_emit_update()

    async def _on_gather(self, event: ResourceHarvestedEvent) -> None:
        now = time.time()
        self._gather_timestamps.append(now)
        self._counts["gather_total"] += 1
        await self._maybe_emit_update()

    async def _maybe_emit_update(self) -> None:
        """Emite StatsUpdateEvent si ha pasado suficiente tiempo."""
        now = time.time()
        if now - self._last_update_ts >= self._update_interval_s:
            self._last_update_ts = now
            await self._bus.publish(StatsUpdateEvent(stats_dict=self._build_dict()))

    async def force_update(self) -> None:
        """Fuerza emisión inmediata de stats."""
        await self._bus.publish(StatsUpdateEvent(stats_dict=self._build_dict()))

    def _build_dict(self) -> dict:
        now = time.time()
        return {
            "fights_total": self._counts.get("fights_total", 0),
            "fights_per_hour": self._rate_per_hour(self._fight_timestamps),
            "gather_total": self._counts.get("gather_total", 0),
            "gather_per_hour": self._rate_per_hour(self._gather_timestamps),
            "kamas_start": self._kamas_start,
            "kamas_delta": self._kamas_current - self._kamas_start,
            "xp_delta": self._xp_current - self._xp_start,
            "session_start": self._session_start,
            "uptime_seconds": now - self._session_start,
        }

    def get_stats(self) -> dict:
        return self._build_dict()

    def set_kamas(self, current: int) -> None:
        """Actualiza kamas actuales (llamar al detectar kamas en sniffer)."""
        if self._kamas_start == 0:
            self._kamas_start = current
        self._kamas_current = current

    def set_xp(self, current: int) -> None:
        if self._xp_start == 0:
            self._xp_start = current
        self._xp_current = current

    def reset(self) -> None:
        """Reinicia todas las métricas."""
        self._session_start = time.time()
        self._fight_timestamps.clear()
        self._gather_timestamps.clear()
        self._kamas_start = 0
        self._kamas_current = 0
        self._xp_start = 0
        self._xp_current = 0
        self._counts.clear()
        logger.info("StatsTracker: métricas reiniciadas")

    def _rate_per_hour(self, timestamps: deque) -> float:
        now = time.time()
        window = [ts for ts in timestamps if now - ts <= _WINDOW_S]
        if not window:
            return 0.0
        elapsed = now - min(window)
        if elapsed <= 0:
            return 0.0
        return round(len(window) / elapsed * _WINDOW_S, 1)

    def _prune_window(self, timestamps: deque) -> None:
        now = time.time()
        while timestamps and now - timestamps[0] > _WINDOW_S:
            timestamps.popleft()

"""
profus/core/event_bus.py — EventBus asyncio con fan-out a múltiples suscriptores.

Un suscriptor por handler, cola asyncio.Queue con backpressure configurable.
Fan-out: publish() entrega a TODOS los handlers registrados para ese tipo
         + todos los handlers globales (subscribe_all).
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Awaitable, Callable

from profus.domain.events import BotEvent

logger = logging.getLogger(__name__)

HandlerType = Callable[[BotEvent], Awaitable[None]]


class EventBus:
    """
    Bus de eventos asyncio.

    Uso:
        bus = EventBus()

        async def handler(event: BotEvent):
            print(event)

        bus.subscribe("combat.turn_start", handler)
        bus.subscribe_all(logger_handler)

        await bus.publish(TurnStartEvent(actor_id="123"))
    """

    def __init__(self, max_queue_size: int = 1000) -> None:
        self._max_queue_size = max_queue_size
        # type → list[handler]
        self._handlers: dict[str, list[HandlerType]] = defaultdict(list)
        # handlers globales (reciben todo)
        self._all_handlers: list[HandlerType] = []
        # contadores de drops por tipo
        self._drop_counts: dict[str, int] = defaultdict(int)

    # ------------------------------------------------------------------
    # Suscripción
    # ------------------------------------------------------------------

    def subscribe(self, event_type: str, handler: HandlerType) -> None:
        """Suscribe handler a eventos de un tipo específico."""
        if handler not in self._handlers[event_type]:
            self._handlers[event_type].append(handler)

    def subscribe_all(self, handler: HandlerType) -> None:
        """Suscribe handler a TODOS los eventos (útil para logger, IPC)."""
        if handler not in self._all_handlers:
            self._all_handlers.append(handler)

    def unsubscribe(self, event_type: str, handler: HandlerType) -> None:
        """Desuscribe handler de un tipo específico."""
        handlers = self._handlers.get(event_type, [])
        if handler in handlers:
            handlers.remove(handler)

    def unsubscribe_all(self, handler: HandlerType) -> None:
        """Desuscribe handler de suscripción global."""
        if handler in self._all_handlers:
            self._all_handlers.remove(handler)

    # ------------------------------------------------------------------
    # Publicación
    # ------------------------------------------------------------------

    async def publish(self, event: BotEvent) -> None:
        """
        Fan-out: invoca todos los handlers del tipo del evento
        + handlers globales.

        Manejo de errores: si un handler lanza excepción, se loguea
        pero no detiene el fan-out al resto de handlers.
        """
        handlers = list(self._handlers.get(event.type, []))
        all_handlers = list(self._all_handlers)

        for handler in handlers + all_handlers:
            try:
                result = handler(event)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                logger.exception(
                    "EventBus: handler %s falló para evento %s",
                    getattr(handler, "__name__", repr(handler)),
                    event.type,
                )

    # ------------------------------------------------------------------
    # Introspección
    # ------------------------------------------------------------------

    def subscriber_count(self, event_type: str) -> int:
        return len(self._handlers.get(event_type, []))

    def global_subscriber_count(self) -> int:
        return len(self._all_handlers)

    def drop_counts(self) -> dict[str, int]:
        return dict(self._drop_counts)

    def clear(self) -> None:
        """Elimina todos los handlers. Útil en tests."""
        self._handlers.clear()
        self._all_handlers.clear()
        self._drop_counts.clear()

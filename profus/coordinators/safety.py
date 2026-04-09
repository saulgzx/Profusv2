"""
profus/coordinators/safety.py — SafetyCoordinator (Guardian).

Corre en paralelo al loop principal.
Tiene prioridad máxima sobre todos los otros coordinadores.
Detecta estados inválidos y emite correcciones.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from profus.domain.events import BotEvent, BotModeChangedEvent, FlagsUpdateEvent
from profus.domain.state import BotMode, RuntimeState
from profus.executor.intents import ActionIntent, IntentType

logger = logging.getLogger(__name__)


@dataclass
class SafetyConfig:
    nav_timeout_s: float = 30.0
    combat_timeout_s: float = 45.0
    hp_flee_threshold_pct: float = 20.0
    max_stuck_attempts: int = 3
    watchdog_timeout_s: float = 30.0


class SafetyCoordinator:
    """
    Guardian del sistema. Evalúa checks en orden de prioridad.

    P0: OK.png popup → click inmediato (priority=1)
    P1: Stuck detection → recovery
    P2: Combat timeout → forzar end_turn
    P3: HP crítico → usar poción / huir
    """

    def __init__(
        self,
        config: SafetyConfig | None = None,
        emit: Callable[[BotEvent], Awaitable[None]] | None = None,
    ) -> None:
        self._config = config or SafetyConfig()
        self._emit = emit
        self._stuck_attempts: int = 0
        self._last_heartbeat_ts: float = time.time()

    def heartbeat(self) -> None:
        """Llamar periódicamente para resetear el watchdog."""
        self._last_heartbeat_ts = time.time()

    def decide(self, state: RuntimeState) -> list[ActionIntent]:
        """Evalúa todos los checks y retorna intents de mayor prioridad."""
        intents: list[ActionIntent] = []

        # P0: OK.png popup — siempre primero, priority=1
        if state.flags.get("ui_OK_found"):
            pos = tuple(state.flags.get("ui_OK_pos", []))
            if pos:
                return [ActionIntent(
                    type=IntentType.QUICK_CLICK,
                    pos=pos,
                    priority=1,
                    label="safety.dismiss_ok",
                )]

        # No interrumpir durante banking/teleport
        if state.bot.mode in (BotMode.BANKING, BotMode.TELEPORT):
            return []

        # P1: Stuck detection
        if self._is_stuck(state):
            intents += self._recovery_stuck(state)
            if intents:
                return intents

        # P2: Combat timeout
        if self._is_combat_timeout(state):
            return [ActionIntent(
                type=IntentType.QUICK_PRESS_KEY,
                key="space",
                priority=1,
                label="safety.force_end_turn",
            )]

        # P3: HP crítico en combate
        if self._is_hp_critical(state):
            intents += self._handle_hp_critical(state)
            if intents:
                return intents

        return []

    # ------------------------------------------------------------------
    # Checks
    # ------------------------------------------------------------------

    def _is_stuck(self, state: RuntimeState) -> bool:
        if state.bot.state != "change_map":
            return False
        nav = state.flags.get("nav", {})
        last_change = nav.get("last_map_change_ts", 0.0)
        if last_change == 0:
            return False
        return time.time() - last_change > self._config.nav_timeout_s

    def _is_combat_timeout(self, state: RuntimeState) -> bool:
        if not state.combat.in_combat or not state.combat.is_my_turn:
            return False
        turn_start = state.flags.get("turn_start_ts", 0.0)
        if not turn_start:
            return False
        return time.time() - turn_start > self._config.combat_timeout_s

    def _is_hp_critical(self, state: RuntimeState) -> bool:
        if not state.combat.in_combat:
            return False
        if state.char.hp_max <= 0:
            return False
        pct = state.char.hp / state.char.hp_max * 100
        return pct < self._config.hp_flee_threshold_pct

    # ------------------------------------------------------------------
    # Recovery flows
    # ------------------------------------------------------------------

    def _recovery_stuck(self, state: RuntimeState) -> list[ActionIntent]:
        nav = state.flags.get("nav", {})
        self._stuck_attempts += 1
        logger.warning("SafetyCoordinator: stuck detectado (intento %d)", self._stuck_attempts)

        if self._stuck_attempts > self._config.max_stuck_attempts:
            logger.error("SafetyCoordinator: max stuck attempts alcanzado → ERROR")
            self._stuck_attempts = 0
            return [ActionIntent.emit(
                BotModeChangedEvent(new_mode="ERROR", previous_mode=state.bot.mode.value),
                label="safety.max_stuck",
                priority=1,
            )]

        # Intentar dirección alternativa
        last_dir = nav.get("last_direction", "right")
        dirs = ["top", "bottom", "left", "right"]
        alt_dir = dirs[(dirs.index(last_dir) + self._stuck_attempts) % 4]
        logger.info("SafetyCoordinator: intentando dirección alternativa '%s'", alt_dir)

        # Emitir update de nav para que NavigationCoordinator use la nueva dirección
        return [ActionIntent.emit(
            FlagsUpdateEvent(key="nav", value={
                **nav,
                "last_direction": alt_dir,
                "stuck_recovery": True,
                "last_map_change_ts": time.time(),
            }),
            label="safety.stuck_recovery",
            priority=2,
        )]

    def _handle_hp_critical(self, state: RuntimeState) -> list[ActionIntent]:
        logger.warning("SafetyCoordinator: HP crítico (%.0f%%)",
                      state.char.hp / max(state.char.hp_max, 1) * 100)
        # En v2: solo loguear. La acción de poción se configura en el perfil de combate.
        # TODO: Implementar uso de poción desde config cuando esté especificada
        return []

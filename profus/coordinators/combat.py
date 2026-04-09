"""
profus/coordinators/combat.py — CombatCoordinator.

Shell que orquesta el perfil de combate activo.
Verifica invariantes globales antes de delegar al perfil.

INVARIANTES (verificados aquí, nunca en el perfil):
  - NUNCA emitir si not state.combat.in_combat
  - NUNCA emitir si not state.combat.is_my_turn
  - NUNCA emitir si state.combat.my_cell is None  (Issue #4)
  - NUNCA emitir si self._turn_end_sent
  - Combat timeout > 45s → forzar PRESS_KEY("space")
"""

from __future__ import annotations

import time
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from profus.combat.base import CombatContextV2, CombatProfileV2
from profus.domain.state import FighterState, RuntimeState
from profus.executor.intents import ActionIntent, IntentType

if TYPE_CHECKING:
    from profus.projection.grid_projector import GridProjector

logger = logging.getLogger(__name__)

_COMBAT_TIMEOUT_S = 45.0


@dataclass
class CombatConfig:
    combat_timeout_s: float = _COMBAT_TIMEOUT_S
    hp_flee_threshold_pct: float = 20.0


class CombatCoordinator:
    """
    Coordinador de combate. Recibe RuntimeState → retorna list[ActionIntent].
    No hace I/O. No llama pyautogui.
    """

    def __init__(
        self,
        profile: CombatProfileV2,
        grid: "GridProjector",
        config: CombatConfig | None = None,
    ) -> None:
        self._profile = profile
        self._grid = grid
        self._config = config or CombatConfig()
        self._turn_end_sent: bool = False
        self._turn_start_ts: float = 0.0

    def decide(self, state: RuntimeState) -> list[ActionIntent]:
        # ── Invariantes globales ─────────────────────────────────────
        if not state.combat.in_combat:   return []
        if not state.combat.is_my_turn:  return []
        if state.combat.my_cell is None: return []   # Fix Issue #4
        if self._turn_end_sent:          return []

        # ── Combat timeout ───────────────────────────────────────────
        if self._turn_start_ts and time.time() - self._turn_start_ts > self._config.combat_timeout_s:
            logger.warning("CombatCoordinator: timeout de turno — forzando end_turn")
            self._turn_end_sent = True
            return [ActionIntent(
                type=IntentType.QUICK_PRESS_KEY,
                key="space",
                priority=1,
                label="safety.combat_timeout",
            )]

        # ── Delegar al perfil ────────────────────────────────────────
        ctx = self._build_context(state)
        try:
            intents = self._profile.decide(ctx)
        except Exception as e:
            logger.error("CombatCoordinator: error en perfil %s: %s", self._profile.name, e)
            self._turn_end_sent = True
            return [ActionIntent(
                type=IntentType.QUICK_PRESS_KEY,
                key="space",
                priority=1,
                label="safety.profile_error",
            )]

        # Marcar turno como terminado si hay un space al final
        if intents and intents[-1].key == "space":
            self._turn_end_sent = True

        return intents

    def on_turn_start(self) -> None:
        self._turn_end_sent = False
        self._turn_start_ts = time.time()
        self._profile.on_turn_start()

    def on_turn_end(self) -> None:
        self._turn_end_sent = True
        self._turn_start_ts = 0.0
        self._profile.on_turn_end()

    def on_fight_end(self) -> None:
        self._turn_end_sent = False
        self._turn_start_ts = 0.0
        self._profile.on_fight_end()

    def _build_context(self, state: RuntimeState) -> CombatContextV2:
        fighters = state.combat.fighters or {}
        enemies = [f for f in fighters.values() if f.team == 1 and f.alive]
        allies  = [f for f in fighters.values() if f.team == 0 and f.alive]

        self_screen: tuple | None = None
        if state.combat.my_cell is not None:
            self_screen = self._grid.cell_to_screen(state.combat.my_cell)

        return CombatContextV2(
            my_cell=state.combat.my_cell,
            self_screen=self_screen,
            current_pa=state.char.pa,
            current_mp=state.char.pm,
            hp=state.char.hp,
            hp_max=state.char.hp_max,
            turn_number=state.combat.turn_number,
            spell_cooldowns=dict(state.combat.spell_cooldowns or {}),
            buff_flags=dict(state.combat.buff_flags or {}),
            enemies=enemies,
            allies=allies,
            grid=self._grid,
        )

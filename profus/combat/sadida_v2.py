"""
profus/combat/sadida_v2.py — Perfil Sadida v2 (perfil de referencia).

100% sniffer-driven. No usa PNG de estado. No usa pyautogui.
Migrado de src/combat/sadida.py de v1 a la interfaz CombatProfileV2.

Spell IDs confirmados via sniffer en sesión real:
  _SPELL_TEMBLOR            = 181  # PA 2, AoE radio 9, self-target
  _SPELL_VIENTO_ENVENENADO  = 196  # PA 3, AoE radio 9, self-target
  _SPELL_POTENCIA_SILVESTRE = 197  # PA 3, self-target, CD 6 turnos (SC)
  _SPELL_LA_SACRIFICADA     = 189  # PA 3, celda adyacente, CD 3 turnos
  _SPELL_ZARZA              = 183  # PA 4, enemigo en LoS dist<=8, max 2/turno
"""

from __future__ import annotations

from profus.combat.base import CombatContextV2, CombatProfileV2
from profus.executor.intents import ActionIntent, IntentType

# Spell IDs confirmados via sniffer
_SPELL_TEMBLOR            = 181
_SPELL_VIENTO_ENVENENADO  = 196
_SPELL_POTENCIA_SILVESTRE = 197
_SPELL_LA_SACRIFICADA     = 189
_SPELL_ZARZA              = 183

_PA_TEMBLOR    = 2
_PA_VIENTO     = 3
_PA_POTENCIA   = 3
_PA_SACRIFICADA= 3
_PA_ZARZA      = 4
_MAX_ZARZA     = 2


class SadidaProfile(CombatProfileV2):
    """
    Perfil Sadida para Profus v2.

    COMBO 1 (cuando Potencia Silvestre disponible):
      Mover → Temblor (H1) → Viento Envenenado (H2) → Potencia Silvestre (H3) → space

    COMBO 2 (cuando Potencia en cooldown):
      Mover si sin LoS → La Sacrificada (H4) → Zarza x2 (H5) → space
    """
    name = "Sadida"

    def __init__(self) -> None:
        # Estado cross-turn (limpiado en on_fight_end)
        self._h3_pending: bool = False
        self._zarza_casts_this_turn: int = 0
        self._last_combo_turn: int = -999

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def on_turn_start(self) -> None:
        self._zarza_casts_this_turn = 0

    def on_turn_end(self) -> None:
        pass

    def on_fight_end(self) -> None:
        self._h3_pending = False
        self._zarza_casts_this_turn = 0
        self._last_combo_turn = -999

    # ------------------------------------------------------------------
    # Decisión principal
    # ------------------------------------------------------------------

    def decide(self, ctx: CombatContextV2) -> list[ActionIntent]:
        pa = ctx.current_pa
        mp = ctx.current_mp

        # Guard: PA y PM = 0 → Potencia Silvestre activa (turno vacío esperado)
        if pa == 0 and mp == 0:
            return [ActionIntent.quick_key("space", label="sadida.potencia_activa", priority=1)]

        cooldown_197 = ctx.cooldown(_SPELL_POTENCIA_SILVESTRE)
        combo1_ready = (cooldown_197 == 0)

        # ── COMBO 1 ────────────────────────────────────────────────────
        if combo1_ready or self._h3_pending:
            if not ctx.self_screen:
                return [ActionIntent.quick_key("space", label="sadida.no_self_pos")]

            # H3 pendiente del turno anterior
            if self._h3_pending and pa >= _PA_POTENCIA:
                self._h3_pending = False
                return [
                    ActionIntent.quick_key("3", label="sadida.h3_pending"),
                    ActionIntent.quick_click(ctx.self_screen),
                    ActionIntent.wait(300),
                    ActionIntent.quick_key("space"),
                ]

            if combo1_ready:
                intents = self._build_combo1(ctx, pa, mp)
            else:
                intents = []
            intents.append(ActionIntent.quick_key("space", label="sadida.combo1_end"))
            return intents

        # ── COMBO 2 ────────────────────────────────────────────────────
        intents = self._build_combo2(ctx, pa, mp)
        intents.append(ActionIntent.quick_key("space", label="sadida.combo2_end"))
        return intents

    # ------------------------------------------------------------------
    # Builders de combos
    # ------------------------------------------------------------------

    def _build_combo1(self, ctx: CombatContextV2, pa: int, mp: int) -> list[ActionIntent]:
        intents: list[ActionIntent] = []
        self_screen = ctx.self_screen
        assert self_screen is not None

        # Movimiento: maximizar enemigos en radio 9 (AoE)
        if mp > 0 and ctx.enemies:
            from profus.domain.events import FlagsUpdateEvent
            intents.append(ActionIntent.emit(
                FlagsUpdateEvent(key="move_intent", value={"mp": mp, "desired_range": 0}),
                label="sadida.move_aoe",
            ))
            intents.append(ActionIntent.wait(300))

        # H1 Temblor (2 PA)
        if pa >= _PA_TEMBLOR:
            intents += [
                ActionIntent.quick_key("1", label="sadida.h1_temblor"),
                ActionIntent.quick_click(self_screen),
                ActionIntent.wait(400),
            ]
            pa -= _PA_TEMBLOR

        # H2 Viento Envenenado (3 PA)
        if pa >= _PA_VIENTO:
            intents += [
                ActionIntent.quick_key("2", label="sadida.h2_viento"),
                ActionIntent.quick_click(self_screen),
                ActionIntent.wait(400),
            ]
            pa -= _PA_VIENTO

        # H3 Potencia Silvestre (3 PA)
        if pa >= _PA_POTENCIA:
            intents += [
                ActionIntent.quick_key("3", label="sadida.h3_potencia"),
                ActionIntent.quick_click(self_screen),
                ActionIntent.wait(400),
            ]
        else:
            # No alcanza PA: pendiente para el siguiente turno
            self._h3_pending = True

        return intents

    def _build_combo2(self, ctx: CombatContextV2, pa: int, mp: int) -> list[ActionIntent]:
        intents: list[ActionIntent] = []

        if not ctx.enemies or ctx.my_cell is None:
            return intents

        # Verificar si hay target con LoS a distancia <= 8
        has_los_target = any(
            ctx.has_los_to(e.cell_id) and (ctx.distance_to(e.cell_id) or 999) <= 8
            for e in ctx.enemies
        )

        # Movimiento si sin LoS
        if not has_los_target and mp > 0:
            from profus.domain.events import FlagsUpdateEvent
            intents.append(ActionIntent.emit(
                FlagsUpdateEvent(key="move_intent", value={"mp": mp, "desired_range": 8}),
                label="sadida.move_los",
            ))
            intents.append(ActionIntent.wait(300))

        # H4 La Sacrificada (3 PA, si no en cooldown)
        cooldown_189 = ctx.cooldown(_SPELL_LA_SACRIFICADA)
        if pa >= _PA_SACRIFICADA and cooldown_189 == 0:
            target_cell = self._find_sacrificada_cell(ctx)
            if target_cell is not None:
                sacri_pos = ctx.grid.cell_to_screen(target_cell)
                if sacri_pos:
                    intents += [
                        ActionIntent.quick_key("4", label="sadida.h4_sacrificada"),
                        ActionIntent.quick_click(sacri_pos),
                        ActionIntent.wait(400),
                    ]
                    pa -= _PA_SACRIFICADA

        # H5 Zarza (4 PA, max 2/turno, prioriza menor HP con LoS)
        while pa >= _PA_ZARZA and self._zarza_casts_this_turn < _MAX_ZARZA:
            target = self._find_zarza_target(ctx)
            if not target:
                break
            target_pos = ctx.grid.cell_to_screen(target.cell_id)
            if not target_pos:
                break
            intents += [
                ActionIntent.quick_key("5", label=f"sadida.h5_zarza_{self._zarza_casts_this_turn + 1}"),
                ActionIntent.quick_click(target_pos),
                ActionIntent.wait(400),
            ]
            pa -= _PA_ZARZA
            self._zarza_casts_this_turn += 1

        return intents

    # ------------------------------------------------------------------
    # Helpers de targeting
    # ------------------------------------------------------------------

    def _find_sacrificada_cell(self, ctx: CombatContextV2) -> int | None:
        """
        Celda adyacente a my_cell más cercana al enemigo con menor HP.
        Evitar celdas ocupadas por enemigos.
        """
        if not ctx.enemies or ctx.my_cell is None:
            return None

        my_cell = ctx.my_cell
        row = my_cell // 14
        # Offsets isométricos según la fila
        if row % 2 == 0:
            adj_offsets = [-14, 14, -15, 13]
        else:
            adj_offsets = [-14, 14, -13, 15]

        adj_cells = [my_cell + off for off in adj_offsets if 0 <= my_cell + off <= 560]
        occupied = {e.cell_id for e in ctx.enemies}

        # Target: enemigo con menor HP
        target_enemy = min(ctx.enemies, key=lambda e: e.hp)

        best_cell: int | None = None
        best_dist = float("inf")
        for cell in adj_cells:
            if cell in occupied:
                continue
            d = ctx.grid.cell_distance(cell, target_enemy.cell_id)
            if d is not None and d < best_dist:
                best_dist = d
                best_cell = cell
        return best_cell

    def _find_zarza_target(self, ctx: CombatContextV2):
        """
        Enemigo con menor HP en LoS y distancia <= 8 desde my_cell.
        Retorna FighterState o None.
        """
        if ctx.my_cell is None:
            return None
        valid = [
            e for e in ctx.enemies
            if ctx.has_los_to(e.cell_id)
            and (ctx.distance_to(e.cell_id) or 999) <= 8
        ]
        return min(valid, key=lambda e: e.hp) if valid else None

    # ------------------------------------------------------------------
    # Placement
    # ------------------------------------------------------------------

    def placement_score(
        self,
        cell_id: int,
        self_distance: int,
        enemy_distances: list[int],
    ) -> tuple:
        """
        Maximizar enemigos en radio <= 9 (AoE Temblor/Viento).
        Secundariamente: mantenerse lo más lejos posible (Kiteo).
        """
        enemies_in_range = sum(1 for d in enemy_distances if d <= 9)
        closest_dist = min(enemy_distances) if enemy_distances else 999
        return (-enemies_in_range, -closest_dist, self_distance, cell_id)

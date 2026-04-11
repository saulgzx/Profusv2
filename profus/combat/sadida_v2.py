"""
profus/combat/sadida_v2.py — Perfil Sadida v2 (perfil de referencia).

Implementación según prompt_final_sadida_v2.md:
  - U-state (modo arbo): confirmado por sniffer proxy (SC → CD(197) > 0 en siguiente turno)
  - Combo 1: BFS + maximización de enemigos en radio Manhattan 8
  - Posicionamiento óptimo: celda actual > min MP > min dist al grupo > min cell_id
  - La Sacrificada: objetivo celda adyacente al ENEMIGO con posición de lanzamiento P→C
  - Zarza: min HP con LoS, movimiento si necesario, máx 2/turno
  - Shadow state local en Combo 2: effective_cell, remaining_mp, moved

Spell IDs confirmados via sniffer:
  181 Temblor           — PA 2, self-AoE radio 8 Manhattan, CD 5 t, sin LoS
  196 Viento Envenenado — PA 3, self-AoE radio 8 Manhattan, CD 7 t, sin LoS
  197 Potencia Silvestre— PA 3, self-target, CD 11 t hechizo / 4 t modo arbo
  189 La Sacrificada    — PA 3, rango 1-1, LoS, línea recta, CD 2 t
  183 Zarza             — PA 4, rango 1-8, LoS, CD 0 t, máx 2/turno

TODOs explícitos:
  - _bfs_reachable: no excluye celdas no jugables (necesita datos de obstáculos del mapa)
  - _find_sacrificada_setup: TODO línea recta estricta P→C si se confirma por tests en juego
  - Proxy de confirmación de Potencia: usa CD > 0. Si SC packet se pierde, no activa U-state.
"""

from __future__ import annotations

import math
import logging
from collections import deque

from profus.combat.base import CombatContextV2, CombatProfileV2
from profus.executor.intents import ActionIntent

logger = logging.getLogger(__name__)

# ── Spell IDs ─────────────────────────────────────────────────────────────────
_SPELL_TEMBLOR            = 181
_SPELL_VIENTO_ENVENENADO  = 196
_SPELL_POTENCIA_SILVESTRE = 197
_SPELL_LA_SACRIFICADA     = 189
_SPELL_ZARZA              = 183

# ── Costes PA ────────────────────────────────────────────────────────────────
_PA_TEMBLOR     = 2
_PA_VIENTO      = 3
_PA_POTENCIA    = 3
_PA_SACRIFICADA = 3
_PA_ZARZA       = 4

# ── Constantes de combate ─────────────────────────────────────────────────────
_COMBO1_MIN_PA  = 8    # Temblor(2) + Viento(3) + Potencia(3)
_MAX_ZARZA_TURN = 2    # Máximo Zarza por turno
_AOE_RADIUS     = 8    # Radio AoE Temblor/Viento (distancia Manhattan)
_ZARZA_RANGE    = 8    # Rango máximo Zarza (distancia Manhattan)
_U_STATE_TURNS  = 4    # Duración modo arbo en turnos

# ── Constantes del grid ───────────────────────────────────────────────────────
_GRID_COLS    = 14
_GRID_MAX_ROW = 39   # fila máxima (40 filas, 0-indexed)
_GRID_MAX_COL = 13   # columna máxima (14 cols, 0-indexed)
_GRID_MAX_CELL = 559  # última celda válida (40×14 − 1)


class SadidaProfile(CombatProfileV2):
    """
    Perfil Sadida v2. Árbol de decisión por turno:

    1. Resolver confirmación de Potencia Silvestre → activar U-state si CD > 0
    2. Si U-state activo → pasar turno inmediatamente
    3. Si H3 pendiente (de turno anterior) → lanzar H3 y pasar
    4. Evaluar Combo 1: CDs(181,196,197)=0, PA≥8, ≥2 enemigos en radio O turno 1
    5. Si no → Combo 2: La Sacrificada + Zarza×2
    """
    name = "Sadida"

    def __init__(self) -> None:
        # ── U-state (modo arbo) ───────────────────────────────────────────────
        self._wild_power_pending: bool = False   # True: H3 lanzada, esperando SC confirm
        self._is_in_u_state: bool = False        # True: 0 PA/PM, pasar turno
        self._u_state_turns_remaining: int = 0   # decrementado en on_turn_end()

        # ── Retry H3 ─────────────────────────────────────────────────────────
        self._h3_pending: bool = False           # H3 no lanzada por PA insuficiente

        # ── Contadores por turno ──────────────────────────────────────────────
        self._zarza_casts_this_turn: int = 0

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def on_turn_start(self) -> None:
        self._zarza_casts_this_turn = 0

    def on_turn_end(self) -> None:
        """
        Decrementa U-state al FINAL de cada turno.
        El turno en que se lanzó Potencia cuenta como el primer decremento.
        """
        if self._is_in_u_state:
            self._u_state_turns_remaining -= 1
            if self._u_state_turns_remaining <= 0:
                self._is_in_u_state = False
                self._u_state_turns_remaining = 0
                logger.info("SadidaProfile: estado U finalizado — juego normal reanudado")
            else:
                logger.debug(
                    "SadidaProfile: estado U — %d turno(s) restantes",
                    self._u_state_turns_remaining,
                )

    def on_fight_end(self) -> None:
        self._wild_power_pending = False
        self._is_in_u_state = False
        self._u_state_turns_remaining = 0
        self._h3_pending = False
        self._zarza_casts_this_turn = 0

    # ── Decisión principal ───────────────────────────────────────────────────

    def decide(self, ctx: CombatContextV2) -> list[ActionIntent]:
        # ── 1. Confirmación Potencia Silvestre (proxy sniffer via SC) ─────────
        self._resolve_wild_power_confirmation(ctx)

        # ── 2. Estado U activo → pasar turno inmediatamente ───────────────────
        if self._is_in_u_state:
            logger.info(
                "SadidaProfile: estado U activo (%d turnos restantes) → pasar turno",
                self._u_state_turns_remaining,
            )
            return [ActionIntent.quick_key("space", label="sadida.u_state_skip", priority=1)]

        pa = ctx.current_pa
        mp = ctx.current_mp

        # ── 3. H3 pendiente del turno anterior ────────────────────────────────
        if self._h3_pending:
            self._h3_pending = False
            if ctx.self_screen is not None and pa >= _PA_POTENCIA:
                self._wild_power_pending = True
                logger.info("SadidaProfile: H3 pendiente — lanzando Potencia Silvestre")
                return [
                    ActionIntent.quick_key("3", label="sadida.h3_pending"),
                    ActionIntent.quick_click(ctx.self_screen),
                    ActionIntent.wait(400),
                    ActionIntent.quick_key("space", label="sadida.h3_pending_end"),
                ]
            else:
                logger.warning(
                    "SadidaProfile: H3 pendiente abortado (PA=%d, self_screen=%s)",
                    pa, ctx.self_screen,
                )
                return [ActionIntent.quick_key("space", label="sadida.h3_pending_abort")]

        # ── 4. Evaluar viabilidad de Combo 1 ──────────────────────────────────
        combo1_legal = (
            pa >= _COMBO1_MIN_PA
            and ctx.cooldown(_SPELL_TEMBLOR) == 0
            and ctx.cooldown(_SPELL_VIENTO_ENVENENADO) == 0
            and ctx.cooldown(_SPELL_POTENCIA_SILVESTRE) == 0
            and ctx.self_screen is not None
        )

        if combo1_legal:
            best_cell, enemy_count = self._find_combo1_best_cell(ctx, mp)

            # Usar Combo 1 si afecta ≥2 enemigos, o si es turno 1 (con ≥1)
            use_combo1 = enemy_count >= 1 and (
                enemy_count >= 2 or ctx.turn_number == 1
            )

            if use_combo1:
                logger.info(
                    "SadidaProfile: Combo 1 → celda=%s, enemigos_en_radio=%d",
                    best_cell, enemy_count,
                )
                intents = self._build_combo1(ctx, pa, mp, best_cell or ctx.my_cell)
            else:
                logger.info(
                    "SadidaProfile: Combo 1 solo afecta %d enemigo(s) y no es turno 1 → Combo 2",
                    enemy_count,
                )
                intents = self._build_combo2(ctx, pa, mp)
        else:
            _cd_t = ctx.cooldown(_SPELL_TEMBLOR)
            _cd_v = ctx.cooldown(_SPELL_VIENTO_ENVENENADO)
            _cd_p = ctx.cooldown(_SPELL_POTENCIA_SILVESTRE)
            if pa < _COMBO1_MIN_PA:
                logger.info("SadidaProfile: INSUFFICIENT_AP — Combo 1 (PA=%d < %d) → Combo 2", pa, _COMBO1_MIN_PA)
            else:
                logger.info(
                    "SadidaProfile: SPELL_ON_COOLDOWN — Combo 1 no viable "
                    "(Temblor=%d, Viento=%d, Potencia=%d) → Combo 2",
                    _cd_t, _cd_v, _cd_p,
                )
            intents = self._build_combo2(ctx, pa, mp)

        intents.append(ActionIntent.quick_key("space", label="sadida.end_turn"))
        return intents

    # ── U-State: confirmación ────────────────────────────────────────────────

    def _resolve_wild_power_confirmation(self, ctx: CombatContextV2) -> None:
        """
        Sniffer proxy: si SC(197) fue recibido, ctx.cooldown(197) > 0 en el turno siguiente.
        Si confirmado → activa U-state (4 turnos).
        Si no → SERVER_STATE_MISMATCH — no activar U-state.
        """
        if not self._wild_power_pending:
            return
        self._wild_power_pending = False
        cd = ctx.cooldown(_SPELL_POTENCIA_SILVESTRE)
        if cd > 0:
            self._is_in_u_state = True
            self._u_state_turns_remaining = _U_STATE_TURNS
            logger.info(
                "SadidaProfile: Potencia Silvestre confirmada (CD=%d) → estado U activado (%d turnos)",
                cd, _U_STATE_TURNS,
            )
        else:
            logger.warning(
                "SadidaProfile: SERVER_STATE_MISMATCH — Potencia Silvestre sin confirmar "
                "(CD=0 aún presente). No se activa estado U."
            )

    # ── Combo 1 ──────────────────────────────────────────────────────────────

    def _find_combo1_best_cell(
        self, ctx: CombatContextV2, mp: int
    ) -> tuple[int | None, int]:
        """
        BFS desde my_cell con los PM disponibles.
        Retorna (mejor_celda, enemigos_en_radio_8) usando desempate determinista:
          1. mayor cantidad de enemigos en radio 8 (Manhattan)
          2. celda actual (preferida sobre moverse si igual count)
          3. menor coste MP
          4. menor distancia euclídea al centro del grupo de enemigos
          5. menor cell_id
        """
        if ctx.my_cell is None or not ctx.enemies:
            return (ctx.my_cell, 0)

        alive_enemies = [e for e in ctx.enemies if e.alive]
        if not alive_enemies:
            return (ctx.my_cell, 0)

        occupied = self._get_occupied_cells(ctx)
        reachable = self._bfs_reachable(ctx.my_cell, mp, occupied)
        group_center = self._group_center(alive_enemies)

        best_cell: int = ctx.my_cell
        best_count: int = 0
        best_key: tuple | None = None

        for cell, mp_cost in reachable.items():
            count = self._count_enemies_in_radius(cell, alive_enemies, _AOE_RADIUS, ctx.grid)
            is_other = 0 if cell == ctx.my_cell else 1   # 0 = celda actual (prioridad)
            euclid   = self._euclid_to_center(cell, group_center)
            key = (-count, is_other, mp_cost, euclid, cell)
            if best_key is None or key < best_key:
                best_key  = key
                best_cell = cell
                best_count = count

        return (best_cell, best_count)

    def _build_combo1(
        self, ctx: CombatContextV2, pa: int, mp: int, target_cell: int
    ) -> list[ActionIntent]:
        intents: list[ActionIntent] = []
        self_screen = ctx.self_screen  # garantizado no-None (combo1_legal lo verifica)

        # Movimiento hacia la celda óptima (solo si no enganchado)
        if target_cell != ctx.my_cell and mp > 0:
            if self._is_tackled(ctx):
                logger.info(
                    "SadidaProfile: enganchado por enemigo adyacente → "
                    "Combo 1 desde celda actual %d (óptima era %d)",
                    ctx.my_cell, target_cell,
                )
            else:
                move_pos = ctx.grid.cell_to_screen(target_cell)
                if move_pos:
                    intents += [
                        ActionIntent.quick_click(move_pos, label="sadida.move_combo1"),
                        ActionIntent.wait(600, label="sadida.move_combo1_wait"),
                    ]
                    self_screen = move_pos   # AoE se lanza desde la celda de destino
                else:
                    logger.warning(
                        "SadidaProfile: NO_REACHABLE_CELL — sin posición en pantalla para celda %d",
                        target_cell,
                    )

        if self_screen is None:
            logger.warning("SadidaProfile: sin posición de pantalla para AoE — abortando Combo 1")
            return intents

        # H1 Temblor (PA 2, self-AoE radio 8, CD 5, sin LoS requerido)
        if pa >= _PA_TEMBLOR:
            intents += [
                ActionIntent.quick_key("1", label="sadida.h1_temblor"),
                ActionIntent.quick_click(self_screen),
                ActionIntent.wait(600),
            ]
            pa -= _PA_TEMBLOR
        else:
            logger.warning("SadidaProfile: INSUFFICIENT_AP — H1 Temblor (PA=%d)", pa)

        # H2 Viento Envenenado (PA 3, self-AoE radio 8, CD 7, sin LoS requerido)
        if pa >= _PA_VIENTO:
            intents += [
                ActionIntent.quick_key("2", label="sadida.h2_viento"),
                ActionIntent.quick_click(self_screen),
                ActionIntent.wait(600),
            ]
            pa -= _PA_VIENTO
        else:
            logger.warning("SadidaProfile: INSUFFICIENT_AP — H2 Viento Envenenado (PA=%d)", pa)

        # H3 Potencia Silvestre (PA 3, self-target, CD 11 hechizo / 4 arbo)
        if pa >= _PA_POTENCIA:
            intents += [
                ActionIntent.quick_key("3", label="sadida.h3_potencia"),
                ActionIntent.quick_click(self_screen),
                ActionIntent.wait(400),
            ]
            self._wild_power_pending = True
            logger.info(
                "SadidaProfile: H3 Potencia Silvestre emitida — esperando confirmación SC del sniffer"
            )
        else:
            self._h3_pending = True
            logger.warning(
                "SadidaProfile: INSUFFICIENT_AP — H3 Potencia (PA=%d < %d) → "
                "pendiente para el siguiente turno",
                pa, _PA_POTENCIA,
            )

        return intents

    # ── Combo 2 ──────────────────────────────────────────────────────────────

    def _build_combo2(self, ctx: CombatContextV2, pa: int, mp: int) -> list[ActionIntent]:
        intents: list[ActionIntent] = []
        alive_enemies = [e for e in ctx.enemies if e.alive]

        if not alive_enemies or ctx.my_cell is None:
            return intents

        # Shadow state: posición efectiva y MP restante (se actualiza con cada movimiento)
        effective_cell: int = ctx.my_cell
        remaining_mp: int = mp
        moved: bool = False   # bloqueo: solo un movimiento por turno

        # ── H4 La Sacrificada (PA 3, rango 1-1, LoS, CD 2) ──────────────────
        cd_sacri = ctx.cooldown(_SPELL_LA_SACRIFICADA)
        if pa >= _PA_SACRIFICADA and cd_sacri == 0:
            sacri_result = self._find_sacrificada_setup(ctx, effective_cell, remaining_mp)
            if sacri_result is not None:
                cast_from, cast_on = sacri_result
                # Mover a posición de lanzamiento (si es distinta y no se movió ya)
                if cast_from != effective_cell and not moved:
                    move_pos = ctx.grid.cell_to_screen(cast_from)
                    if move_pos:
                        intents += [
                            ActionIntent.quick_click(move_pos, label="sadida.move_sacrificada"),
                            ActionIntent.wait(600, label="sadida.move_sacrificada_wait"),
                        ]
                        mp_used = ctx.grid.cell_distance(effective_cell, cast_from) or 0
                        remaining_mp = max(0, remaining_mp - mp_used)
                        effective_cell = cast_from
                        moved = True
                # Lanzar La Sacrificada
                sacri_screen = ctx.grid.cell_to_screen(cast_on)
                if sacri_screen:
                    intents += [
                        ActionIntent.quick_key("4", label="sadida.h4_sacrificada"),
                        ActionIntent.quick_click(sacri_screen),
                        ActionIntent.wait(500),
                    ]
                    pa -= _PA_SACRIFICADA
                    logger.debug(
                        "SadidaProfile: H4 La Sacrificada → cast_from=%d, doll_en=%d",
                        effective_cell, cast_on,
                    )
            else:
                logger.info(
                    "SadidaProfile: NO_FREE_SUMMON_CELL / NO_REACHABLE_CAST_POSITION "
                    "— La Sacrificada omitida"
                )
        elif cd_sacri > 0:
            logger.debug("SadidaProfile: SPELL_ON_COOLDOWN — La Sacrificada (CD=%d)", cd_sacri)
        elif pa < _PA_SACRIFICADA:
            logger.debug("SadidaProfile: INSUFFICIENT_AP — La Sacrificada (PA=%d)", pa)

        # ── H5 Zarza ×2 (PA 4, LoS, rango 1-8, máx 2/turno) ────────────────
        first_zarza_cell: int | None = None   # posición desde la que se lanzó el 1.° Zarza

        while pa >= _PA_ZARZA and self._zarza_casts_this_turn < _MAX_ZARZA_TURN:

            if self._zarza_casts_this_turn == 0:
                # ── 1.° Zarza: buscar target + posible movimiento ─────────────
                zarza_mp = remaining_mp if not moved else 0
                zarza_result = self._find_zarza_setup(ctx, effective_cell, zarza_mp)

                if zarza_result is None:
                    logger.info(
                        "SadidaProfile: NO_LINE_OF_SIGHT — sin target válido para Zarza #1"
                    )
                    break

                zarza_move_to, zarza_target = zarza_result

                # Mover para Zarza (solo si no se movió ya)
                if zarza_move_to != effective_cell:
                    if not moved:
                        move_pos = ctx.grid.cell_to_screen(zarza_move_to)
                        if move_pos:
                            intents += [
                                ActionIntent.quick_click(move_pos, label="sadida.move_zarza"),
                                ActionIntent.wait(600, label="sadida.move_zarza_wait"),
                            ]
                            mp_used = ctx.grid.cell_distance(effective_cell, zarza_move_to) or 0
                            remaining_mp = max(0, remaining_mp - mp_used)
                            effective_cell = zarza_move_to
                            moved = True
                    else:
                        # Ya se movió antes — buscar target desde posición actual
                        alt = self._find_zarza_target_from(effective_cell, ctx)
                        if alt is None:
                            logger.info(
                                "SadidaProfile: NO_LINE_OF_SIGHT — Zarza #1 no posible "
                                "desde posición efectiva %d",
                                effective_cell,
                            )
                            break
                        zarza_target = alt

                # Registrar posición del 1.° Zarza y emitir intents
                first_zarza_cell = effective_cell
                target_screen = ctx.grid.cell_to_screen(zarza_target.cell_id)
                if target_screen is None:
                    break

                intents += [
                    ActionIntent.quick_key("5", label="sadida.h5_zarza_1"),
                    ActionIntent.quick_click(target_screen),
                    ActionIntent.wait(500),
                ]
                pa -= _PA_ZARZA
                self._zarza_casts_this_turn += 1
                logger.debug(
                    "SadidaProfile: H5 Zarza #1 → actor=%s HP=%d cell=%d",
                    zarza_target.id, zarza_target.hp, zarza_target.cell_id,
                )

            else:
                # ── 2.° Zarza: desde first_zarza_cell, nuevo target min HP ───
                assert first_zarza_cell is not None  # garantizado si zarza_casts == 1
                zarza_target2 = self._find_zarza_target_from(first_zarza_cell, ctx)
                if zarza_target2 is None:
                    logger.info(
                        "SadidaProfile: NO_LINE_OF_SIGHT — Zarza #2 no posible desde celda %d",
                        first_zarza_cell,
                    )
                    break

                target_screen = ctx.grid.cell_to_screen(zarza_target2.cell_id)
                if target_screen is None:
                    break

                intents += [
                    ActionIntent.quick_key("5", label="sadida.h5_zarza_2"),
                    ActionIntent.quick_click(target_screen),
                    ActionIntent.wait(500),
                ]
                pa -= _PA_ZARZA
                self._zarza_casts_this_turn += 1
                logger.debug(
                    "SadidaProfile: H5 Zarza #2 → actor=%s HP=%d cell=%d",
                    zarza_target2.id, zarza_target2.hp, zarza_target2.cell_id,
                )

        return intents

    # ── Targeting: La Sacrificada ─────────────────────────────────────────────

    def _find_sacrificada_setup(
        self,
        ctx: CombatContextV2,
        from_cell: int,
        mp: int,
    ) -> tuple[int, int] | None:
        """
        Encuentra (posición_de_lanzamiento P, celda_objetivo C) para La Sacrificada.

        Cadena: personaje en P → lanza hechizo sobre C (dist(P,C)=1, LoS P→C)
                C está adyacente al enemigo objetivo (dist(C,E)=1)

        Objetivo: enemigo con menor HP.

        Orden de evaluación determinista:
          1. min coste MP para llegar a P desde from_cell
          2. min distancia from_cell → P
          3. min cell_id de C

        TODO: filtrar celdas no jugables (requiere datos de obstáculos del mapa).
        TODO: validar línea recta estricta P→C si se confirma necesaria en juego real.
        """
        if not ctx.enemies or from_cell < 0:
            return None

        target_enemy = min(ctx.enemies, key=lambda e: e.hp)
        occupied = self._get_occupied_cells(ctx)

        # Celdas candidatas C: 4 ortogonales adyacentes al enemigo, libres
        c_candidates = [
            c for c in self._orthogonal_adjacent(target_enemy.cell_id)
            if c not in occupied
            # TODO: and _is_walkable(c)
        ]

        if not c_candidates:
            logger.debug(
                "SadidaProfile: NO_FREE_SUMMON_CELL — ninguna celda libre adyacente al enemigo %s",
                target_enemy.id,
            )
            return None

        # BFS desde from_cell para encontrar posiciones de lanzamiento P
        reachable = self._bfs_reachable(from_cell, mp, occupied)
        reachable.setdefault(from_cell, 0)   # siempre incluir posición actual (coste 0)

        results: list[tuple[int, int, int, int]] = []  # (mp_cost, dist_P, cell_C, cell_P)

        for C in c_candidates:
            for P in self._orthogonal_adjacent(C):
                if P not in reachable:
                    continue
                if P in occupied and P != from_cell:
                    continue
                # Verificar LoS desde P a C (range 1 siempre tiene LoS salvo obstáculo)
                if not ctx.grid.has_line_of_sight(P, C):
                    continue
                mp_cost  = reachable[P]
                dist_to_p = ctx.grid.cell_distance(from_cell, P) or 0
                results.append((mp_cost, dist_to_p, C, P))

        if not results:
            return None

        results.sort(key=lambda r: (r[0], r[1], r[2]))
        _, _, best_C, best_P = results[0]
        return (best_P, best_C)

    # ── Targeting: Zarza ─────────────────────────────────────────────────────

    def _find_zarza_setup(
        self,
        ctx: CombatContextV2,
        from_cell: int,
        mp: int,
    ) -> tuple[int, object] | None:
        """
        Encuentra (celda_de_disparo, enemigo_objetivo) para el 1.° Zarza.
        Primero desde from_cell sin movimiento. Si no es posible, busca
        celda reachable con LoS al objetivo de menor coste.

        Returns (move_to_cell, target_enemy) o None.
        """
        # Sin movimiento
        t = self._find_zarza_target_from(from_cell, ctx)
        if t is not None:
            return (from_cell, t)

        if mp <= 0:
            return None

        # Con movimiento: BFS + mejor celda con LoS al menor HP disponible
        occupied = self._get_occupied_cells(ctx)
        reachable = self._bfs_reachable(from_cell, mp, occupied)

        best: tuple | None = None   # (mp_cost, dist, cell, target)
        for cell, mp_cost in reachable.items():
            if cell == from_cell:
                continue
            t = self._find_zarza_target_from(cell, ctx)
            if t is None:
                continue
            dist = ctx.grid.cell_distance(from_cell, cell) or 0
            if best is None or (mp_cost, dist, cell) < (best[0], best[1], best[2]):
                best = (mp_cost, dist, cell, t)

        if best is None:
            return None
        return (best[2], best[3])

    def _find_zarza_target_from(
        self,
        from_cell: int,
        ctx: CombatContextV2,
    ) -> object | None:
        """
        Enemigo vivo con menor HP en LoS y distancia Manhattan 1–8 desde from_cell.
        Desempate: menor distancia, luego menor cell_id.
        """
        valid = [
            e for e in ctx.enemies
            if e.alive
            and ctx.grid.has_line_of_sight(from_cell, e.cell_id)
            and 1 <= (ctx.grid.cell_distance(from_cell, e.cell_id) or 0) <= _ZARZA_RANGE
        ]
        if not valid:
            return None
        return min(
            valid,
            key=lambda e: (
                e.hp,
                ctx.grid.cell_distance(from_cell, e.cell_id) or 999,
                e.cell_id,
            ),
        )

    # ── Helpers de grid ──────────────────────────────────────────────────────

    def _bfs_reachable(
        self, from_cell: int, mp: int, occupied: set[int]
    ) -> dict[int, int]:
        """
        BFS en 4 direcciones ortogonales desde from_cell hasta mp pasos.
        Excluye celdas en `occupied` y fuera del grid (0–559).
        TODO: excluir celdas no jugables cuando estén disponibles (mapa de obstáculos).
        Returns {cell_id: coste_MP}.
        """
        reachable: dict[int, int] = {from_cell: 0}
        if mp <= 0:
            return reachable
        queue: deque[tuple[int, int]] = deque([(from_cell, 0)])
        while queue:
            cell, cost = queue.popleft()
            if cost >= mp:
                continue
            for nb in self._orthogonal_adjacent(cell):
                if nb in reachable or nb in occupied:
                    continue
                reachable[nb] = cost + 1
                queue.append((nb, cost + 1))
        return reachable

    def _orthogonal_adjacent(self, cell_id: int) -> list[int]:
        """
        4 celdas ortogonalmente adyacentes, respetando límites del grid 14×40.
        Norte: −14, Sur: +14, Oeste: −1, Este: +1
        """
        row, col = divmod(cell_id, _GRID_COLS)
        result: list[int] = []
        if row > 0:              result.append(cell_id - _GRID_COLS)
        if row < _GRID_MAX_ROW:  result.append(cell_id + _GRID_COLS)
        if col > 0:              result.append(cell_id - 1)
        if col < _GRID_MAX_COL:  result.append(cell_id + 1)
        return result

    def _get_occupied_cells(self, ctx: CombatContextV2) -> set[int]:
        """Celdas ocupadas por enemigos y aliados (bloqueadas para el BFS)."""
        cells: set[int] = set()
        for e in ctx.enemies:
            cells.add(e.cell_id)
        for a in ctx.allies:
            cells.add(a.cell_id)
        return cells

    def _count_enemies_in_radius(
        self,
        cell: int,
        enemies: list,
        radius: int,
        grid,
    ) -> int:
        """Enemigos vivos dentro de distancia Manhattan `radius` desde `cell`."""
        count = 0
        for e in enemies:
            if not e.alive:
                continue
            d = grid.cell_distance(cell, e.cell_id)
            if d is not None and d <= radius:
                count += 1
        return count

    def _group_center(self, enemies: list) -> tuple[float, float]:
        """Centro de masa (row, col) de todos los enemigos vivos."""
        alive = [e for e in enemies if e.alive]
        if not alive:
            return (20.0, 7.0)   # centro del grid como fallback
        rows = [e.cell_id // _GRID_COLS for e in alive]
        cols = [e.cell_id % _GRID_COLS for e in alive]
        return (sum(rows) / len(rows), sum(cols) / len(cols))

    def _euclid_to_center(self, cell: int, center: tuple[float, float]) -> float:
        """Distancia euclídea de `cell` al centro del grupo en espacio (row, col)."""
        r, c = divmod(cell, _GRID_COLS)
        return math.sqrt((r - center[0]) ** 2 + (c - center[1]) ** 2)

    def _is_tackled(self, ctx: CombatContextV2) -> bool:
        """True si hay un enemigo vivo a distancia Manhattan ≤ 1 (enganchado)."""
        if ctx.my_cell is None:
            return False
        for e in ctx.enemies:
            if not e.alive:
                continue
            d = ctx.grid.cell_distance(ctx.my_cell, e.cell_id)
            if d is not None and d <= 1:
                return True
        return False

    # ── Placement ────────────────────────────────────────────────────────────

    def placement_score(
        self,
        cell_id: int,
        self_distance: int,
        enemy_distances: list[int],
    ) -> tuple:
        """
        Score de colocación antes del combate.
        Maximizar enemigos en radio AoE (≤8). Desempate: más lejos del más cercano.
        Menor score = mejor celda (se usa con min()).
        """
        enemies_in_range = sum(1 for d in enemy_distances if d <= _AOE_RADIUS)
        closest = min(enemy_distances) if enemy_distances else 999
        return (-enemies_in_range, -closest, self_distance, cell_id)

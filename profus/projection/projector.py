"""
profus/projection/projector.py — EventProjector puro.

apply(state, event) → new_state

REGLAS ABSOLUTAS:
  1. NUNCA mutar el state existente. Usar dataclasses.replace() siempre.
  2. NUNCA hacer I/O (no archivos, no network, no sleep).
  3. Si el evento tiene tipo desconocido, guardarlo en flags["unknown_events"].
  4. Mantener schema_version intacto.
  5. Si state.bot.actor_id no está set y llega PlayerProfileEvent → set actor_id.
  6. Muerte en Dofus: hp < 0 (no hp <= 0) → FighterState.alive = False.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from profus.domain.events import (
    ActorStatsEvent,
    ArenaStateEvent,
    BotEvent,
    BotModeChangedEvent,
    BotStateChangedEvent,
    CombatState,
    FighterMovedEvent,
    FightEndEvent,
    FlagsUpdateEvent,
    GameActionEvent,
    GridCalibratedEvent,
    GridCalibrationFailedEvent,
    JoinFighterEvent,
    LiveMapSnapshotEvent,
    MapLoadedEvent,
    MapReadyEvent,
    PaUpdateEvent,
    PlacementEvent,
    PlayerProfileEvent,
    PodsUpdateEvent,
    ResourceDetectedEvent,
    SelfPositionEvent,
    SpellCooldownEvent,
    StatsUpdateEvent,
    TurnEndEvent,
    TurnStartEvent,
    UIElementEvent,
)
from profus.domain.state import (
    BotMode,
    BotState,
    CharState,
    CombatState,
    FighterState,
    MapState,
    RuntimeState,
    SessionStats,
)

# ---------------------------------------------------------------------------
# Punto de entrada principal
# ---------------------------------------------------------------------------

def apply(state: RuntimeState, event: BotEvent) -> RuntimeState:
    """
    Función pura: aplica un evento al estado y retorna el nuevo estado.
    Determinista: mismo input → mismo output siempre.
    """
    handler = _HANDLERS.get(event.type)
    if handler:
        return handler(state, event)

    # Evento desconocido: preservar en flags
    unknown: list = list(state.flags.get("unknown_events", []))
    if event.type not in unknown:
        unknown.append(event.type)
    return replace(state, flags={**state.flags, "unknown_events": unknown[-50:]})


# ---------------------------------------------------------------------------
# Handlers individuales
# ---------------------------------------------------------------------------

def _apply_turn_start(state: RuntimeState, event: TurnStartEvent) -> RuntimeState:
    is_my_turn = (event.actor_id == state.bot.actor_id) if state.bot.actor_id else False
    new_combat = replace(state.combat, is_my_turn=is_my_turn)
    new_flags = {**state.flags, "turn_start_ts": event.timestamp}
    return replace(state, combat=new_combat, flags=new_flags)


def _apply_turn_end(state: RuntimeState, event: TurnEndEvent) -> RuntimeState:
    new_combat = replace(state.combat, is_my_turn=False)
    return replace(state, combat=new_combat)


def _apply_fight_end(state: RuntimeState, event: FightEndEvent) -> RuntimeState:
    # Limpiar estado de combate completamente
    new_combat = CombatState()
    # Restaurar estado anterior al combate
    combat_origin = state.flags.get("combat_origin", "scan")
    new_bot = replace(state.bot, mode=BotMode.FARMING, state=combat_origin)
    new_flags = {k: v for k, v in state.flags.items()
                 if k not in ("turn_start_ts", "combat_origin")}
    return replace(state, bot=new_bot, combat=new_combat, flags=new_flags)


def _apply_placement(state: RuntimeState, event: PlacementEvent) -> RuntimeState:
    new_combat = replace(state.combat, placement_phase=True, in_combat=True)
    return replace(state, combat=new_combat)


def _apply_join_fighter(state: RuntimeState, event: JoinFighterEvent) -> RuntimeState:
    fighters = dict(state.combat.fighters or {})
    team = int(event.team_id) if event.team_id.isdigit() else 0
    fighters[event.fighter_id] = FighterState(
        id=event.fighter_id,
        team=team,
        cell_id=event.cell_id,
        alive=True,
        hp=0,
    )
    new_combat = replace(state.combat, fighters=fighters, in_combat=True)
    return replace(state, combat=new_combat)


def _apply_fighter_moved(state: RuntimeState, event: FighterMovedEvent) -> RuntimeState:
    fighters = dict(state.combat.fighters or {})
    if event.actor_id in fighters:
        existing = fighters[event.actor_id]
        fighters[event.actor_id] = replace(existing, cell_id=event.cell_id)
    new_combat = replace(state.combat, fighters=fighters)
    # Si el actor que se mueve es el bot, actualizar my_cell también
    if state.bot.actor_id and event.actor_id == state.bot.actor_id:
        new_combat = replace(new_combat, my_cell=event.cell_id)
    return replace(state, combat=new_combat)


def _apply_actor_stats(state: RuntimeState, event: ActorStatsEvent) -> RuntimeState:
    """
    CRÍTICO (fix Issue #4): si my_cell is None Y actor_id == bot.actor_id
    → actualizar my_cell inmediatamente.
    Muerte: hp < 0 (no hp <= 0).
    """
    fighters = dict(state.combat.fighters or {})
    alive = event.hp >= 0  # hp < 0 = muerto en Dofus Retro
    fighters[event.actor_id] = FighterState(
        id=event.actor_id,
        team=fighters[event.actor_id].team if event.actor_id in fighters else 0,
        cell_id=event.cell_id,
        screen_xy=fighters[event.actor_id].screen_xy if event.actor_id in fighters else (),
        hp=event.hp,
        alive=alive,
    )
    new_combat = replace(state.combat, fighters=fighters)

    # Fix Issue #4: actualizar my_cell si es el actor propio (siempre, no solo cuando None)
    if state.bot.actor_id and event.actor_id == state.bot.actor_id:
        new_combat = replace(new_combat, my_cell=event.cell_id)
        # También actualizar PA/PM del personaje
        new_char = replace(state.char, pa=event.pa, pm=event.pm, hp=event.hp)
        return replace(state, combat=new_combat, char=new_char)

    return replace(state, combat=new_combat)


def _apply_pa_update(state: RuntimeState, event: PaUpdateEvent) -> RuntimeState:
    fighters = dict(state.combat.fighters or {})
    if event.actor_id in fighters:
        existing = fighters[event.actor_id]
        fighters[event.actor_id] = replace(existing)
    # Si es el actor propio, actualizar CharState también
    if state.bot.actor_id and event.actor_id == state.bot.actor_id:
        new_char = replace(state.char, pa=event.pa, pm=event.pm)
        new_combat = replace(state.combat, fighters=fighters)
        return replace(state, char=new_char, combat=new_combat)
    new_combat = replace(state.combat, fighters=fighters)
    return replace(state, combat=new_combat)


def _apply_arena_state(state: RuntimeState, event: ArenaStateEvent) -> RuntimeState:
    new_map = replace(state.map, fingerprint=event.fingerprint)
    return replace(state, map=new_map)


def _apply_map_loaded(state: RuntimeState, event: MapLoadedEvent) -> RuntimeState:
    new_map = replace(state.map, map_id=event.map_id, coords=event.coords)
    # Al cambiar de mapa, limpiar estado de combate y flags de navegación
    new_combat = CombatState()
    new_flags = {
        k: v for k, v in state.flags.items()
        if not k.startswith("ui_") and k not in ("pending_resources", "mob_targets")
    }
    new_flags["last_map_id"] = state.map.map_id
    new_flags["last_map_change_ts"] = event.timestamp
    return replace(state, map=new_map, combat=new_combat, flags=new_flags)


def _apply_map_ready(state: RuntimeState, event: MapReadyEvent) -> RuntimeState:
    # GDK: solo señal de confirmación, no cambia estado estructural
    return state


def _apply_pods_update(state: RuntimeState, event: PodsUpdateEvent) -> RuntimeState:
    pct = (event.current / event.max * 100.0) if event.max > 0 else 0.0
    new_char = replace(
        state.char,
        pods_current=event.current,
        pods_max=event.max,
        pods_pct=round(pct, 1),
    )
    new_flags = {**state.flags, "harvest_confirmed": True}
    return replace(state, char=new_char, flags=new_flags)


def _apply_player_profile(state: RuntimeState, event: PlayerProfileEvent) -> RuntimeState:
    if not state.bot.actor_id and event.actor_id:
        new_bot = replace(state.bot, actor_id=event.actor_id)
        return replace(state, bot=new_bot)
    return state


def _apply_resource_detected(state: RuntimeState, event: ResourceDetectedEvent) -> RuntimeState:
    detected = list(state.flags.get("detected_resources", []))
    entry = {
        "profession": event.profession,
        "resource_name": event.resource_name,
        "screen_xy": list(event.screen_xy),
        "confidence": event.confidence,
    }
    detected.append(entry)
    return replace(state, flags={**state.flags, "detected_resources": detected[-50:]})


def _apply_self_position(state: RuntimeState, event: SelfPositionEvent) -> RuntimeState:
    new_flags = {
        **state.flags,
        "self_screen_xy": list(event.screen_xy),
        "self_pos_certain": event.certain,
    }
    return replace(state, flags=new_flags)


def _apply_ui_element(state: RuntimeState, event: UIElementEvent) -> RuntimeState:
    new_flags = {
        **state.flags,
        f"ui_{event.element}_found": event.found,
        f"ui_{event.element}_pos": list(event.screen_xy) if event.screen_xy else [],
    }
    return replace(state, flags=new_flags)


def _apply_spell_cooldown(state: RuntimeState, event: SpellCooldownEvent) -> RuntimeState:
    cooldowns = dict(state.combat.spell_cooldowns or {})
    cooldowns[str(event.spell_id)] = event.turns_remaining
    new_combat = replace(state.combat, spell_cooldowns=cooldowns)
    return replace(state, combat=new_combat)


def _apply_grid_calibrated(state: RuntimeState, event: GridCalibratedEvent) -> RuntimeState:
    new_map = replace(state.map, origin=event.origin)
    new_flags = {
        **state.flags,
        "grid_score": event.score,
        "grid_spread": event.spread,
        "grid_calibrated": True,
    }
    return replace(state, map=new_map, flags=new_flags)


def _apply_grid_calibration_failed(state: RuntimeState, event: GridCalibrationFailedEvent) -> RuntimeState:
    new_flags = {
        **state.flags,
        "grid_calibrated": False,
        "grid_calibration_reason": event.reason,
        "grid_rings_detected": event.rings_detected,
    }
    return replace(state, flags=new_flags)


def _apply_livemap_snapshot(state: RuntimeState, event: LiveMapSnapshotEvent) -> RuntimeState:
    new_flags = {**state.flags, "livemap_snapshot": {
        "map_id": event.map_id,
        "origin": list(event.origin),
        "fighters_count": len(event.fighters),
        "resources_count": len(event.resources),
    }}
    return replace(state, flags=new_flags)


def _apply_bot_state_changed(state: RuntimeState, event: BotStateChangedEvent) -> RuntimeState:
    new_bot = replace(state.bot, state=event.new_state)
    # Inferir modo desde estado
    new_mode = _infer_mode_from_state(event.new_state, state.bot.mode)
    if new_mode != state.bot.mode:
        new_bot = replace(new_bot, mode=new_mode)
    return replace(state, bot=new_bot)


def _apply_bot_mode_changed(state: RuntimeState, event: BotModeChangedEvent) -> RuntimeState:
    try:
        mode = BotMode(event.new_mode)
    except ValueError:
        mode = BotMode.IDLE
    new_bot = replace(state.bot, mode=mode)
    return replace(state, bot=new_bot)


def _apply_flags_update(state: RuntimeState, event: FlagsUpdateEvent) -> RuntimeState:
    value = event.value
    if value == "NOW":
        import time
        value = time.time()
    new_flags = {**state.flags, event.key: value}
    return replace(state, flags=new_flags)


def _apply_stats_update(state: RuntimeState, event: StatsUpdateEvent) -> RuntimeState:
    if not event.stats_dict:
        return state
    d = event.stats_dict
    new_session = SessionStats(
        fights_total=d.get("fights_total", state.session.fights_total),
        fights_per_hour=d.get("fights_per_hour", state.session.fights_per_hour),
        gather_total=d.get("gather_total", state.session.gather_total),
        gather_per_hour=d.get("gather_per_hour", state.session.gather_per_hour),
        kamas_start=d.get("kamas_start", state.session.kamas_start),
        kamas_delta=d.get("kamas_delta", state.session.kamas_delta),
        xp_delta=d.get("xp_delta", state.session.xp_delta),
        session_start=d.get("session_start", state.session.session_start),
        uptime_seconds=d.get("uptime_seconds", state.session.uptime_seconds),
    )
    return replace(state, session=new_session)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _infer_mode_from_state(bot_state: str, current_mode: BotMode) -> BotMode:
    """Infiere BotMode desde el nombre del estado."""
    if bot_state.startswith("unloading_"):
        return BotMode.BANKING
    if bot_state.startswith("teleport_"):
        return BotMode.TELEPORT
    if bot_state == "change_map":
        return BotMode.NAVIGATING
    if bot_state == "in_combat":
        return BotMode.IN_COMBAT
    if bot_state in ("scan_mobs", "click_mob"):
        return BotMode.LEVELING
    if bot_state in ("scan", "click_resource", "wait_first_segar",
                      "wait_harvest_confirm", "harvesting_wait"):
        return BotMode.FARMING
    if bot_state == "IDLE":
        return BotMode.IDLE
    return current_mode


# ---------------------------------------------------------------------------
# Tabla de dispatch
# ---------------------------------------------------------------------------

_HANDLERS = {
    "combat.turn_start":         _apply_turn_start,
    "combat.turn_end":           _apply_turn_end,
    "combat.fight_end":          _apply_fight_end,
    "combat.placement":          _apply_placement,
    "combat.join_fighter":       _apply_join_fighter,
    "combat.fighter_moved":      _apply_fighter_moved,
    "combat.actor_stats":        _apply_actor_stats,
    "combat.pa_update":          _apply_pa_update,
    "combat.spell_cooldown":     _apply_spell_cooldown,
    "arena.state":               _apply_arena_state,
    "map.loaded":                _apply_map_loaded,
    "map.ready":                 _apply_map_ready,
    "char.pods_update":          _apply_pods_update,
    "char.player_profile":       _apply_player_profile,
    "vision.resource_detected":  _apply_resource_detected,
    "vision.self_position":      _apply_self_position,
    "vision.ui_element":         _apply_ui_element,
    "grid.calibrated":           _apply_grid_calibrated,
    "grid.calibration_failed":   _apply_grid_calibration_failed,
    "grid.livemap_snapshot":     _apply_livemap_snapshot,
    "bot.state_changed":         _apply_bot_state_changed,
    "bot.mode_changed":          _apply_bot_mode_changed,
    "bot.flags_update":          _apply_flags_update,
    "stats.update":              _apply_stats_update,
}

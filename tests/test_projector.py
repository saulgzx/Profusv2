"""Tests para profus/projection/projector.py"""
import pytest
from dataclasses import replace

from profus.projection.projector import apply
from profus.domain.state import (
    BotMode,
    BotState,
    CharState,
    CombatState,
    FighterState,
    RuntimeState,
)
from profus.domain.events import (
    ActorStatsEvent,
    ArenaStateEvent,
    BotModeChangedEvent,
    BotStateChangedEvent,
    FightEndEvent,
    FighterMovedEvent,
    FlagsUpdateEvent,
    GridCalibrationFailedEvent,
    GridCalibratedEvent,
    JoinFighterEvent,
    MapLoadedEvent,
    MapReadyEvent,
    PaUpdateEvent,
    PlacementEvent,
    PlayerProfileEvent,
    PodsUpdateEvent,
    SelfPositionEvent,
    SpellCooldownEvent,
    StatsUpdateEvent,
    TurnEndEvent,
    TurnStartEvent,
    UIElementEvent,
)


@pytest.fixture
def state():
    return RuntimeState.initial()


@pytest.fixture
def state_in_combat():
    fighters = {
        "99": FighterState(id="99", team=1, cell_id=301, hp=200, alive=True)
    }
    return RuntimeState(
        bot=BotState(mode=BotMode.IN_COMBAT, state="in_combat", actor_id="12345"),
        char=CharState(hp=450, hp_max=500, pa=6, pm=3, my_cell=185),
        combat=CombatState(
            in_combat=True,
            is_my_turn=True,
            my_cell=185,
            fighters=fighters,
        ),
    )


# ---------------------------------------------------------------------------
# Pureza e inmutabilidad
# ---------------------------------------------------------------------------

class TestPurity:
    def test_apply_does_not_mutate_original(self, state):
        original_mode = state.bot.mode
        _ = apply(state, TurnStartEvent(actor_id="123"))
        assert state.bot.mode == original_mode

    def test_same_input_same_output(self, state):
        event = TurnStartEvent(actor_id="123", timestamp=1000.0)
        s1 = apply(state, event)
        s2 = apply(state, event)
        assert s1.combat.is_my_turn == s2.combat.is_my_turn

    def test_schema_version_preserved(self, state):
        new_state = apply(state, TurnStartEvent(actor_id="x"))
        assert new_state.schema_version == 1

    def test_returns_runtime_state(self, state):
        result = apply(state, TurnStartEvent(actor_id="x"))
        assert isinstance(result, RuntimeState)


# ---------------------------------------------------------------------------
# TurnStart / TurnEnd
# ---------------------------------------------------------------------------

class TestTurnEvents:
    def test_turn_start_sets_is_my_turn_when_actor_matches(self):
        s = RuntimeState(bot=BotState(actor_id="123"))
        new_s = apply(s, TurnStartEvent(actor_id="123"))
        assert new_s.combat.is_my_turn is True

    def test_turn_start_not_my_turn_when_actor_differs(self):
        s = RuntimeState(bot=BotState(actor_id="123"))
        new_s = apply(s, TurnStartEvent(actor_id="999"))
        assert new_s.combat.is_my_turn is False

    def test_turn_start_false_when_no_actor_id(self, state):
        new_s = apply(state, TurnStartEvent(actor_id="999"))
        assert new_s.combat.is_my_turn is False

    def test_turn_end_resets_is_my_turn(self):
        s = RuntimeState(
            bot=BotState(actor_id="123"),
            combat=CombatState(is_my_turn=True),
        )
        new_s = apply(s, TurnEndEvent(actor_id="123"))
        assert new_s.combat.is_my_turn is False

    def test_turn_start_records_timestamp(self):
        s = RuntimeState(bot=BotState(actor_id="123"))
        new_s = apply(s, TurnStartEvent(actor_id="123", timestamp=9999.0))
        assert new_s.flags.get("turn_start_ts") == 9999.0


# ---------------------------------------------------------------------------
# FightEnd
# ---------------------------------------------------------------------------

class TestFightEnd:
    def test_fight_end_resets_combat_state(self, state_in_combat):
        new_s = apply(state_in_combat, FightEndEvent())
        assert new_s.combat.in_combat is False
        assert new_s.combat.is_my_turn is False
        assert new_s.combat.fighters is None or new_s.combat.fighters == {}

    def test_fight_end_restores_combat_origin(self):
        s = RuntimeState(
            bot=BotState(actor_id="123", mode=BotMode.IN_COMBAT, state="in_combat"),
            combat=CombatState(in_combat=True),
            flags={"combat_origin": "scan_mobs"},
        )
        new_s = apply(s, FightEndEvent())
        assert new_s.bot.state == "scan_mobs"


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------

class TestPlacement:
    def test_placement_sets_in_combat_and_placement_phase(self, state):
        new_s = apply(state, PlacementEvent(raw="Gp;185|301"))
        assert new_s.combat.in_combat is True
        assert new_s.combat.placement_phase is True


# ---------------------------------------------------------------------------
# JoinFighter
# ---------------------------------------------------------------------------

class TestJoinFighter:
    def test_join_fighter_adds_to_fighters(self, state):
        new_s = apply(state, JoinFighterEvent(fighter_id="99", team_id="1", cell_id=301))
        assert "99" in new_s.combat.fighters
        assert new_s.combat.fighters["99"].team == 1
        assert new_s.combat.fighters["99"].cell_id == 301

    def test_join_fighter_ally(self, state):
        new_s = apply(state, JoinFighterEvent(fighter_id="12345", team_id="0", cell_id=185))
        assert new_s.combat.fighters["12345"].team == 0


# ---------------------------------------------------------------------------
# FighterMoved
# ---------------------------------------------------------------------------

class TestFighterMoved:
    def test_fighter_moved_updates_cell(self, state_in_combat):
        new_s = apply(state_in_combat, FighterMovedEvent(actor_id="99", cell_id=305))
        assert new_s.combat.fighters["99"].cell_id == 305

    def test_fighter_moved_unknown_actor_no_crash(self, state_in_combat):
        # No debe crashear si el actor no existe
        new_s = apply(state_in_combat, FighterMovedEvent(actor_id="UNKNOWN", cell_id=0))
        assert isinstance(new_s, RuntimeState)


# ---------------------------------------------------------------------------
# ActorStats — Issue #4 fix
# ---------------------------------------------------------------------------

class TestActorStats:
    def test_actor_stats_sets_my_cell_when_none(self):
        """CRÍTICO: fix Issue #4 — my_cell=None al reingresar por GTS."""
        s = RuntimeState(
            bot=BotState(actor_id="12345"),
            combat=CombatState(in_combat=True, my_cell=None),
        )
        new_s = apply(s, ActorStatsEvent(actor_id="12345", hp=450, pa=6, pm=3, cell_id=185))
        assert new_s.combat.my_cell == 185

    def test_actor_stats_always_updates_my_cell(self):
        # GTM llega cada turno con la posición actual del actor → my_cell debe actualizarse siempre
        s = RuntimeState(
            bot=BotState(actor_id="12345"),
            combat=CombatState(in_combat=True, my_cell=185),
        )
        new_s = apply(s, ActorStatsEvent(actor_id="12345", hp=450, pa=6, pm=3, cell_id=200))
        assert new_s.combat.my_cell == 200

    def test_actor_stats_updates_char_pa_pm_for_own_actor(self):
        s = RuntimeState(
            bot=BotState(actor_id="12345"),
            char=CharState(pa=6, pm=3),
            combat=CombatState(my_cell=185),
        )
        new_s = apply(s, ActorStatsEvent(actor_id="12345", hp=450, pa=4, pm=2, cell_id=185))
        assert new_s.char.pa == 4
        assert new_s.char.pm == 2

    def test_actor_stats_death_condition(self):
        """Muerte: hp < 0 (no hp <= 0)."""
        s = RuntimeState(combat=CombatState(fighters={}))
        # hp = -5 → alive = False
        new_s = apply(s, ActorStatsEvent(actor_id="99", hp=-5, pa=0, pm=0, cell_id=0))
        assert new_s.combat.fighters["99"].alive is False

    def test_actor_stats_hp_zero_alive(self):
        """hp == 0 → alive = True (aún no muerto en Dofus Retro)."""
        s = RuntimeState(combat=CombatState(fighters={}))
        new_s = apply(s, ActorStatsEvent(actor_id="99", hp=0, pa=0, pm=0, cell_id=0))
        assert new_s.combat.fighters["99"].alive is True


# ---------------------------------------------------------------------------
# PlayerProfile
# ---------------------------------------------------------------------------

class TestPlayerProfile:
    def test_sets_actor_id_when_empty(self, state):
        new_s = apply(state, PlayerProfileEvent(actor_id="12345", name="Profus"))
        assert new_s.bot.actor_id == "12345"

    def test_does_not_overwrite_existing_actor_id(self):
        s = RuntimeState(bot=BotState(actor_id="existing"))
        new_s = apply(s, PlayerProfileEvent(actor_id="new_id"))
        assert new_s.bot.actor_id == "existing"


# ---------------------------------------------------------------------------
# PodsUpdate
# ---------------------------------------------------------------------------

class TestPodsUpdate:
    def test_pods_update_sets_pct(self, state):
        new_s = apply(state, PodsUpdateEvent(current=1800, max=3000))
        assert new_s.char.pods_current == 1800
        assert new_s.char.pods_max == 3000
        assert abs(new_s.char.pods_pct - 60.0) < 0.1

    def test_pods_max_zero_no_division_error(self, state):
        new_s = apply(state, PodsUpdateEvent(current=0, max=0))
        assert new_s.char.pods_pct == 0.0

    def test_pods_update_sets_harvest_confirmed(self, state):
        new_s = apply(state, PodsUpdateEvent(current=100, max=3000))
        assert new_s.flags.get("harvest_confirmed") is True


# ---------------------------------------------------------------------------
# MapLoaded
# ---------------------------------------------------------------------------

class TestMapLoaded:
    def test_map_loaded_updates_map_id(self, state):
        new_s = apply(state, MapLoadedEvent(map_id=673, coords="5,-17"))
        assert new_s.map.map_id == 673
        assert new_s.map.coords == "5,-17"

    def test_map_loaded_clears_combat(self, state_in_combat):
        new_s = apply(state_in_combat, MapLoadedEvent(map_id=999))
        assert new_s.combat.in_combat is False

    def test_map_ready_no_change(self, state):
        new_s = apply(state, MapReadyEvent())
        assert new_s is state  # misma referencia, sin cambios


# ---------------------------------------------------------------------------
# UIElement
# ---------------------------------------------------------------------------

class TestUIElement:
    def test_ui_element_found_sets_flags(self, state):
        new_s = apply(state, UIElementEvent(element="Segar", screen_xy=(320, 450), found=True))
        assert new_s.flags.get("ui_Segar_found") is True
        assert new_s.flags.get("ui_Segar_pos") == [320, 450]

    def test_ui_element_not_found(self, state):
        new_s = apply(state, UIElementEvent(element="Atacar", found=False))
        assert new_s.flags.get("ui_Atacar_found") is False


# ---------------------------------------------------------------------------
# SpellCooldown
# ---------------------------------------------------------------------------

class TestSpellCooldown:
    def test_spell_cooldown_stored(self, state):
        new_s = apply(state, SpellCooldownEvent(actor_id="12345", spell_id=197, turns_remaining=6))
        assert new_s.combat.spell_cooldowns.get("197") == 6

    def test_spell_cooldown_overwrites(self, state):
        s = apply(state, SpellCooldownEvent(actor_id="12345", spell_id=197, turns_remaining=6))
        s2 = apply(s, SpellCooldownEvent(actor_id="12345", spell_id=197, turns_remaining=5))
        assert s2.combat.spell_cooldowns.get("197") == 5


# ---------------------------------------------------------------------------
# GridCalibrated / Failed
# ---------------------------------------------------------------------------

class TestGridCalibration:
    def test_calibrated_updates_origin(self, state):
        new_s = apply(state, GridCalibratedEvent(origin=(100, 200), score=3))
        assert new_s.map.origin == (100, 200)
        assert new_s.flags.get("grid_score") == 3
        assert new_s.flags.get("grid_calibrated") is True

    def test_calibration_failed_stores_reason(self, state):
        new_s = apply(state, GridCalibrationFailedEvent(reason="insufficient_rings", rings_detected=1))
        assert new_s.flags.get("grid_calibrated") is False
        assert new_s.flags.get("grid_calibration_reason") == "insufficient_rings"


# ---------------------------------------------------------------------------
# BotStateChanged — inferencia de modo
# ---------------------------------------------------------------------------

class TestBotStateChanged:
    def test_state_changed_updates_state(self, state):
        new_s = apply(state, BotStateChangedEvent(new_state="click_resource"))
        assert new_s.bot.state == "click_resource"

    def test_state_scan_infers_farming_mode(self, state):
        new_s = apply(state, BotStateChangedEvent(new_state="scan"))
        assert new_s.bot.mode == BotMode.FARMING

    def test_state_in_combat_infers_combat_mode(self, state):
        new_s = apply(state, BotStateChangedEvent(new_state="in_combat"))
        assert new_s.bot.mode == BotMode.IN_COMBAT

    def test_state_unloading_infers_banking_mode(self, state):
        new_s = apply(state, BotStateChangedEvent(new_state="unloading_start"))
        assert new_s.bot.mode == BotMode.BANKING

    def test_state_teleport_infers_teleport_mode(self, state):
        new_s = apply(state, BotStateChangedEvent(new_state="teleport_start"))
        assert new_s.bot.mode == BotMode.TELEPORT


# ---------------------------------------------------------------------------
# BotModeChanged
# ---------------------------------------------------------------------------

class TestBotModeChanged:
    def test_mode_changed(self, state):
        new_s = apply(state, BotModeChangedEvent(new_mode="PAUSED"))
        assert new_s.bot.mode == BotMode.PAUSED

    def test_invalid_mode_defaults_to_idle(self, state):
        new_s = apply(state, BotModeChangedEvent(new_mode="INVALID_MODE"))
        assert new_s.bot.mode == BotMode.IDLE


# ---------------------------------------------------------------------------
# FlagsUpdate
# ---------------------------------------------------------------------------

class TestFlagsUpdate:
    def test_flags_update_sets_key(self, state):
        new_s = apply(state, FlagsUpdateEvent(key="my_key", value="my_value"))
        assert new_s.flags.get("my_key") == "my_value"

    def test_flags_update_now_sets_float(self, state):
        import time
        before = time.time()
        new_s = apply(state, FlagsUpdateEvent(key="ts", value="NOW"))
        after = time.time()
        ts = new_s.flags.get("ts")
        assert isinstance(ts, float)
        assert before <= ts <= after


# ---------------------------------------------------------------------------
# Unknown events
# ---------------------------------------------------------------------------

class TestUnknownEvents:
    def test_unknown_event_stored_in_flags(self, state):
        from profus.domain.events import BotEvent
        unknown = BotEvent(type="totally.unknown.type")
        new_s = apply(state, unknown)
        assert "totally.unknown.type" in new_s.flags.get("unknown_events", [])

    def test_unknown_events_capped_at_50(self, state):
        from profus.domain.events import BotEvent
        s = state
        for i in range(60):
            s = apply(s, BotEvent(type=f"unknown.type.{i}"))
        assert len(s.flags.get("unknown_events", [])) <= 50


# ---------------------------------------------------------------------------
# ArenaState
# ---------------------------------------------------------------------------

class TestArenaState:
    def test_arena_state_sets_fingerprint(self, state):
        new_s = apply(state, ArenaStateEvent(fingerprint="185,301,302"))
        assert new_s.map.fingerprint == "185,301,302"

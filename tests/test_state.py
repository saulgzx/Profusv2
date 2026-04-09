"""Tests para profus/domain/state.py"""
import json
import pytest
from dataclasses import FrozenInstanceError

from profus.domain.state import (
    BotMode,
    BotState,
    CharState,
    CombatState,
    FighterState,
    MapState,
    RuntimeState,
    SessionStats,
    make_snapshot,
)


# ---------------------------------------------------------------------------
# BotMode
# ---------------------------------------------------------------------------

class TestBotMode:
    def test_idle_is_default(self):
        s = RuntimeState.initial()
        assert s.bot.mode == BotMode.IDLE

    def test_all_modes_exist(self):
        modes = ["IDLE", "FARMING", "LEVELING", "IN_COMBAT", "BANKING",
                 "TELEPORT", "NAVIGATING", "PAUSED", "ERROR", "RECOVERY"]
        for m in modes:
            assert BotMode(m) is not None

    def test_mode_is_string_enum(self):
        assert BotMode.FARMING == "FARMING"
        assert isinstance(BotMode.IDLE.value, str)


# ---------------------------------------------------------------------------
# FighterState
# ---------------------------------------------------------------------------

class TestFighterState:
    def test_team_1_is_enemy(self):
        f = FighterState(id="99", team=1, cell_id=200, hp=100)
        assert f.team == 1

    def test_team_0_is_ally(self):
        f = FighterState(id="99", team=0, cell_id=200, hp=100)
        assert f.team == 0

    def test_alive_true_by_default(self):
        f = FighterState()
        assert f.alive is True

    def test_hp_negative_valid(self):
        # En Dofus Retro hp < 0 es válido (muerto)
        f = FighterState(hp=-5)
        assert f.hp == -5

    def test_frozen(self):
        f = FighterState(id="1")
        with pytest.raises((FrozenInstanceError, AttributeError)):
            f.id = "2"  # type: ignore


# ---------------------------------------------------------------------------
# CharState
# ---------------------------------------------------------------------------

class TestCharState:
    def test_defaults(self):
        c = CharState()
        assert c.hp == 0
        assert c.my_cell is None
        assert c.pods_pct == 0.0

    def test_frozen(self):
        c = CharState(hp=100)
        with pytest.raises((FrozenInstanceError, AttributeError)):
            c.hp = 200  # type: ignore


# ---------------------------------------------------------------------------
# CombatState
# ---------------------------------------------------------------------------

class TestCombatState:
    def test_defaults(self):
        cs = CombatState()
        assert cs.in_combat is False
        assert cs.is_my_turn is False
        assert cs.my_cell is None
        assert cs.fighters is None

    def test_frozen(self):
        cs = CombatState()
        with pytest.raises((FrozenInstanceError, AttributeError)):
            cs.in_combat = True  # type: ignore


# ---------------------------------------------------------------------------
# RuntimeState
# ---------------------------------------------------------------------------

class TestRuntimeState:
    def test_initial_state(self):
        s = RuntimeState.initial()
        assert s.bot.mode == BotMode.IDLE
        assert s.bot.state == "scan"
        assert s.map.map_id == -1
        assert s.combat.in_combat is False
        assert s.schema_version == 1

    def test_frozen(self):
        s = RuntimeState.initial()
        with pytest.raises((FrozenInstanceError, AttributeError)):
            s.schema_version = 99  # type: ignore

    def test_to_dict_stable(self):
        s = RuntimeState.initial()
        d1 = s.to_dict()
        d2 = s.to_dict()
        assert d1 == d2

    def test_to_dict_json_round_trip(self):
        s = RuntimeState.initial()
        d = s.to_dict()
        serialized = json.dumps(d)
        deserialized = json.loads(serialized)
        assert deserialized["schema_version"] == 1
        assert deserialized["bot"]["mode"] == "IDLE"

    def test_to_dict_contains_all_sections(self):
        s = RuntimeState.initial()
        d = s.to_dict()
        for key in ("schema_version", "bot", "char", "map", "combat", "session", "flags"):
            assert key in d

    def test_to_json_produces_valid_json(self):
        s = RuntimeState.initial()
        parsed = json.loads(s.to_json())
        assert parsed["bot"]["mode"] == "IDLE"

    def test_all_defaults_are_valid(self):
        s = RuntimeState.initial()
        assert s.bot.actor_id == ""
        assert s.char.hp == 0
        assert s.map.map_id == -1
        assert s.session.fights_total == 0

    def test_properties(self):
        s = RuntimeState.initial()
        assert s.in_combat is False
        assert s.is_my_turn is False
        assert s.paused is False


# ---------------------------------------------------------------------------
# make_snapshot
# ---------------------------------------------------------------------------

class TestMakeSnapshot:
    def test_snapshot_contains_timestamp(self):
        s = RuntimeState.initial()
        snap = make_snapshot(s, timestamp=1234567890.0)
        assert snap.timestamp == 1234567890.0

    def test_snapshot_to_json(self):
        s = RuntimeState.initial()
        snap = make_snapshot(s, 0.0)
        parsed = json.loads(snap.to_json())
        assert "bot" in parsed

    def test_fighters_serialized_in_combat_state(self):
        fighters = {
            "99": FighterState(id="99", team=1, cell_id=301, hp=200, alive=True)
        }
        from dataclasses import replace
        s = RuntimeState.initial()
        s = replace(s, combat=CombatState(fighters=fighters))
        d = s.to_dict()
        assert "99" in d["combat"]["fighters"]
        assert d["combat"]["fighters"]["99"]["team"] == 1

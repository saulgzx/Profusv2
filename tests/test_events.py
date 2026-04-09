"""Tests para profus/domain/events.py"""
import json
import pytest

from profus.domain.events import (
    ActorStatsEvent,
    ArenaStateEvent,
    BotEvent,
    BotModeChangedEvent,
    BotStateChangedEvent,
    FightEndEvent,
    FighterMovedEvent,
    FlagsUpdateEvent,
    GameActionEvent,
    GridCalibrationFailedEvent,
    GridCalibratedEvent,
    InfoMsgEvent,
    JoinFighterEvent,
    LiveMapSnapshotEvent,
    MapLoadedEvent,
    MapReadyEvent,
    PaUpdateEvent,
    PlacementEvent,
    PlayerProfileEvent,
    PodsUpdateEvent,
    ResourceDetectedEvent,
    SpellCooldownEvent,
    SpellFailedEvent,
    StatsUpdateEvent,
    TurnEndEvent,
    TurnStartEvent,
    UIElementEvent,
    ALL_EVENT_TYPES,
)


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

class TestBotEvent:
    def test_frozen(self):
        e = BotEvent(type="test")
        with pytest.raises((Exception,)):
            e.type = "other"  # type: ignore

    def test_schema_version_default(self):
        e = BotEvent(type="test")
        assert e.schema_version == 1

    def test_timestamp_auto(self):
        e = BotEvent(type="test")
        assert e.timestamp > 0


# ---------------------------------------------------------------------------
# Construcción de cada tipo de evento
# ---------------------------------------------------------------------------

class TestEventConstruction:
    def test_turn_start(self):
        e = TurnStartEvent(actor_id="12345")
        assert e.type == "combat.turn_start"
        assert e.actor_id == "12345"

    def test_turn_end(self):
        e = TurnEndEvent(actor_id="12345")
        assert e.type == "combat.turn_end"

    def test_fight_end(self):
        e = FightEndEvent(raw="GE;winner=1")
        assert e.type == "combat.fight_end"

    def test_placement(self):
        e = PlacementEvent(raw="Gp;185|301")
        assert e.type == "combat.placement"

    def test_join_fighter_split_by_pipe(self):
        # GJK usa split por "|", NO por ";"
        e = JoinFighterEvent(fighter_id="99", team_id="1", cell_id=301)
        assert e.type == "combat.join_fighter"
        assert e.team_id == "1"
        assert e.cell_id == 301

    def test_fighter_moved(self):
        e = FighterMovedEvent(actor_id="99", cell_id=305)
        assert e.type == "combat.fighter_moved"

    def test_actor_stats(self):
        # hp = parts[7] si existe, sino parts[2]
        e = ActorStatsEvent(actor_id="99", hp=450, pa=6, pm=3, cell_id=185)
        assert e.type == "combat.actor_stats"
        assert e.hp == 450
        assert e.pa == 6
        assert e.pm == 3
        assert e.cell_id == 185

    def test_actor_stats_negative_hp(self):
        # hp < 0 es válido en Dofus (muerto)
        e = ActorStatsEvent(actor_id="99", hp=-5)
        assert e.hp == -5

    def test_pa_update(self):
        e = PaUpdateEvent(actor_id="99", pa=4, pm=2)
        assert e.type == "combat.pa_update"

    def test_game_action(self):
        e = GameActionEvent(actor_id="99", action_id="100", params=(1, 2, 3))
        assert e.type == "combat.game_action"
        assert e.params == (1, 2, 3)

    def test_arena_state(self):
        e = ArenaStateEvent(fingerprint="185,301,302")
        assert e.type == "arena.state"
        assert e.fingerprint == "185,301,302"

    def test_map_loaded(self):
        e = MapLoadedEvent(map_id=673, coords="5,-17")
        assert e.type == "map.loaded"
        assert e.map_id == 673

    def test_map_ready(self):
        e = MapReadyEvent()
        assert e.type == "map.ready"

    def test_pods_update(self):
        e = PodsUpdateEvent(current=1800, max=3000)
        assert e.type == "char.pods_update"

    def test_player_profile(self):
        e = PlayerProfileEvent(actor_id="12345", name="Profus")
        assert e.type == "char.player_profile"

    def test_info_msg(self):
        e = InfoMsgEvent(msg_id="89", args="test")
        assert e.type == "system.info_msg"

    def test_ui_element(self):
        e = UIElementEvent(element="Segar", screen_xy=(320, 450), found=True)
        assert e.type == "vision.ui_element"
        assert e.found is True

    def test_spell_failed(self):
        e = SpellFailedEvent(reason="out_of_range")
        assert e.type == "vision.spell_failed"
        assert e.reason == "out_of_range"

    def test_grid_calibrated(self):
        e = GridCalibratedEvent(origin=(100, 200), score=3, spread=150.0,
                                 fingerprint="185,301", map_id=673)
        assert e.type == "grid.calibrated"
        assert e.score == 3

    def test_grid_calibration_failed(self):
        e = GridCalibrationFailedEvent(reason="insufficient_rings", rings_detected=1,
                                        map_id=673, fingerprint="185")
        assert e.type == "grid.calibration_failed"
        assert e.reason == "insufficient_rings"

    def test_spell_cooldown(self):
        e = SpellCooldownEvent(actor_id="99", spell_id=197, turns_remaining=6)
        assert e.type == "combat.spell_cooldown"
        assert e.spell_id == 197

    def test_flags_update(self):
        e = FlagsUpdateEvent(key="test_key", value=42)
        assert e.type == "bot.flags_update"
        assert e.value == 42

    def test_stats_update(self):
        e = StatsUpdateEvent(stats_dict={"fights_total": 10})
        assert e.type == "stats.update"

    def test_bot_state_changed(self):
        e = BotStateChangedEvent(new_state="scan", previous_state="in_combat")
        assert e.type == "bot.state_changed"

    def test_bot_mode_changed(self):
        e = BotModeChangedEvent(new_mode="FARMING", previous_mode="IDLE")
        assert e.type == "bot.mode_changed"


# ---------------------------------------------------------------------------
# Serialización JSON round-trip
# ---------------------------------------------------------------------------

class TestEventSerialization:
    EVENTS = [
        TurnStartEvent(actor_id="123"),
        TurnEndEvent(actor_id="123"),
        FightEndEvent(raw=""),
        PlacementEvent(raw=""),
        JoinFighterEvent(fighter_id="99", team_id="1", cell_id=301),
        FighterMovedEvent(actor_id="99", cell_id=305),
        ActorStatsEvent(actor_id="99", hp=450, pa=6, pm=3, cell_id=185),
        PaUpdateEvent(actor_id="99", pa=4, pm=2),
        ArenaStateEvent(fingerprint="185,301"),
        MapLoadedEvent(map_id=673),
        MapReadyEvent(),
        PodsUpdateEvent(current=1800, max=3000),
        PlayerProfileEvent(actor_id="12345"),
        UIElementEvent(element="Segar", found=True),
        SpellFailedEvent(reason="out_of_range"),
        GridCalibratedEvent(origin=(100, 200), score=3),
        GridCalibrationFailedEvent(reason="insufficient_rings"),
        SpellCooldownEvent(spell_id=197, turns_remaining=6),
        FlagsUpdateEvent(key="k", value=1),
        BotStateChangedEvent(new_state="scan"),
        BotModeChangedEvent(new_mode="FARMING"),
    ]

    @pytest.mark.parametrize("event", EVENTS)
    def test_to_dict_is_serializable(self, event):
        d = event.to_dict()
        # Debe ser serializable a JSON sin errores
        serialized = json.dumps(d)
        parsed = json.loads(serialized)
        assert parsed["type"] == event.type
        assert parsed["schema_version"] == 1


# ---------------------------------------------------------------------------
# ALL_EVENT_TYPES registry
# ---------------------------------------------------------------------------

class TestAllEventTypes:
    def test_all_types_is_frozenset(self):
        assert isinstance(ALL_EVENT_TYPES, frozenset)

    def test_known_types_in_registry(self):
        for t in ["combat.turn_start", "combat.fight_end", "map.loaded",
                  "char.pods_update", "bot.state_changed"]:
            assert t in ALL_EVENT_TYPES

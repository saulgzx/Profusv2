"""Tests para profus/compat/legacy_bridge.py — LegacyBridge."""
import pytest
from profus.compat.legacy_bridge import LegacyBridge
from profus.domain.events import (
    ActorStatsEvent, ArenaStateEvent, FightEndEvent, FighterMovedEvent,
    GameActionEvent, JoinFighterEvent, MapLoadedEvent, MapReadyEvent,
    PaUpdateEvent, PlacementEvent, PlayerProfileEvent, PodsUpdateEvent,
    SpellCooldownEvent, TurnEndEvent, TurnStartEvent, UIElementEvent,
)


def _make_bridge():
    emitted = []
    async def emit(event):
        emitted.append(event)
    bridge = LegacyBridge(emit=emit)
    return bridge, emitted


class TestLegacyBridgeTranslate:
    def _t(self, pkt):
        bridge, _ = _make_bridge()
        return bridge.on_raw_packet_sync(pkt)

    def test_gts_turn_start(self):
        e = self._t({"type": "GTS", "actor_id": "123"})
        assert isinstance(e, TurnStartEvent)
        assert e.actor_id == "123"

    def test_gtf_turn_end(self):
        e = self._t({"type": "GTF", "actor_id": "123"})
        assert isinstance(e, TurnEndEvent)
        assert e.actor_id == "123"

    def test_ge_fight_end(self):
        e = self._t({"type": "GE", "raw": "some_raw"})
        assert isinstance(e, FightEndEvent)
        assert e.raw == "some_raw"

    def test_gp_placement(self):
        e = self._t({"type": "Gp", "raw": "placement_raw"})
        assert isinstance(e, PlacementEvent)

    def test_gjk_join_fighter(self):
        e = self._t({"type": "GJK", "fighter_id": "f1", "team_id": 1, "cell_id": 185})
        assert isinstance(e, JoinFighterEvent)
        assert e.fighter_id == "f1"
        assert e.team_id == 1
        assert e.cell_id == 185

    def test_gtm_actor_stats(self):
        e = self._t({"type": "GTM", "actor_id": "99", "hp": 450, "pa": 6, "pm": 3, "cell_id": 185})
        assert isinstance(e, ActorStatsEvent)
        assert e.hp == 450
        assert e.pa == 6
        assert e.pm == 3

    def test_ga_129_pa_update(self):
        e = self._t({"type": "GA", "actor_id": "99", "action_id": 129, "params": "5;2"})
        assert isinstance(e, PaUpdateEvent)
        assert e.pa == 5
        assert e.pm == 2

    def test_ga_other_game_action(self):
        e = self._t({"type": "GA", "actor_id": "99", "action_id": 100, "params": "foo"})
        assert isinstance(e, GameActionEvent)
        assert e.action_id == 100

    def test_sc_spell_cooldown(self):
        e = self._t({"type": "SC", "spell_id": 197, "turns_remaining": 5})
        assert isinstance(e, SpellCooldownEvent)
        assert e.spell_id == 197
        assert e.turns_remaining == 5

    def test_gic_arena_state(self):
        e = self._t({"type": "GIC", "fighters": ("f1", "f2"), "cells": [185, 301]})
        assert isinstance(e, ArenaStateEvent)
        assert e.fingerprint == "185,301"

    def test_gdm_map_loaded(self):
        e = self._t({"type": "GDM", "map_id": 673, "coords": "5,-17"})
        assert isinstance(e, MapLoadedEvent)
        assert e.map_id == 673
        assert e.coords == "5,-17"

    def test_gdk_map_ready(self):
        e = self._t({"type": "GDK"})
        assert isinstance(e, MapReadyEvent)

    def test_ow_pods_update(self):
        e = self._t({"type": "Ow", "current": 1800, "max": 3000})
        assert isinstance(e, PodsUpdateEvent)
        assert e.current == 1800
        assert e.max == 3000

    def test_pm_tilde_player_profile(self):
        e = self._t({"type": "PM~", "actor_id": "12345", "name": "Sadida"})
        assert isinstance(e, PlayerProfileEvent)
        assert e.actor_id == "12345"
        assert e.name == "Sadida"

    def test_ui_element(self):
        e = self._t({"type": "UI", "element": "Atacar", "found": True, "pos": [640, 400]})
        assert isinstance(e, UIElementEvent)
        assert e.element == "Atacar"
        assert e.found is True
        assert e.screen_xy == (640, 400)

    def test_unknown_type_returns_none(self):
        e = self._t({"type": "XYZ_UNKNOWN"})
        assert e is None

    def test_gm_minus_fighter_moved(self):
        e = self._t({"type": "GM", "actor_id": "99", "cell_id": 200, "operation": "-"})
        assert isinstance(e, FighterMovedEvent)
        assert e.cell_id == 200

    def test_gm_plus_returns_none(self):
        # GM "+" es para MapEntityTracker, no genera BotEvent directo
        e = self._t({"type": "GM", "actor_id": "99", "cell_id": 200, "operation": "+"})
        assert e is None


class TestLegacyBridgeAsync:
    async def test_emit_called_on_known_packet(self):
        bridge, emitted = _make_bridge()
        await bridge.on_raw_packet({"type": "GTS", "actor_id": "abc"})
        assert len(emitted) == 1
        assert isinstance(emitted[0], TurnStartEvent)

    async def test_unknown_packet_not_emitted(self):
        bridge, emitted = _make_bridge()
        await bridge.on_raw_packet({"type": "UNKNOWN_PKT"})
        assert len(emitted) == 0

    async def test_duplicate_unknowns_logged_once(self):
        """El mismo tipo desconocido solo se loggea una vez."""
        bridge, _ = _make_bridge()
        await bridge.on_raw_packet({"type": "FOO"})
        await bridge.on_raw_packet({"type": "FOO"})
        assert bridge._unknown_types == {"FOO"}

    async def test_multiple_events_emitted(self):
        bridge, emitted = _make_bridge()
        await bridge.on_raw_packet({"type": "GTS", "actor_id": "1"})
        await bridge.on_raw_packet({"type": "GTF", "actor_id": "1"})
        assert len(emitted) == 2


class TestGa129Parsing:
    def _t(self, params):
        bridge, _ = _make_bridge()
        return bridge.on_raw_packet_sync({"type": "GA", "actor_id": "1", "action_id": 129, "params": params})

    def test_normal_params(self):
        e = self._t("6;3")
        assert e.pa == 6
        assert e.pm == 3

    def test_empty_params(self):
        e = self._t("")
        assert e.pa == 0
        assert e.pm == 0

    def test_single_value(self):
        e = self._t("4")
        assert e.pa == 4
        assert e.pm == 0

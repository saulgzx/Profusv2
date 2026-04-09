"""Tests para profus/ingestion/sniffer_adapter.py — FakeSnifferAdapter."""
import asyncio
import pytest

from profus.ingestion.sniffer_adapter import (
    FakeSnifferAdapter,
    SnifferAdapter,
    SnifferConfig,
)
from profus.domain.events import (
    ActorStatsEvent,
    JoinFighterEvent,
    MapLoadedEvent,
    TurnStartEvent,
    TurnEndEvent,
)


class TestFakeSnifferAdapter:
    async def test_emits_events_in_order(self):
        received = []

        async def handler(event):
            received.append(event)

        events = [
            TurnStartEvent(actor_id="123"),
            TurnEndEvent(actor_id="123"),
            MapLoadedEvent(map_id=673),
        ]
        fake = FakeSnifferAdapter(emit=handler, events=events, delay_ms=1)
        await fake.start()
        await asyncio.sleep(0.05)
        await fake.stop()

        assert len(received) == 3
        assert received[0].type == "combat.turn_start"
        assert received[1].type == "combat.turn_end"
        assert received[2].type == "map.loaded"

    async def test_start_stop_idempotent(self):
        received = []

        async def handler(event): received.append(event)

        fake = FakeSnifferAdapter(emit=handler, events=[], delay_ms=1)
        # Doble start no rompe
        await fake.start()
        await fake.start()
        # Doble stop no rompe
        await fake.stop()
        await fake.stop()

    async def test_emit_now(self):
        received = []

        async def handler(event): received.append(event)

        fake = FakeSnifferAdapter(emit=handler, events=[])
        await fake.start()
        await fake.emit_now(TurnStartEvent(actor_id="42"))
        assert len(received) == 1
        assert received[0].actor_id == "42"
        await fake.stop()

    async def test_add_event_after_start(self):
        received = []

        async def handler(event): received.append(event)

        fake = FakeSnifferAdapter(emit=handler, events=[], delay_ms=1)
        fake.add_event(TurnStartEvent(actor_id="99"))
        await fake.start()
        await asyncio.sleep(0.03)
        await fake.stop()
        assert any(e.type == "combat.turn_start" for e in received)

    def test_status_running(self):
        async def handler(event): pass
        fake = FakeSnifferAdapter(emit=handler, events=[])
        assert fake.status().running is False


class TestSnifferAdapterMapping:
    """Tests del mapeo de eventos v1 → v2 usando _map_event directamente."""

    def _make_adapter(self):
        async def noop(e): pass
        return SnifferAdapter(SnifferConfig(), emit=noop)

    def test_turn_start_maps(self):
        adapter = self._make_adapter()
        event = adapter._map_event("turn_start", {"actor_id": "123"})
        assert event is not None
        assert event.type == "combat.turn_start"
        assert event.actor_id == "123"

    def test_turn_end_maps(self):
        adapter = self._make_adapter()
        event = adapter._map_event("turn_end", {"actor_id": "123"})
        assert event is not None
        assert event.type == "combat.turn_end"

    def test_map_loaded_maps(self):
        adapter = self._make_adapter()
        event = adapter._map_event("map_loaded", {"map_id": 673, "coords": "5,-17"})
        assert event is not None
        assert event.type == "map.loaded"
        assert event.map_id == 673
        assert event.coords == "5,-17"

    def test_join_fighter_split_by_pipe(self):
        """GJK: split por '|', NO por ';' — bug conocido de v1."""
        adapter = self._make_adapter()
        event = adapter._map_event("join_fighter", {
            "fighter_id": "99",
            "team_id": "1",
            "cell_id": 301,
        })
        assert event is not None
        assert isinstance(event, JoinFighterEvent)
        assert event.team_id == "1"
        assert event.cell_id == 301

    def test_actor_stats_extracts_hp_pa_pm_cell(self):
        """GTM: hp = parts[7]||parts[2], pa = parts[3], pm = parts[4], cell = parts[5]."""
        adapter = self._make_adapter()
        event = adapter._map_event("actor_stats", {
            "actor_id": "99",
            "hp": 450,
            "pa": 6,
            "pm": 3,
            "cell_id": 185,
        })
        assert event is not None
        assert isinstance(event, ActorStatsEvent)
        assert event.hp == 450
        assert event.pa == 6
        assert event.pm == 3
        assert event.cell_id == 185

    def test_actor_stats_negative_hp(self):
        """Muerte: hp < 0 es válido."""
        adapter = self._make_adapter()
        event = adapter._map_event("actor_stats", {"actor_id": "99", "hp": -5, "pa": 0, "pm": 0, "cell_id": 0})
        assert event.hp == -5

    def test_pods_update_maps(self):
        adapter = self._make_adapter()
        event = adapter._map_event("pods_update", {"current": 1800, "max": 3000})
        assert event is not None
        assert event.type == "char.pods_update"
        assert event.current == 1800

    def test_arena_state_builds_fingerprint(self):
        adapter = self._make_adapter()
        fighters = [{"cell_id": 301}, {"cell_id": 185}, {"cell_id": 302}]
        event = adapter._map_event("arena_state", {"fighters": fighters})
        assert event is not None
        assert event.type == "arena.state"
        # fingerprint debe ser cell_ids ordenados
        assert event.fingerprint == "185,301,302"

    def test_unknown_event_returns_none(self):
        adapter = self._make_adapter()
        result = adapter._map_event("totally_unknown", {})
        assert result is None

    def test_spell_cooldown_maps(self):
        adapter = self._make_adapter()
        event = adapter._map_event("spell_cooldown", {
            "actor_id": "99", "spell_id": 197, "turns_remaining": 6
        })
        assert event is not None
        assert event.type == "combat.spell_cooldown"
        assert event.spell_id == 197
        assert event.turns_remaining == 6

    def test_pa_update_maps(self):
        adapter = self._make_adapter()
        event = adapter._map_event("pa_update", {"actor_id": "99", "pa": 4, "pm": 2})
        assert event is not None
        assert event.type == "combat.pa_update"
        assert event.pa == 4

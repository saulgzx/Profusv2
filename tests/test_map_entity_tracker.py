"""Tests para profus/projection/map_entity_tracker.py"""
import asyncio
import time
import pytest

from profus.projection.map_entity_tracker import MapEntityTracker, MobGroup, ResourceNode
from profus.domain.events import (
    MapActorEvent,
    MapLoadedEvent,
    MobGroupDetectedEvent,
    MobGroupRemovedEvent,
    FightMarkerEvent,
    PodsUpdateEvent,
)


def make_tracker(config=None, grid=None):
    emitted = []

    async def emit(event):
        emitted.append(event)

    cfg = config or {
        "resource_nodes_by_map_id": {
            "673": [
                {"profession": "Campesino", "resource_name": "Trigo",
                 "screen_xy": [320, 450], "cell_id": 100},
                {"profession": "Campesino", "resource_name": "Trigo",
                 "screen_xy": [400, 350], "cell_id": 101},
            ]
        }
    }
    tracker = MapEntityTracker(config=cfg, emit=emit, grid_projector=grid)
    return tracker, emitted


class TestOnMapActor:
    async def test_mob_group_added_to_tracker(self):
        tracker, emitted = make_tracker()
        event = MapActorEvent(
            actor_id="mob_1",
            entity_kind="mob_group",
            cell_id=301,
            template_ids=(207, 208),
            mob_signature="207,208",
            total_monsters=3,
            total_level=45,
            operation="+",
        )
        tracker.on_map_actor(event)
        await asyncio.sleep(0.01)
        assert "mob_1" in tracker._mob_groups
        assert tracker._mob_groups["mob_1"].total_monsters == 3

    async def test_mob_group_emits_detected_event(self):
        tracker, emitted = make_tracker()
        event = MapActorEvent(
            actor_id="mob_1",
            entity_kind="mob_group",
            cell_id=301,
            mob_signature="207",
            total_monsters=2,
            total_level=30,
        )
        tracker.on_map_actor(event)
        await asyncio.sleep(0.01)
        detected = [e for e in emitted if e.type == "map.mob_group_detected"]
        assert len(detected) == 1
        assert detected[0].actor_id == "mob_1"

    async def test_removed_entity_deleted(self):
        tracker, emitted = make_tracker()
        # Agregar primero
        tracker._mob_groups["mob_1"] = MobGroup(
            actor_id="mob_1", cell_id=301, screen_xy=(),
            template_ids=(207,), mob_signature="207",
            total_monsters=2, total_level=30,
        )
        # Remover
        event = MapActorEvent(actor_id="mob_1", entity_kind="removed", operation="-")
        tracker.on_map_actor(event)
        await asyncio.sleep(0.01)
        assert "mob_1" not in tracker._mob_groups
        removed = [e for e in emitted if e.type == "map.mob_group_removed"]
        assert len(removed) == 1

    async def test_negative_cell_removes_mob_group(self):
        tracker, emitted = make_tracker()
        tracker._mob_groups["mob_1"] = MobGroup(
            actor_id="mob_1", cell_id=301, screen_xy=(),
            template_ids=(207,), mob_signature="207",
            total_monsters=2, total_level=30,
        )

        event = MapActorEvent(actor_id="mob_1", entity_kind="mob_group", cell_id=-1, operation="+")
        tracker.on_map_actor(event)
        await asyncio.sleep(0.01)

        assert "mob_1" not in tracker._mob_groups
        removed = [e for e in emitted if e.type == "map.mob_group_removed"]
        assert len(removed) == 1

    async def test_fight_marker_emits_event(self):
        tracker, emitted = make_tracker()
        event = MapActorEvent(
            actor_id="fight_1",
            entity_kind="fight_marker",
            cell_id=200,
        )
        tracker.on_map_actor(event)
        await asyncio.sleep(0.01)
        markers = [e for e in emitted if e.type == "map.fight_marker"]
        assert len(markers) == 1
        assert markers[0].cell_id == 200


class TestOnMapLoaded:
    async def test_map_loaded_clears_mobs(self):
        tracker, _ = make_tracker()
        tracker._mob_groups["mob_1"] = MobGroup(
            "mob_1", 301, (), (207,), "207", 2, 30
        )
        tracker.on_map_loaded(MapLoadedEvent(map_id=673))
        assert len(tracker._mob_groups) == 0

    async def test_map_loaded_loads_resource_nodes(self):
        tracker, _ = make_tracker()
        tracker.on_map_loaded(MapLoadedEvent(map_id=673))
        nodes = tracker._resource_nodes.get(673, [])
        assert len(nodes) == 2
        assert nodes[0].resource_name == "Trigo"

    async def test_map_loaded_unknown_map_empty_nodes(self):
        tracker, _ = make_tracker()
        tracker.on_map_loaded(MapLoadedEvent(map_id=9999))
        nodes = tracker._resource_nodes.get(9999, [])
        assert nodes == []


class TestGetMobTargets:
    def _setup_mobs(self, tracker):
        tracker._mob_groups = {
            "a": MobGroup("a", 301, (100, 200), (207, 208), "207,208", 3, 45),
            "b": MobGroup("b", 302, (200, 300), (209,), "209", 1, 15),
            "c": MobGroup("c", 303, (300, 400), (207,), "207", 8, 120),
        }

    def test_no_filter_returns_all_with_screen_xy(self):
        tracker, _ = make_tracker()
        self._setup_mobs(tracker)
        results = tracker.get_mob_targets()
        assert len(results) == 3

    def test_min_monsters_filter(self):
        tracker, _ = make_tracker()
        self._setup_mobs(tracker)
        results = tracker.get_mob_targets({"min_monsters": 3})
        # Solo "a" (3) y "c" (8)
        ids = {m.actor_id for m in results}
        assert "a" in ids
        assert "c" in ids
        assert "b" not in ids

    def test_max_monsters_filter(self):
        tracker, _ = make_tracker()
        self._setup_mobs(tracker)
        results = tracker.get_mob_targets({"max_monsters": 3})
        # Solo "a" (3) y "b" (1)
        ids = {m.actor_id for m in results}
        assert "c" not in ids

    def test_blacklist_filter(self):
        tracker, _ = make_tracker()
        self._setup_mobs(tracker)
        results = tracker.get_mob_targets({"blacklist_template_ids": [207]})
        # "a" y "c" tienen 207 → excluidos
        ids = {m.actor_id for m in results}
        assert "a" not in ids
        assert "c" not in ids
        assert "b" in ids

    def test_mobs_without_screen_xy_excluded_from_valid(self):
        tracker, _ = make_tracker()
        tracker._mob_groups = {
            "no_pos": MobGroup("no_pos", 301, (), (207,), "207", 2, 30),
            "with_pos": MobGroup("with_pos", 302, (100, 200), (208,), "208", 2, 30),
        }
        results = tracker.get_mob_targets()
        valid_ids = [m.actor_id for m in results if m.screen_xy]
        assert "with_pos" in valid_ids


class TestGetAvailableResources:
    async def test_returns_available_nodes(self):
        tracker, _ = make_tracker()
        tracker.on_map_loaded(MapLoadedEvent(map_id=673))
        nodes = tracker.get_available_resources()
        assert len(nodes) == 2

    async def test_harvested_node_not_available(self):
        tracker, _ = make_tracker()
        tracker.on_map_loaded(MapLoadedEvent(map_id=673))
        nodes = tracker.get_available_resources()
        tracker.mark_harvested(nodes[0], cooldown_s=60.0)
        available = tracker.get_available_resources()
        assert len(available) == 1

    async def test_harvested_node_available_after_cooldown(self):
        tracker, _ = make_tracker()
        tracker.on_map_loaded(MapLoadedEvent(map_id=673))
        nodes = tracker.get_available_resources()
        tracker.mark_harvested(nodes[0], cooldown_s=0.01)
        await asyncio.sleep(0.02)
        available = tracker.get_available_resources()
        assert len(available) == 2

    async def test_different_map_nodes_not_returned(self):
        tracker, _ = make_tracker()
        tracker.on_map_loaded(MapLoadedEvent(map_id=999))
        nodes = tracker.get_available_resources()
        assert nodes == []


class TestMarkHarvested:
    async def test_mark_harvested_sets_cooldown(self):
        tracker, _ = make_tracker()
        tracker.on_map_loaded(MapLoadedEvent(map_id=673))
        nodes = tracker.get_available_resources()
        node = nodes[0]
        tracker.mark_harvested(node, cooldown_s=10.0)
        updated = tracker._resource_nodes[673]
        matching = [n for n in updated if n.screen_xy == node.screen_xy]
        assert len(matching) == 1
        assert not matching[0].available

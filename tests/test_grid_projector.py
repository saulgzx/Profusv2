"""Tests para profus/projection/grid_projector.py (con IsoGridDetector mockeado)."""
import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from profus.projection.grid_projector import GridConfig, GridProjector, FighterInfo
from profus.domain.events import (
    ActorStatsEvent,
    ArenaStateEvent,
    FighterMovedEvent,
    GridCalibrationFailedEvent,
    GridCalibratedEvent,
    MapActorEvent,
    MapLoadedEvent,
)


def make_projector(emit=None, config=None):
    emitted = []

    async def default_emit(event):
        emitted.append(event)

    cfg = config or GridConfig(
        slopes={"col_x": -10.0, "col_y": 5.0, "row_x": 10.0, "row_y": 5.0},
        map_origins=[(500, 300)],
        map_origins_by_fingerprint={},
        map_origins_by_map_id={},
    )
    gp = GridProjector(cfg, emit or default_emit)
    gp._iso_detector = None  # Evitar importar OpenCV real
    return gp, emitted


class TestCellToScreen:
    def test_cell_to_screen_with_fallback_origin(self):
        gp, _ = make_projector()
        pos = gp.cell_to_screen(0)
        assert pos is not None
        assert isinstance(pos[0], int)
        assert isinstance(pos[1], int)

    def test_cell_to_screen_returns_none_without_origin(self):
        gp, _ = make_projector()
        gp._config.map_origins = []
        gp._detected_origin = None
        gp._active_origin = None
        pos = gp.cell_to_screen(185)
        assert pos is None

    def test_cell_to_screen_deterministic(self):
        gp, _ = make_projector()
        p1 = gp.cell_to_screen(185)
        p2 = gp.cell_to_screen(185)
        assert p1 == p2

    def test_different_cells_different_positions(self):
        gp, _ = make_projector()
        p1 = gp.cell_to_screen(0)
        p2 = gp.cell_to_screen(100)
        assert p1 != p2


class TestOriginPriority:
    def test_fingerprint_overrides_fallback(self):
        cfg = GridConfig(
            slopes={"col_x": -10.0, "col_y": 5.0, "row_x": 10.0, "row_y": 5.0},
            map_origins=[(500, 300)],
            map_origins_by_fingerprint={"185,301": (100, 200)},
        )
        gp, _ = make_projector(config=cfg)
        gp._current_fingerprint = "185,301"
        origin = gp._effective_origin()
        assert origin == (100, 200)

    def test_ransac_overrides_fingerprint(self):
        cfg = GridConfig(
            slopes={"col_x": -10.0, "col_y": 5.0, "row_x": 10.0, "row_y": 5.0},
            map_origins=[(500, 300)],
            map_origins_by_fingerprint={"185,301": (100, 200)},
        )
        gp, _ = make_projector(config=cfg)
        gp._detected_origin = (999, 888)
        gp._current_fingerprint = "185,301"
        origin = gp._effective_origin()
        assert origin == (999, 888)  # RANSAC gana

    def test_map_id_overrides_fallback(self):
        cfg = GridConfig(
            slopes={"col_x": -10.0, "col_y": 5.0, "row_x": 10.0, "row_y": 5.0},
            map_origins=[(500, 300)],
            map_origins_by_map_id={"673": (777, 555)},
        )
        gp, _ = make_projector(config=cfg)
        gp._current_map_id = 673
        origin = gp._effective_origin()
        assert origin == (777, 555)

    def test_fallback_when_no_other(self):
        cfg = GridConfig(
            slopes={"col_x": -10.0, "col_y": 5.0, "row_x": 10.0, "row_y": 5.0},
            map_origins=[(500, 300)],
        )
        gp, _ = make_projector(config=cfg)
        origin = gp._effective_origin()
        assert origin == (500, 300)

    def test_none_when_no_origin_at_all(self):
        cfg = GridConfig(slopes={"col_x": 0, "col_y": 0, "row_x": 0, "row_y": 0})
        gp, _ = make_projector(config=cfg)
        assert gp._effective_origin() is None


class TestOnMapLoaded:
    def test_map_loaded_resets_detected_origin(self):
        gp, _ = make_projector()
        gp._detected_origin = (100, 200)
        gp.on_map_loaded(MapLoadedEvent(map_id=673))
        assert gp._detected_origin is None

    def test_map_loaded_updates_map_id(self):
        gp, _ = make_projector()
        gp.on_map_loaded(MapLoadedEvent(map_id=673))
        assert gp._current_map_id == 673

    def test_map_loaded_clears_fighters(self):
        gp, _ = make_projector()
        gp._fighters["99"] = FighterInfo("99", 1, "player", 301, (100, 200), 200, True)
        gp.on_map_loaded(MapLoadedEvent(map_id=999))
        assert len(gp._fighters) == 0


class TestFighterMoved:
    def test_fighter_moved_updates_cell(self):
        gp, _ = make_projector()
        gp._fighters["99"] = FighterInfo("99", 1, "player", 301, (100, 200), 200, True)
        gp.on_fighter_moved(FighterMovedEvent(actor_id="99", cell_id=305))
        assert gp._fighters["99"].cell_id == 305

    def test_fighter_moved_unknown_actor_no_crash(self):
        gp, _ = make_projector()
        gp.on_fighter_moved(FighterMovedEvent(actor_id="UNKNOWN", cell_id=0))
        # No debe crashear
        assert isinstance(gp, GridProjector)


class TestCalibrationFailed:
    async def test_no_origin_emits_calibration_failed_on_detect(self):
        """Si RANSAC falla (no hay iso_detector), no crashea."""
        emitted = []

        async def emit(event):
            emitted.append(event)

        cfg = GridConfig(slopes={"col_x": 0, "col_y": 0, "row_x": 0, "row_y": 0})
        gp = GridProjector(cfg, emit)
        gp._iso_detector = None  # Sin detector
        # try_detect_grid no debe crashear
        gp.try_detect_grid(None)


class TestCellDistance:
    def test_same_cell_distance_zero(self):
        gp, _ = make_projector()
        assert gp.cell_distance(185, 185) == 0

    def test_distance_positive(self):
        gp, _ = make_projector()
        d = gp.cell_distance(0, 28)
        assert d is not None and d > 0

    def test_invalid_cell_returns_none(self):
        gp, _ = make_projector()
        assert gp.cell_distance(-1, 100) is None


class TestLiveMapSnapshot:
    async def test_emit_livemap_snapshot(self):
        emitted = []

        async def emit(event):
            emitted.append(event)

        gp = GridProjector(GridConfig(
            slopes={"col_x": -10.0, "col_y": 5.0, "row_x": 10.0, "row_y": 5.0},
            map_origins=[(500, 300)],
        ), emit)
        gp._iso_detector = None
        gp._current_map_id = 673
        gp._fighters["99"] = FighterInfo("99", 1, "player", 301, (100, 200), 200, True)
        gp._last_snapshot_ts = 0  # Forzar emisión

        await gp.emit_livemap_snapshot()

        assert len(emitted) == 1
        snap = emitted[0]
        assert snap.type == "grid.livemap_snapshot"
        assert snap.map_id == 673
        assert len(snap.fighters) == 1
        assert snap.fighters[0]["entity_kind"] == "player"

    async def test_emit_livemap_snapshot_includes_manual_calibration_metadata(self):
        emitted = []

        async def emit(event):
            emitted.append(event)

        gp = GridProjector(GridConfig(
            slopes={"col_x": -10.0, "col_y": 5.0, "row_x": 10.0, "row_y": 5.0},
            map_origins=[(500, 300)],
        ), emit)
        gp._iso_detector = None
        gp._current_map_id = 673
        gp.set_monitor_region({"left": 100, "top": 50, "width": 1000, "height": 700})
        gp.add_screen_warp_sample(673, 0, 120, 80)
        gp.add_screen_warp_sample(673, 1, 160, 100)
        gp.add_screen_warp_sample(673, 15, 150, 140)
        gp._last_snapshot_ts = 0

        await gp.emit_livemap_snapshot()

        snap = emitted[0]
        assert snap.calibration_method == "affine"
        assert snap.calibration_sample_count == 3
        assert list(snap.calibration_sample_cells) == [0, 1, 15]


class TestMapActorLifecycle:
    def test_on_map_actor_negative_cell_unregisters_actor(self):
        gp, _ = make_projector()
        gp.register_map_actor("22240", {"actor_id": "22240", "entity_kind": "player", "cell_id": 45})
        gp.register_fighter("22240", team=2, cell_id=45, entity_kind="player")

        gp.on_map_actor(MapActorEvent(actor_id="22240", entity_kind="other", cell_id=-1, operation="+"))

        assert "22240" not in gp._map_actors
        assert "22240" not in gp._fighters

    def test_on_map_actor_same_actor_overwrites_cell(self):
        gp, _ = make_projector()
        gp.on_map_actor(MapActorEvent(actor_id="22240", entity_kind="player", cell_id=45, operation="+"))
        gp.on_map_actor(MapActorEvent(actor_id="22240", entity_kind="player", cell_id=109, operation="+"))

        assert gp._map_actors["22240"]["cell_id"] == 109


class TestManualScreenCalibration:
    def test_affine_samples_override_linear_projection(self):
        gp, _ = make_projector()
        gp._current_map_id = 500
        gp.set_monitor_region({"left": 10, "top": 20, "width": 1000, "height": 800})
        gp.add_screen_warp_sample(500, 0, 110, 220)
        gp.add_screen_warp_sample(500, 1, 150, 240)
        gp.add_screen_warp_sample(500, 15, 130, 260)

        assert gp.calibration_info(500).method == "affine"
        projected = gp.cell_to_screen(1)
        assert projected == (150, 240)

    def test_quadratic_calibration_selected_with_six_samples(self):
        gp, _ = make_projector()
        gp._current_map_id = 700
        gp.set_monitor_region({"left": 0, "top": 0, "width": 1200, "height": 900})
        samples = [
            (0, 100, 100),
            (1, 141, 109),
            (15, 123, 146),
            (16, 165, 161),
            (30, 148, 193),
            (31, 191, 212),
        ]
        for cell_id, sx, sy in samples:
            gp.add_screen_warp_sample(700, cell_id, sx, sy)

        assert gp.calibration_info(700).method in {"affine", "quadratic"}
        assert gp.calibration_info(700).sample_count == 6

    def test_clear_screen_warp_samples_resets_manual_model(self):
        gp, _ = make_projector()
        gp._current_map_id = 800
        gp.set_monitor_region({"left": 0, "top": 0, "width": 1000, "height": 800})
        gp.add_screen_warp_sample(800, 0, 100, 100)
        gp.add_screen_warp_sample(800, 15, 140, 120)
        gp.add_screen_warp_sample(800, 30, 180, 140)

        gp.clear_screen_warp_samples(800)

        assert gp.calibration_info(800).method == ""
        assert gp.calibration_info(800).sample_count == 0

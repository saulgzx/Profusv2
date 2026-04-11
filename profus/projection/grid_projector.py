"""
profus/projection/grid_projector.py — Mantiene el modelo de celdas del mapa.

Lógica completamente extraída de grid_detector.py de v1.
Recibe eventos del EventBus. Proyecta cell_id → (screen_x, screen_y).
Emite LiveMapSnapshotEvent con frecuencia configurable (default: 2 FPS).

Prioridad de origen (PRESERVADA de v1):
  1. detected_origin    → RANSAC con score >= 2 y spread <= 300px
  2. fingerprint_origin → origen persistido por fingerprint de GIC
  3. map_id_origin      → origen asociado al map_id de GDM
  4. fallback_origin    → primer origen de map_origins (map_idx=0)

Constantes preservadas:
  _GAME_BOTTOM = 0.70  → excluye retratos del PJ en barra inferior
  RANSAC min score = 2
  RANSAC max spread = 300px
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from profus.domain.events import (
    ActorStatsEvent,
    ArenaStateEvent,
    BotEvent,
    FighterMovedEvent,
    GridCalibrationFailedEvent,
    GridCalibratedEvent,
    LiveMapSnapshotEvent,
    MapActorEvent,
    MapLoadedEvent,
)

logger = logging.getLogger(__name__)

# Constantes preservadas de v1
_GAME_BOTTOM = 0.70
_RANSAC_MIN_SCORE = 2
_RANSAC_MAX_SPREAD = 300.0


@dataclass
class GridConfig:
    slopes: dict = field(default_factory=lambda: {
        "col_x": -357.43,
        "col_y": 18.0,
        "row_x": -321.0,
        "row_y": 54.0,
    })
    map_origins: list = field(default_factory=list)
    map_origins_by_fingerprint: dict = field(default_factory=dict)
    map_origins_by_map_id: dict = field(default_factory=dict)
    screen_warp_samples_by_map_id: dict = field(default_factory=dict)
    game_bottom: float = _GAME_BOTTOM
    ransac_min_score: int = _RANSAC_MIN_SCORE
    ransac_max_spread_px: float = _RANSAC_MAX_SPREAD
    snapshot_interval_s: float = 0.5


@dataclass
class FighterInfo:
    id: str
    team: int
    entity_kind: str
    cell_id: int
    screen_xy: tuple
    hp: int
    alive: bool


@dataclass
class CalibrationInfo:
    method: str = ""
    sample_count: int = 0
    rms_error: float = 0.0
    max_error: float = 0.0


class GridProjector:
    """
    Encapsula IsoGridDetector de v1. Recibe eventos del EventBus y mantiene
    el modelo de celdas del mapa actual.

    En v2 se puede usar directamente o con un mock en tests (evitando OpenCV real).
    """

    def __init__(
        self,
        config: GridConfig,
        emit: Callable[[BotEvent], Awaitable[None]],
    ) -> None:
        self._config = config
        self._emit = emit
        self._current_map_id: int = -1
        self._current_fingerprint: str = ""
        self._detected_origin: tuple | None = None
        self._active_origin: tuple | None = None
        self._fighters: dict[str, FighterInfo] = {}
        self._map_actors: dict[str, dict] = {}   # actor_id → datos completos GM para panel
        self._resources: list = []
        self._last_snapshot_ts: float = 0.0
        self._pending_gic_entries: list = []
        self._monitor_region: dict | None = None
        self._screen_warp_samples_by_map_id: dict[str, list[dict]] = {
            str(k): [dict(item) for item in (v or [])]
            for k, v in dict(config.screen_warp_samples_by_map_id or {}).items()
        }
        self._calibration_info_by_map_id: dict[str, CalibrationInfo] = {}

        # Intentar importar IsoGridDetector de v1
        self._iso_detector = None
        self._try_import_detector()
        self._rebuild_all_calibration_models()

    def _try_import_detector(self) -> None:
        try:
            import sys, os
            src_path = os.path.join(os.path.dirname(__file__), "..", "..", "src")
            if src_path not in sys.path:
                sys.path.insert(0, src_path)
            from grid_detector import IsoGridDetector  # type: ignore
            self._iso_detector = IsoGridDetector(
                slopes=self._config.slopes,
                map_origins=self._config.map_origins,
            )
            logger.info("GridProjector: IsoGridDetector de v1 cargado")
        except ImportError:
            logger.warning("GridProjector: IsoGridDetector no disponible (modo sin visión)")

    # ------------------------------------------------------------------
    # Handlers de eventos
    # ------------------------------------------------------------------

    def on_arena_state(self, event: ArenaStateEvent) -> None:
        """Recibe GIC: guarda entries para RANSAC en próximo frame."""
        self._pending_gic_entries = list(event.fighters)
        self._current_fingerprint = event.fingerprint
        # Actualizar origin desde fingerprint si está en config
        if event.fingerprint in (self._config.map_origins_by_fingerprint or {}):
            self._active_origin = tuple(
                self._config.map_origins_by_fingerprint[event.fingerprint]
            )
            logger.debug("GridProjector: usando fingerprint origin %s", self._active_origin)

    def on_map_loaded(self, event: MapLoadedEvent) -> None:
        """Recibe GDM: resetea estado, busca origen por map_id."""
        self._current_map_id = event.map_id
        self._detected_origin = None
        self._fighters.clear()
        self._map_actors.clear()
        self._pending_gic_entries.clear()
        # Buscar origen por map_id
        map_id_str = str(event.map_id)
        if map_id_str in (self._config.map_origins_by_map_id or {}):
            self._active_origin = tuple(
                self._config.map_origins_by_map_id[map_id_str]
            )
            logger.debug("GridProjector: usando map_id origin %s", self._active_origin)
        elif self._config.map_origins:
            self._active_origin = tuple(self._config.map_origins[0])
            logger.debug("GridProjector: usando fallback origin %s", self._active_origin)
        else:
            self._active_origin = None

    def on_fighter_moved(self, event: FighterMovedEvent) -> None:
        """Actualiza posición de actor → re-proyectar."""
        logger.info("fighter_moved: actor=%s cell=%s known=%s", event.actor_id, event.cell_id, event.actor_id in self._fighters)
        if event.actor_id in self._fighters:
            existing = self._fighters[event.actor_id]
            screen_xy = self.cell_to_screen(event.cell_id) or existing.screen_xy
            self._fighters[event.actor_id] = FighterInfo(
                id=existing.id,
                team=existing.team,
                entity_kind=existing.entity_kind,
                cell_id=event.cell_id,
                screen_xy=screen_xy,
                hp=existing.hp,
                alive=existing.alive,
            )
        # Sincronizar también _map_actors si el actor está registrado en el panel GM
        if event.actor_id in self._map_actors:
            actor = self._map_actors[event.actor_id]
            screen_xy = self.cell_to_screen(event.cell_id)
            self.register_map_actor(event.actor_id, {
                **actor,
                "cell_id": event.cell_id,
                "screen_xy": list(screen_xy) if screen_xy else actor.get("screen_xy", [])
            })

    def on_map_actor(self, event: MapActorEvent) -> None:
        """Registra o elimina entidades genéricas (players, npcs, etc) para el LiveMap."""
        if event.entity_kind == "removed" or event.operation in {"-", "~"} or event.cell_id < 0:
            self.unregister_actor(event.actor_id)
        else:
            screen_xy = self.cell_to_screen(event.cell_id)
            existing = self._map_actors.get(event.actor_id, {})
            self.register_map_actor(event.actor_id, {
                **existing,
                "actor_id": event.actor_id,
                "entity_kind": event.entity_kind,
                "cell_id": event.cell_id,
                "screen_xy": list(screen_xy) if screen_xy else [],
            })

    def on_actor_stats(self, event: ActorStatsEvent) -> None:
        """Actualiza HP, PA, PM, cell_id de actor."""
        if event.actor_id in self._fighters:
            existing = self._fighters[event.actor_id]
            alive = event.hp >= 0
            self._fighters[event.actor_id] = FighterInfo(
                id=existing.id,
                team=existing.team,
                entity_kind=existing.entity_kind,
                cell_id=event.cell_id,
                screen_xy=self.cell_to_screen(event.cell_id) or existing.screen_xy,
                hp=event.hp,
                alive=alive,
            )

    def register_fighter(
        self,
        fighter_id: str,
        team: int,
        cell_id: int,
        hp: int = 0,
        entity_kind: str = "fighter",
    ) -> None:
        """Registra un fighter (llamado desde join_fighter handler o map_actor mob_group)."""
        screen_xy = self.cell_to_screen(cell_id) or ()
        self._fighters[fighter_id] = FighterInfo(
            id=fighter_id,
            team=team,
            entity_kind=entity_kind,
            cell_id=cell_id,
            screen_xy=screen_xy,
            hp=hp,
            alive=True,
        )

    def unregister_actor(self, actor_id: str) -> None:
        """Elimina un actor del mapa (GM- o mob derrotado)."""
        self._fighters.pop(actor_id, None)
        self._map_actors.pop(actor_id, None)

    def register_map_actor(self, actor_id: str, entity_data: dict) -> None:
        """Guarda los datos completos de un actor del mapa (para panel de entidades)."""
        # Calcular grid_xy para display
        cell_id = entity_data.get("cell_id", -1)
        gx, gy = (0, 0)
        if 0 <= cell_id < 1000:
            gx, gy = self._cell_to_grid(cell_id)
        self._map_actors[actor_id] = {**entity_data, "grid_xy": [gx, gy]}

    def set_monitor_region(self, region: dict | None) -> None:
        """Actualiza la región actual del juego/ventana para proyecciones relativas."""
        if not region:
            self._monitor_region = None
            return
        try:
            self._monitor_region = {
                "left": int(region.get("left", 0)),
                "top": int(region.get("top", 0)),
                "width": int(region.get("width", 0)),
                "height": int(region.get("height", 0)),
            }
        except Exception:
            self._monitor_region = None

    def add_screen_warp_sample(
        self,
        map_id: int,
        cell_id: int,
        screen_x: int,
        screen_y: int,
        actor_id: str = "",
        entity_kind: str = "",
    ) -> dict | None:
        """Registra una muestra manual map_id/cell_id -> punto real de pantalla."""
        if map_id < 0 or cell_id < 0:
            return None
        grid_x, grid_y = self._cell_to_grid(cell_id)
        region = self._monitor_region or {"left": 0, "top": 0, "width": 0, "height": 0}
        sample = {
            "cell_id": int(cell_id),
            "grid_x": int(grid_x),
            "grid_y": int(grid_y),
            "screen_x": int(screen_x - int(region.get("left", 0))),
            "screen_y": int(screen_y - int(region.get("top", 0))),
            "canvas_width": int(region.get("width", 0)),
            "canvas_height": int(region.get("height", 0)),
            "actor_id": str(actor_id or ""),
            "entity_kind": str(entity_kind or ""),
            "saved_at": time.time(),
        }
        key = str(map_id)
        samples = [dict(item) for item in self._screen_warp_samples_by_map_id.get(key, [])]
        samples = [item for item in samples if int(item.get("cell_id", -1)) != int(cell_id)]
        samples.append(sample)
        self._screen_warp_samples_by_map_id[key] = samples
        self._rebuild_calibration_model(map_id)
        logger.info("GridProjector: muestra manual guardada map_id=%s cell=%s pos=(%s,%s)", map_id, cell_id, screen_x, screen_y)
        return dict(sample)

    def set_as_default_samples(self) -> list[dict]:
        """
        Copia las muestras del mapa actual a la clave '_default', usada como
        fallback en todos los mapas sin calibración propia.
        Retorna las muestras copiadas (lista vacía si no hay suficientes).
        """
        key = str(self._current_map_id)
        samples = [dict(s) for s in self._screen_warp_samples_by_map_id.get(key, [])]
        if len(samples) < 3:
            logger.warning("GridProjector: no hay suficientes muestras en map_id=%s para establecer como predeterminadas", self._current_map_id)
            return []
        self._screen_warp_samples_by_map_id["_default"] = samples
        self._rebuild_calibration_model_key("_default")
        logger.info("GridProjector: muestras predeterminadas establecidas desde map_id=%s (%d muestras)", self._current_map_id, len(samples))
        return samples

    def clear_screen_warp_samples(self, map_id: int) -> None:
        key = str(map_id)
        self._screen_warp_samples_by_map_id.pop(key, None)
        self._calibration_info_by_map_id.pop(key, None)

    def calibration_info(self, map_id: int | None = None) -> CalibrationInfo:
        key = str(self._current_map_id if map_id is None else map_id)
        return self._calibration_info_by_map_id.get(key, CalibrationInfo())

    def current_origin(self) -> tuple | None:
        return self._effective_origin()

    @staticmethod
    def _cell_to_grid(cell_id: int) -> tuple[int, int]:
        """Convierte cell_id a (grid_x, grid_y). Mismo algoritmo que LiveMapView.xaml.cs."""
        w = 15
        row_block  = cell_id // ((w * 2) - 1)
        row_offset = cell_id - row_block * ((w * 2) - 1)
        gy = row_block - (row_offset % w)
        gx = (cell_id - (w - 1) * gy) // w
        return (gx, gy)

    # ------------------------------------------------------------------
    # Detección de grid (RANSAC)
    # ------------------------------------------------------------------

    def try_detect_grid(self, frame) -> None:
        """
        Intenta RANSAC con los aros detectados en frame.
        Si score >= 2 y spread <= 300px → emit GridCalibratedEvent + persist
        Si falla → emit GridCalibrationFailedEvent (fix Issue #3)
        """
        if self._iso_detector is None:
            return

        try:
            import numpy as np
            h, w = frame.shape[:2]
            bottom_crop = int(h * self._config.game_bottom)
            cropped = frame[:bottom_crop, :]

            result = self._iso_detector.detect(cropped, self._pending_gic_entries)
            if result is None:
                asyncio.create_task(self._emit(GridCalibrationFailedEvent(
                    reason="ransac_failed",
                    rings_detected=0,
                    map_id=self._current_map_id,
                    fingerprint=self._current_fingerprint,
                )))
                return

            origin, score, spread = result
            if score < self._config.ransac_min_score or spread > self._config.ransac_max_spread_px:
                asyncio.create_task(self._emit(GridCalibrationFailedEvent(
                    reason="insufficient_rings",
                    rings_detected=score,
                    map_id=self._current_map_id,
                    fingerprint=self._current_fingerprint,
                )))
                return

            # RANSAC exitoso
            self._detected_origin = tuple(origin)
            self._active_origin = self._detected_origin
            # Persistir en config por fingerprint
            if self._current_fingerprint:
                if self._config.map_origins_by_fingerprint is None:
                    self._config.map_origins_by_fingerprint = {}
                self._config.map_origins_by_fingerprint[self._current_fingerprint] = list(origin)

            asyncio.create_task(self._emit(GridCalibratedEvent(
                origin=self._detected_origin,
                score=score,
                spread=float(spread),
                fingerprint=self._current_fingerprint,
                map_id=self._current_map_id,
            )))

        except Exception as e:
            logger.error("GridProjector: error en RANSAC: %s", e)
            asyncio.create_task(self._emit(GridCalibrationFailedEvent(
                reason=f"exception: {e}",
                rings_detected=0,
                map_id=self._current_map_id,
                fingerprint=self._current_fingerprint,
            )))

    # ------------------------------------------------------------------
    # Proyección cell_id → screen
    # ------------------------------------------------------------------

    def _rebuild_all_calibration_models(self) -> None:
        for key in list(self._screen_warp_samples_by_map_id.keys()):
            self._rebuild_calibration_model_key(key)

    def _rebuild_calibration_model(self, map_id: int) -> None:
        self._rebuild_calibration_model_key(str(map_id))

    def _rebuild_calibration_model_key(self, key: str) -> None:
        samples = self._screen_warp_samples_by_map_id.get(key, [])
        info = self._fit_screen_warp_model(samples)
        self._calibration_info_by_map_id[key] = info

    def _fit_screen_warp_model(self, samples: list[dict]) -> CalibrationInfo:
        try:
            import numpy as np
        except Exception:
            return CalibrationInfo()

        unique_rows: list[tuple[float, float, float, float]] = []
        seen: set[tuple[int, int]] = set()
        region = self._monitor_region or {}
        current_width = max(int(region.get("width", 0)), 1)
        current_height = max(int(region.get("height", 0)), 1)

        for sample in sorted(samples, key=lambda item: float(item.get("saved_at", 0.0) or 0.0), reverse=True):
            try:
                gx = float(sample.get("grid_x"))
                gy = float(sample.get("grid_y"))
                screen_x = float(sample.get("screen_x"))
                screen_y = float(sample.get("screen_y"))
            except (TypeError, ValueError):
                continue
            sample_key = (int(gx), int(gy))
            if sample_key in seen:
                continue
            seen.add(sample_key)
            saved_width = max(int(sample.get("canvas_width", current_width) or current_width), 1)
            saved_height = max(int(sample.get("canvas_height", current_height) or current_height), 1)
            scaled_x = screen_x * (current_width / saved_width)
            scaled_y = screen_y * (current_height / saved_height)
            unique_rows.append((gx, gy, scaled_x, scaled_y))

        if len(unique_rows) < 3:
            return CalibrationInfo(sample_count=len(unique_rows))

        def _solve(design_matrix, target_x, target_y, method: str) -> CalibrationInfo | None:
            if np.linalg.matrix_rank(design_matrix) < design_matrix.shape[1]:
                return None
            coef_x, _, _, _ = np.linalg.lstsq(design_matrix, target_x, rcond=None)
            coef_y, _, _, _ = np.linalg.lstsq(design_matrix, target_y, rcond=None)
            pred_x = design_matrix @ coef_x
            pred_y = design_matrix @ coef_y
            residuals = np.sqrt((pred_x - target_x) ** 2 + (pred_y - target_y) ** 2)
            return CalibrationInfo(
                method=method,
                sample_count=len(unique_rows),
                rms_error=float(np.sqrt(np.mean(residuals ** 2))) if len(residuals) else 0.0,
                max_error=float(np.max(residuals)) if len(residuals) else 0.0,
            )

        rows = np.array(unique_rows, dtype=float)
        gx = rows[:, 0]
        gy = rows[:, 1]
        target_x = rows[:, 2]
        target_y = rows[:, 3]

        affine_design = np.column_stack([np.ones(len(rows)), gx, gy])
        best = _solve(affine_design, target_x, target_y, "affine")

        if len(unique_rows) >= 6:
            quad_design = np.column_stack([np.ones(len(rows)), gx, gy, gx * gy, gx * gx, gy * gy])
            quad = _solve(quad_design, target_x, target_y, "quadratic")
            if quad is not None and (best is None or quad.rms_error <= best.rms_error + 0.75):
                best = quad

        return best or CalibrationInfo(sample_count=len(unique_rows))

    def _project_with_screen_warp(self, cell_id: int) -> tuple[int, int] | None:
        map_id = self._current_map_id
        if map_id < 0:
            return None

        # Prioridad: muestras del mapa actual → muestras por defecto ("_default")
        info = self._calibration_info_by_map_id.get(str(map_id))
        samples = self._screen_warp_samples_by_map_id.get(str(map_id), [])
        if info is None or info.method not in {"affine", "quadratic"} or len(samples) < 3:
            info = self._calibration_info_by_map_id.get("_default")
            samples = self._screen_warp_samples_by_map_id.get("_default", [])

        if info is None or info.method not in {"affine", "quadratic"}:
            return None
        if len(samples) < 3:
            return None
        try:
            import numpy as np
        except Exception:
            return None

        region = self._monitor_region or {}
        current_width = max(int(region.get("width", 0)), 1)
        current_height = max(int(region.get("height", 0)), 1)

        rows: list[tuple[float, float, float, float]] = []
        seen: set[tuple[int, int]] = set()
        for sample in sorted(samples, key=lambda item: float(item.get("saved_at", 0.0) or 0.0), reverse=True):
            try:
                gx = float(sample.get("grid_x"))
                gy = float(sample.get("grid_y"))
                sx = float(sample.get("screen_x"))
                sy = float(sample.get("screen_y"))
            except (TypeError, ValueError):
                continue
            sample_key = (int(gx), int(gy))
            if sample_key in seen:
                continue
            seen.add(sample_key)
            saved_width = max(int(sample.get("canvas_width", current_width) or current_width), 1)
            saved_height = max(int(sample.get("canvas_height", current_height) or current_height), 1)
            rows.append((
                gx,
                gy,
                sx * (current_width / saved_width),
                sy * (current_height / saved_height),
            ))

        if len(rows) < 3:
            return None

        data = np.array(rows, dtype=float)
        gx = data[:, 0]
        gy = data[:, 1]
        target_x = data[:, 2]
        target_y = data[:, 3]

        if info.method == "quadratic" and len(rows) >= 6:
            design = np.column_stack([np.ones(len(rows)), gx, gy, gx * gy, gx * gx, gy * gy])
            pred_basis = np.array([1.0, *self._screen_warp_basis(cell_id, quadratic=True)], dtype=float)
        else:
            design = np.column_stack([np.ones(len(rows)), gx, gy])
            pred_basis = np.array([1.0, *self._screen_warp_basis(cell_id, quadratic=False)], dtype=float)

        if np.linalg.matrix_rank(design) < design.shape[1]:
            return None

        coef_x, _, _, _ = np.linalg.lstsq(design, target_x, rcond=None)
        coef_y, _, _, _ = np.linalg.lstsq(design, target_y, rcond=None)
        local_x = float(pred_basis @ coef_x)
        local_y = float(pred_basis @ coef_y)
        return (
            int(round(int(region.get("left", 0)) + local_x)),
            int(round(int(region.get("top", 0)) + local_y)),
        )

    def _screen_warp_basis(self, cell_id: int, quadratic: bool) -> list[float]:
        grid_x, grid_y = self._cell_to_grid(cell_id)
        gx = float(grid_x)
        gy = float(grid_y)
        if quadratic:
            return [gx, gy, gx * gy, gx * gx, gy * gy]
        return [gx, gy]

    def cell_to_screen(self, cell_id: int) -> tuple | None:
        """
        Proyecta cell_id a (screen_x, screen_y) usando origin + slopes.
        Retorna None si no hay origin disponible.
        """
        warped = self._project_with_screen_warp(cell_id)
        if warped is not None:
            return warped
        origin = self._effective_origin()
        if origin is None:
            return None
        slopes = self._config.slopes
        ox, oy = origin
        row = cell_id // 14
        col = cell_id % 14
        x = int(ox + col * slopes["col_x"] + row * slopes["row_x"])
        y = int(oy + col * slopes["col_y"] + row * slopes["row_y"])
        return (x, y)

    def _effective_origin(self) -> tuple | None:
        """
        Prioridad de origen:
        1. detected_origin (RANSAC)
        2. fingerprint_origin (config)
        3. map_id_origin (config)
        4. fallback (primero de map_origins)
        """
        if self._detected_origin:
            return self._detected_origin
        if self._current_fingerprint and self._current_fingerprint in (self._config.map_origins_by_fingerprint or {}):
            return tuple(self._config.map_origins_by_fingerprint[self._current_fingerprint])
        if self._current_map_id != -1:
            k = str(self._current_map_id)
            if k in (self._config.map_origins_by_map_id or {}):
                return tuple(self._config.map_origins_by_map_id[k])
        if self._config.map_origins:
            return tuple(self._config.map_origins[0])
        return None

    # ------------------------------------------------------------------
    # Helpers de geometría
    # ------------------------------------------------------------------

    def cell_distance(self, cell_a: int, cell_b: int) -> int | None:
        """Distancia en celdas (Manhattan isométrica) entre dos cell_ids."""
        if cell_a < 0 or cell_b < 0:
            return None
        row_a, col_a = divmod(cell_a, 14)
        row_b, col_b = divmod(cell_b, 14)
        return abs(row_a - row_b) + abs(col_a - col_b)

    def has_line_of_sight(self, cell_a: int, cell_b: int) -> bool:
        """
        Verifica línea de visión entre dos celdas.
        Implementación simplificada: True si distancia <= 8.
        En v1 real esto usa IsoGridDetector.has_los().
        """
        if self._iso_detector and hasattr(self._iso_detector, "has_los"):
            try:
                return self._iso_detector.has_los(cell_a, cell_b)
            except Exception:
                pass
        # Fallback: asumir LoS si distancia <= 8
        dist = self.cell_distance(cell_a, cell_b)
        return dist is not None and dist <= 8

    # ------------------------------------------------------------------
    # LiveMap snapshot
    # ------------------------------------------------------------------

    async def emit_livemap_snapshot(self) -> None:
        """Construye y emite LiveMapSnapshotEvent."""
        now = time.time()
        if now - self._last_snapshot_ts < self._config.snapshot_interval_s:
            return
        self._last_snapshot_ts = now

        # Obtener cell_count real del XML si está disponible
        try:
            from profus.config.map_data import get_cell_count
            cell_count = get_cell_count(self._current_map_id)
        except Exception:
            cell_count = 560

        # Recuperación: registrar actores visibles que no estén aún en _fighters
        for actor_id, data in self._map_actors.items():
            entity_kind = str(data.get("entity_kind", "other"))
            if actor_id not in self._fighters and entity_kind in {"player", "npc", "other"}:
                cell_id = data.get("cell_id", -1)
                screen_xy = self.cell_to_screen(cell_id) or ()
                team = 3 if entity_kind == "npc" else 2
                self._fighters[actor_id] = FighterInfo(
                    id=actor_id, team=team, entity_kind=entity_kind, cell_id=cell_id,
                    screen_xy=screen_xy, hp=100, alive=True,
                )

        kind_order = {"npc": 0, "mob_group": 1, "player": 2, "other": 3, "fighter": 4}
        fighters_tuple = tuple(
            {
                "actor_id": f.id,
                "team_id":  f.team,
                "entity_kind": f.entity_kind,
                "cell_id":  f.cell_id,
                "screen_xy": list(f.screen_xy),
                "hp":       f.hp,
                "is_alive": f.alive,
            }
            for f in sorted(
                self._fighters.values(),
                key=lambda item: (kind_order.get(item.entity_kind, 9), item.cell_id, item.id),
            )
        )

        map_actors_sorted = tuple(
            sorted(
                self._map_actors.values(),
                key=lambda item: (
                    kind_order.get(str(item.get("entity_kind", "")), 9),
                    int(item.get("cell_id", -1)),
                    str(item.get("actor_id", "")),
                ),
            )
        )

        # Log para diagnóstico visible en GUI
        other_count = sum(1 for f in self._fighters.values() if f.team != 0)
        mob_count   = sum(1 for f in self._fighters.values() if f.team == 0)
        calibration = self.calibration_info(self._current_map_id)
        sample_cells = tuple(
            sorted(
                int(sample.get("cell_id", -1))
                for sample in self._screen_warp_samples_by_map_id.get(str(self._current_map_id), [])
                if int(sample.get("cell_id", -1)) >= 0
            )
        )
        if other_count > 0 or mob_count > 0:
            logger.info("[LiveMap] fighters: %d mobs + %d players/others | map_actors: %d",
                        mob_count, other_count, len(self._map_actors))
        await self._emit(LiveMapSnapshotEvent(
            map_id=self._current_map_id,
            origin=self._effective_origin() or (),
            slopes=dict(self._config.slopes),
            fighters=fighters_tuple,
            resources=tuple(self._resources),
            grid_score=self.calibration_score,
            cell_count=cell_count,
            map_actors=map_actors_sorted,
            calibration_method=calibration.method,
            calibration_sample_count=calibration.sample_count,
            calibration_rms_error=calibration.rms_error,
            calibration_max_error=calibration.max_error,
            calibration_sample_cells=sample_cells,
        ))

    def set_resources(self, resources: list) -> None:
        """Actualiza la lista de recursos del mapa actual."""
        self._resources = list(resources)

    @property
    def calibration_score(self) -> int:
        """Score de la calibración actual (0 si no calibrado)."""
        calibration = self.calibration_info(self._current_map_id)
        if calibration.method == "quadratic":
            return 4
        if calibration.method == "affine":
            return 3
        return 0 if self._detected_origin is None else _RANSAC_MIN_SCORE

    @property
    def is_calibrated(self) -> bool:
        calibration = self.calibration_info(self._current_map_id)
        return calibration.method in {"affine", "quadratic"} or self._effective_origin() is not None

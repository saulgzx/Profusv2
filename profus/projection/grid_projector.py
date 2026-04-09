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
    game_bottom: float = _GAME_BOTTOM
    ransac_min_score: int = _RANSAC_MIN_SCORE
    ransac_max_spread_px: float = _RANSAC_MAX_SPREAD
    snapshot_interval_s: float = 0.5


@dataclass
class FighterInfo:
    id: str
    team: int
    cell_id: int
    screen_xy: tuple
    hp: int
    alive: bool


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
        self._resources: list = []
        self._last_snapshot_ts: float = 0.0
        self._pending_gic_entries: list = []

        # Intentar importar IsoGridDetector de v1
        self._iso_detector = None
        self._try_import_detector()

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
        if event.fingerprint in self._config.map_origins_by_fingerprint:
            self._active_origin = tuple(
                self._config.map_origins_by_fingerprint[event.fingerprint]
            )
            logger.debug("GridProjector: usando fingerprint origin %s", self._active_origin)

    def on_map_loaded(self, event: MapLoadedEvent) -> None:
        """Recibe GDM: resetea estado, busca origen por map_id."""
        self._current_map_id = event.map_id
        self._detected_origin = None
        self._fighters.clear()
        self._pending_gic_entries.clear()
        # Buscar origen por map_id
        map_id_str = str(event.map_id)
        if map_id_str in self._config.map_origins_by_map_id:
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
        if event.actor_id in self._fighters:
            existing = self._fighters[event.actor_id]
            screen_xy = self.cell_to_screen(event.cell_id) or existing.screen_xy
            self._fighters[event.actor_id] = FighterInfo(
                id=existing.id,
                team=existing.team,
                cell_id=event.cell_id,
                screen_xy=screen_xy,
                hp=existing.hp,
                alive=existing.alive,
            )

    def on_actor_stats(self, event: ActorStatsEvent) -> None:
        """Actualiza HP, PA, PM, cell_id de actor."""
        if event.actor_id in self._fighters:
            existing = self._fighters[event.actor_id]
            alive = event.hp >= 0
            self._fighters[event.actor_id] = FighterInfo(
                id=existing.id,
                team=existing.team,
                cell_id=event.cell_id,
                screen_xy=self.cell_to_screen(event.cell_id) or existing.screen_xy,
                hp=event.hp,
                alive=alive,
            )

    def register_fighter(self, fighter_id: str, team: int, cell_id: int, hp: int = 0) -> None:
        """Registra un fighter (llamado desde join_fighter handler)."""
        screen_xy = self.cell_to_screen(cell_id) or ()
        self._fighters[fighter_id] = FighterInfo(
            id=fighter_id,
            team=team,
            cell_id=cell_id,
            screen_xy=screen_xy,
            hp=hp,
            alive=True,
        )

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

    def cell_to_screen(self, cell_id: int) -> tuple | None:
        """
        Proyecta cell_id a (screen_x, screen_y) usando origin + slopes.
        Retorna None si no hay origin disponible.
        """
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
        if self._current_fingerprint and self._current_fingerprint in self._config.map_origins_by_fingerprint:
            return tuple(self._config.map_origins_by_fingerprint[self._current_fingerprint])
        if self._current_map_id != -1:
            k = str(self._current_map_id)
            if k in self._config.map_origins_by_map_id:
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

        fighters_tuple = tuple(
            {
                "id": f.id,
                "team": f.team,
                "cell_id": f.cell_id,
                "screen_xy": list(f.screen_xy),
                "hp": f.hp,
                "alive": f.alive,
            }
            for f in self._fighters.values()
        )

        await self._emit(LiveMapSnapshotEvent(
            map_id=self._current_map_id,
            origin=self._effective_origin() or (),
            slopes=dict(self._config.slopes),
            fighters=fighters_tuple,
            resources=tuple(self._resources),
        ))

    def set_resources(self, resources: list) -> None:
        """Actualiza la lista de recursos del mapa actual."""
        self._resources = list(resources)

    @property
    def calibration_score(self) -> int:
        """Score de la calibración actual (0 si no calibrado)."""
        return 0 if self._detected_origin is None else _RANSAC_MIN_SCORE

    @property
    def is_calibrated(self) -> bool:
        return self._effective_origin() is not None

"""
profus/ingestion/vision_adapter.py — Detector de UI elements únicamente.

NO detecta mobs (sniffer via GM → mob_group).
NO detecta recursos (sniffer via GM + posiciones de config).
SOLO detecta templates de UI necesarios para interacción.

Templates UI activos (assets/templates/ui/):
  Atacar.png  → iniciar combate
  Unirse.png  → unirse a combate
  Segar.png   → cosechar recurso
  OK.png      → dismiss popup level-up
  Cerrar.png  → fin de combate
  Listo.png   → fase de colocación
  Utilizar.png→ zaap / elemento interactivo

Polling: default 200ms (solo template matching de UI, no OpenCV complejo).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

from profus.domain.events import BotEvent, UIElementEvent

logger = logging.getLogger(__name__)

# Templates activos
UI_TEMPLATES = [
    "Atacar",
    "Unirse",
    "Segar",
    "OK",
    "Cerrar",
    "Listo",
    "Utilizar",
]

# Crop del game region (preservado de v1)
_REFINE_GAME_LEFT   = 0.14
_REFINE_GAME_RIGHT  = 0.90
_REFINE_GAME_TOP    = 0.09
_REFINE_GAME_BOTTOM = 0.70


@dataclass
class VisionConfig:
    poll_interval_ms: float = 200.0
    ui_threshold: float = 0.85
    active_templates: list = field(default_factory=lambda: list(UI_TEMPLATES))
    templates_dir: str = "assets/templates/ui"
    screen_width: int = 1920
    screen_height: int = 1080
    game_left: float = _REFINE_GAME_LEFT
    game_right: float = _REFINE_GAME_RIGHT
    game_top: float = _REFINE_GAME_TOP
    game_bottom: float = _REFINE_GAME_BOTTOM
    window_title: str = "Dofus"


class VisionAdapter:
    """
    Adapter de visión minimalista. Solo detecta UI templates.

    Envuelve Screen y Detector de v1.
    En modo test: usar FakeVisionAdapter.
    """

    def __init__(
        self,
        config: VisionConfig,
        emit: Callable[[BotEvent], Awaitable[None]],
    ) -> None:
        self._config = config
        self._emit = emit
        self._running = False
        self._task: asyncio.Task | None = None
        self._screen = None
        self._detector = None
        self._templates_loaded: dict = {}
        self._try_import_cv()

    def _try_import_cv(self) -> None:
        try:
            import sys, os
            src_path = os.path.join(os.path.dirname(__file__), "..", "..", "src")
            if src_path not in sys.path:
                sys.path.insert(0, src_path)
            from screen import Screen         # type: ignore
            from detector import Detector     # type: ignore
            self._screen = Screen(window_title=self._config.window_title)
            self._detector = Detector(threshold=self._config.ui_threshold)
            logger.info("VisionAdapter: Screen + Detector de v1 cargados")
        except ImportError:
            logger.warning("VisionAdapter: Screen/Detector no disponibles (modo sin visión)")

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._poll_loop())
        logger.info("VisionAdapter: iniciado (poll %dms)", self._config.poll_interval_ms)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _poll_loop(self) -> None:
        interval = self._config.poll_interval_ms / 1000.0
        while self._running:
            try:
                await self._detect_ui()
            except Exception as e:
                logger.error("VisionAdapter: error en poll_loop: %s", e)
            await asyncio.sleep(interval)

    async def _detect_ui(self) -> None:
        if self._screen is None or self._detector is None:
            return

        frame = self._screen.capture()
        crop = self._apply_game_crop(frame)

        for element_name in self._config.active_templates:
            try:
                pos = self._detector.find_template(crop, element_name)
                abs_pos: tuple = self._crop_to_absolute(pos) if pos else ()
                await self._emit(UIElementEvent(
                    element=element_name,
                    screen_xy=abs_pos,
                    found=pos is not None,
                ))
            except Exception as e:
                logger.debug("VisionAdapter: error detectando %s: %s", element_name, e)

    def request_capture(self):
        """Captura sincrónica on-demand (para GridProjector / RANSAC)."""
        if self._screen:
            return self._screen.capture()
        return None

    def monitor_region(self) -> dict | None:
        """Región actual de la ventana/monitor del juego en coordenadas absolutas."""
        screen = self._screen
        if screen is None:
            return None
        try:
            screen.refresh_monitor_from_window()
        except Exception:
            pass
        try:
            region = getattr(screen, "monitor", None)
            if isinstance(region, dict):
                return {
                    "left": int(region.get("left", 0)),
                    "top": int(region.get("top", 0)),
                    "width": int(region.get("width", 0)),
                    "height": int(region.get("height", 0)),
                }
        except Exception:
            return None
        return None

    def _apply_game_crop(self, frame):
        """Recorta el frame al área del juego."""
        import numpy as np
        h, w = frame.shape[:2]
        x1 = int(w * self._config.game_left)
        x2 = int(w * self._config.game_right)
        y1 = int(h * self._config.game_top)
        y2 = int(h * self._config.game_bottom)
        return frame[y1:y2, x1:x2]

    def _crop_to_absolute(self, pos: tuple) -> tuple:
        """Convierte posición en el crop a coordenadas absolutas de pantalla."""
        if not pos:
            return ()
        cfg = self._config
        gx = int(cfg.screen_width * cfg.game_left)
        gy = int(cfg.screen_height * cfg.game_top)
        return (pos[0] + gx, pos[1] + gy)


class FakeVisionAdapter:
    """
    Adapter de visión fake para tests.
    Emite UIElementEvents predefinidos sin capturar pantalla real.
    """

    def __init__(
        self,
        emit: Callable[[BotEvent], Awaitable[None]],
        ui_states: dict | None = None,
    ) -> None:
        self._emit = emit
        self._ui_states: dict = ui_states or {}  # element → (found, pos)
        self._running = False

    async def start(self) -> None:
        self._running = True

    async def stop(self) -> None:
        self._running = False

    def set_ui(self, element: str, found: bool, pos: tuple = ()) -> None:
        """Simula que un elemento de UI está visible o no."""
        self._ui_states[element] = (found, pos)

    async def emit_ui_state(self) -> None:
        """Emite el estado actual de todos los elementos configurados."""
        for element, (found, pos) in self._ui_states.items():
            await self._emit(UIElementEvent(
                element=element,
                screen_xy=pos,
                found=found,
            ))

    def request_capture(self):
        return None

    def monitor_region(self) -> dict | None:
        return None

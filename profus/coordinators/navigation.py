"""
profus/coordinators/navigation.py — NavigationCoordinator.

Gestiona rutas entre mapas. Determina el siguiente mapa en la ruta activa
y emite intents de cambio. NO lee pantalla.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from profus.domain.events import BotStateChangedEvent, FlagsUpdateEvent
from profus.domain.state import RuntimeState
from profus.executor.intents import ActionIntent, IntentType

logger = logging.getLogger(__name__)


@dataclass
class NavigationConfig:
    nav_timeout_s: float = 30.0
    empty_scans_before_move: int = 3
    max_stuck_attempts: int = 3
    # Offsets de borde de mapa para cambio de dirección (en px relativo a game region)
    map_edge_offsets: dict = field(default_factory=lambda: {
        "top":    (0.5, 0.05),   # (x_ratio, y_ratio) dentro del game region
        "bottom": (0.5, 0.92),
        "left":   (0.05, 0.5),
        "right":  (0.92, 0.5),
    })
    # Resolución del monitor (para calcular posiciones absolutas)
    screen_width: int = 1920
    screen_height: int = 1080
    game_left: float = 0.14
    game_right: float = 0.90
    game_top: float = 0.09
    game_bottom: float = 0.70


class NavigationCoordinator:
    """
    Coordinador de navegación entre mapas.
    Solo usa RuntimeState. No accede a pantalla.
    """

    def __init__(self, config: NavigationConfig | None = None) -> None:
        self._config = config or NavigationConfig()

    def decide(self, state: RuntimeState) -> list[ActionIntent]:
        bot_state = state.bot.state

        # Cambio de mapa activo
        if bot_state == "change_map":
            return self._decide_change_map(state)

        # Detectar si necesitamos navegar (muchos scans vacíos)
        if bot_state in ("scan", "scan_mobs"):
            return self._check_navigation_needed(state)

        return []

    def _decide_change_map(self, state: RuntimeState) -> list[ActionIntent]:
        nav = state.flags.get("nav", {})
        route = state.flags.get("active_route", {})
        nodes = route.get("nodes", [])

        if not nodes:
            # Sin ruta activa → volver a scan
            return [ActionIntent.set_state("scan", label="nav.no_route")]

        # Determinar el nodo actual
        current_idx = nav.get("route_idx", 0)
        current_map = state.map.coords
        # Avanzar al siguiente nodo si ya estamos en el actual
        if nodes and current_idx < len(nodes):
            node = nodes[current_idx]
            if node.get("map_coords") == current_map:
                next_idx = (current_idx + 1) % len(nodes)
                direction = nodes[next_idx].get("path", "right")
            else:
                direction = node.get("path", "right")
        else:
            direction = "right"

        # Verificar stuck
        last_map_change = nav.get("last_map_change_ts", 0.0)
        if time.time() - last_map_change > self._config.nav_timeout_s and last_map_change > 0:
            stuck_attempts = nav.get("stuck_attempts", 0) + 1
            logger.warning("NavigationCoordinator: mapa sin cambio por %.0fs (intento %d)",
                          self._config.nav_timeout_s, stuck_attempts)
            # Intentar dirección alternativa
            directions = ["top", "bottom", "left", "right"]
            alt_dir = directions[(directions.index(direction) + stuck_attempts) % 4]
            direction = alt_dir
            return [
                ActionIntent.emit(FlagsUpdateEvent(key="nav", value={**nav, "stuck_attempts": stuck_attempts})),
                *self._click_direction(direction),
            ]

        # Click en borde del mapa
        return self._click_direction(direction)

    def _check_navigation_needed(self, state: RuntimeState) -> list[ActionIntent]:
        """Si hay muchos scans vacíos y nav está habilitado → cambiar mapa."""
        route = state.flags.get("active_route", {})
        if not route.get("nodes"):
            return []
        # empty_scan_count está en flags (gestionado por FarmingCoordinator)
        return []

    def _click_direction(self, direction: str) -> list[ActionIntent]:
        """Calcula la posición de click para cambiar en una dirección."""
        cfg = self._config
        ratio = cfg.map_edge_offsets.get(direction, (0.5, 0.5))
        rx, ry = ratio

        gw = (cfg.game_right - cfg.game_left) * cfg.screen_width
        gh = (cfg.game_bottom - cfg.game_top) * cfg.screen_height
        gx = cfg.game_left * cfg.screen_width
        gy = cfg.game_top * cfg.screen_height

        x = int(gx + rx * gw)
        y = int(gy + ry * gh)

        logger.debug("NavigationCoordinator: click dirección '%s' en (%d, %d)", direction, x, y)
        return [
            ActionIntent.click((x, y), label=f"nav.change_map.{direction}"),
            ActionIntent.emit(FlagsUpdateEvent(key="nav", value={
                "last_direction": direction,
                "last_map_change_ts": time.time(),
                "stuck_attempts": 0,
            })),
        ]

"""
profus/coordinators/teleport.py — TeleportCoordinator.

Gestión del ciclo de teleportación via zaap.

Flujo de estados (según CONTRACTS.md §9):
  teleport_start
    → teleport_click_use      (espera template "Utilizar" del VisionAdapter)
    → teleport_select_dest    (hace click en destino dentro del panel zaap)
    → teleport_confirm        (espera template "OK" y confirma)
    → teleport_wait_map       (espera MapLoadedEvent con coords del destino)
    → [devuelve a estado previo vía flag "teleport_return_state"]

Trigger externo: llamar should_trigger(state) desde el loop principal,
o emitir BotStateChangedEvent("teleport_start") directamente.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from profus.domain.events import FlagsUpdateEvent
from profus.domain.state import RuntimeState
from profus.executor.intents import ActionIntent

logger = logging.getLogger(__name__)


@dataclass
class ZaapDestination:
    """Un destino de zaap configurado."""
    name: str                       # Nombre legible, ej. "Bonta"
    map_coords: str                 # Coords del mapa destino, ej. "-32,-56"
    list_screen_xy: tuple = ()      # Posición del item en el panel zaap


@dataclass
class TeleportConfig:
    zaap_screen_xy: tuple = ()              # Posición del zaap en pantalla (para click inicial)
    destinations: list = field(default_factory=list)   # list[ZaapDestination | dict]
    utilizar_timeout_s: float = 6.0        # Timeout esperando template "Utilizar"
    confirm_timeout_s: float = 6.0         # Timeout esperando template "OK"
    map_change_timeout_s: float = 15.0     # Timeout esperando cambio de mapa


class TeleportCoordinator:
    """
    Coordinador de teleportación via zaap.
    No hace I/O. No llama pyautogui. Solo retorna list[ActionIntent].
    """

    def __init__(self, config: TeleportConfig | None = None) -> None:
        self._config = config or TeleportConfig()

    def decide(self, state: RuntimeState) -> list[ActionIntent]:
        s = state.bot.state
        dispatch = {
            "teleport_start":       self._decide_start,
            "teleport_click_use":   self._decide_click_use,
            "teleport_select_dest": self._decide_select_dest,
            "teleport_confirm":     self._decide_confirm,
            "teleport_wait_map":    self._decide_wait_map,
        }
        handler = dispatch.get(s)
        if handler is None:
            return []
        return handler(state)

    # ------------------------------------------------------------------
    # Handlers por estado
    # ------------------------------------------------------------------

    def _decide_start(self, state: RuntimeState) -> list[ActionIntent]:
        """
        Inicia el ciclo: guarda estado de retorno y hace click en el zaap.
        El estado de retorno se toma de flags["teleport_return_state"],
        o por defecto "scan".
        """
        zaap_xy = tuple(
            state.flags.get("teleport_zaap_xy", list(self._config.zaap_screen_xy))
        )
        return_state = state.flags.get("teleport_return_state", "scan")

        logger.info("TeleportCoordinator: iniciando teleport desde %s, retorno→%s",
                    state.map.coords, return_state)

        intents: list[ActionIntent] = [
            ActionIntent.emit(
                FlagsUpdateEvent(key="teleport_return_state", value=return_state),
                label="teleport.save_return_state",
            ),
            ActionIntent.emit(
                FlagsUpdateEvent(key="teleport_start_ts", value=time.time()),
                label="teleport.save_start_ts",
            ),
        ]

        if zaap_xy:
            intents.append(ActionIntent.click(zaap_xy, label="teleport.click_zaap"))
        else:
            logger.warning("TeleportCoordinator: zaap_screen_xy no configurado")

        intents.append(ActionIntent.set_state("teleport_click_use", label="teleport.→click_use"))
        return intents

    def _decide_click_use(self, state: RuntimeState) -> list[ActionIntent]:
        """
        Espera template "Utilizar" del VisionAdapter y hace click.
        Timeout: config.utilizar_timeout_s.
        """
        if state.flags.get("ui_Utilizar_found"):
            pos = tuple(state.flags.get("ui_Utilizar_pos", []))
            if pos:
                return [
                    ActionIntent.quick_click(pos, label="teleport.click_utilizar"),
                    ActionIntent.wait(400, label="teleport.wait_panel"),
                    ActionIntent.set_state("teleport_select_dest", label="teleport.→select_dest"),
                ]

        start_ts = state.flags.get("teleport_start_ts", time.time())
        if time.time() - start_ts > self._config.utilizar_timeout_s:
            logger.warning("TeleportCoordinator: timeout esperando 'Utilizar', abortando")
            return self._abort(state)

        return [ActionIntent.wait(200, label="teleport.wait_utilizar")]

    def _decide_select_dest(self, state: RuntimeState) -> list[ActionIntent]:
        """
        Busca el destino pedido en flags["teleport_destination"] y hace click
        en la posición del item dentro del panel zaap.
        """
        dest_name = state.flags.get("teleport_destination", "")
        dest = self._find_destination(dest_name, state)

        if dest is None:
            logger.warning("TeleportCoordinator: destino '%s' no encontrado en config", dest_name)
            return self._abort(state)

        dest_xy = dest.get("list_screen_xy") if isinstance(dest, dict) else dest.list_screen_xy
        dest_xy = tuple(dest_xy) if dest_xy else ()

        if not dest_xy:
            logger.warning("TeleportCoordinator: list_screen_xy no configurado para '%s'", dest_name)
            return self._abort(state)

        target_coords = dest.get("map_coords") if isinstance(dest, dict) else dest.map_coords

        return [
            ActionIntent.click(dest_xy, label=f"teleport.select_dest.{dest_name}"),
            ActionIntent.emit(
                FlagsUpdateEvent(key="teleport_target_coords", value=target_coords),
                label="teleport.save_target_coords",
            ),
            ActionIntent.wait(300, label="teleport.wait_after_select"),
            ActionIntent.set_state("teleport_confirm", label="teleport.→confirm"),
        ]

    def _decide_confirm(self, state: RuntimeState) -> list[ActionIntent]:
        """
        Espera template "OK" (popup de confirmación de zaap) y confirma.
        Timeout: config.confirm_timeout_s.
        """
        if state.flags.get("ui_OK_found"):
            pos = tuple(state.flags.get("ui_OK_pos", []))
            if pos:
                return [
                    ActionIntent.quick_click(pos, label="teleport.click_ok", priority=1),
                    ActionIntent.emit(
                        FlagsUpdateEvent(key="teleport_confirm_ts", value=time.time()),
                        label="teleport.save_confirm_ts",
                    ),
                    ActionIntent.set_state("teleport_wait_map", label="teleport.→wait_map"),
                ]

        start_ts = state.flags.get("teleport_start_ts", time.time())
        if time.time() - start_ts > self._config.utilizar_timeout_s + self._config.confirm_timeout_s:
            logger.warning("TeleportCoordinator: timeout esperando confirmación OK")
            return self._abort(state)

        return [ActionIntent.wait(200, label="teleport.wait_confirm")]

    def _decide_wait_map(self, state: RuntimeState) -> list[ActionIntent]:
        """
        Espera a que el mapa cambie al destino (coords coinciden).
        Timeout: config.map_change_timeout_s desde confirm_ts.
        """
        target_coords = state.flags.get("teleport_target_coords", "")

        if target_coords and state.map.coords == target_coords:
            return_state = state.flags.get("teleport_return_state", "scan")
            logger.info("TeleportCoordinator: llegado a %s, retornando a estado '%s'",
                        target_coords, return_state)
            return [
                ActionIntent.emit(
                    FlagsUpdateEvent(key="teleport_destination", value=""),
                    label="teleport.clear_dest",
                ),
                ActionIntent.set_state(return_state, label="teleport.→return"),
            ]

        confirm_ts = state.flags.get("teleport_confirm_ts", time.time())
        if time.time() - confirm_ts > self._config.map_change_timeout_s:
            logger.warning("TeleportCoordinator: timeout esperando mapa %s (estamos en %s)",
                           target_coords, state.map.coords)
            return_state = state.flags.get("teleport_return_state", "scan")
            return [ActionIntent.set_state(return_state, label="teleport.timeout_return")]

        return [ActionIntent.wait(500, label="teleport.wait_map_change")]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _find_destination(self, name: str, state: RuntimeState) -> ZaapDestination | dict | None:
        """Busca el destino por nombre en config o en flags["teleport_dest_list"]."""
        # Buscar primero en config
        for dest in self._config.destinations:
            dest_name = dest.get("name") if isinstance(dest, dict) else dest.name
            if dest_name == name:
                return dest

        # Fallback: flags["teleport_dest_list"] (inyectado en runtime por ruta)
        dest_list = state.flags.get("teleport_dest_list", [])
        for dest in dest_list:
            if isinstance(dest, dict) and dest.get("name") == name:
                return dest

        return None

    def _abort(self, state: RuntimeState) -> list[ActionIntent]:
        """Cancela el teleport y vuelve al estado de retorno."""
        return_state = state.flags.get("teleport_return_state", "scan")
        return [ActionIntent.set_state(return_state, label="teleport.abort")]

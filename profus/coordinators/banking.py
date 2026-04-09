"""
profus/coordinators/banking.py — BankingCoordinator.

Gestión del ciclo de descarga en banco.
Trigger: pods_pct >= config.pods_threshold (default: 90%).

Estados manejados: unloading_start → ... → unloading_wait_return → scan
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
class BankRoute:
    map_coords: str
    action: str          # "npc_bank" | "walk"
    npc_cell: int = -1
    npc_screen_xy: tuple = ()


@dataclass
class BankingConfig:
    trigger_pods_pct: float = 90.0
    bank_route: list = field(default_factory=list)        # list de BankRoute dicts
    return_to_map: str = ""
    bank_open_timeout_s: float = 10.0
    transfer_types: int = 3                               # cuántos "transfer_N" hacer
    npc_screen_xy: tuple = ()                             # posición del NPC banquero


class BankingCoordinator:
    """
    Coordinador de banco. Maneja todos los estados unloading_*.
    No hace I/O. No llama pyautogui.
    """

    def __init__(self, config: BankingConfig | None = None) -> None:
        self._config = config or BankingConfig()

    def should_trigger(self, state: RuntimeState) -> bool:
        """True si pods >= threshold y no estamos ya en banking/combat."""
        if state.bot.mode.value in ("BANKING", "IN_COMBAT", "TELEPORT"):
            return False
        if state.bot.state.startswith("unloading_"):
            return False
        return state.char.pods_pct >= self._config.trigger_pods_pct

    def decide(self, state: RuntimeState) -> list[ActionIntent]:
        s = state.bot.state
        dispatch = {
            "unloading_start":           self._decide_start,
            "unloading_wait_map":        self._decide_wait_map,
            "unloading_navigate":        self._decide_navigate,
            "unloading_interact_banker": self._decide_interact,
            "unloading_click_hablar":    self._decide_click_hablar,
            "unloading_open_bank":       self._decide_open_bank,
            "unloading_transfer_1":      lambda s: self._decide_transfer(s, 1),
            "unloading_transfer_2":      lambda s: self._decide_transfer(s, 2),
            "unloading_transfer_3":      lambda s: self._decide_transfer(s, 3),
            "unloading_finish":          self._decide_finish,
            "unloading_wait_return":     self._decide_wait_return,
        }
        handler = dispatch.get(s)
        if handler is None:
            return []
        return handler(state)

    def _decide_start(self, state: RuntimeState) -> list[ActionIntent]:
        logger.info("BankingCoordinator: iniciando descarga de banco (pods=%.0f%%)",
                   state.char.pods_pct)
        return [
            ActionIntent.emit(FlagsUpdateEvent(key="banking_origin_map", value=state.map.coords)),
            ActionIntent.emit(FlagsUpdateEvent(key="mob_detection_enabled", value=False)),
            ActionIntent.set_state("unloading_wait_map"),
        ]

    def _decide_wait_map(self, state: RuntimeState) -> list[ActionIntent]:
        # Verificar si llegamos al mapa del banco
        bank_route = self._config.bank_route
        if not bank_route:
            logger.warning("BankingCoordinator: sin ruta de banco configurada")
            return [ActionIntent.set_state("scan")]

        target_map = bank_route[0].get("map_coords", "") if isinstance(bank_route[0], dict) else ""
        if state.map.coords == target_map:
            return [ActionIntent.set_state("unloading_navigate")]
        return [ActionIntent(type="wait", delay_ms=500, label="unloading.wait_bank_map")]  # type: ignore

    def _decide_navigate(self, state: RuntimeState) -> list[ActionIntent]:
        bank_route = self._config.bank_route
        if not bank_route:
            return [ActionIntent.set_state("scan")]

        node = bank_route[0] if isinstance(bank_route[0], dict) else {}
        npc_xy = tuple(node.get("npc_screen_xy", list(self._config.npc_screen_xy)))
        if not npc_xy:
            logger.warning("BankingCoordinator: npc_screen_xy no configurado")
            return [ActionIntent.set_state("scan")]

        return [
            ActionIntent.click(npc_xy, label="unloading.click_npc"),
            ActionIntent.set_state("unloading_interact_banker"),
        ]

    def _decide_interact(self, state: RuntimeState) -> list[ActionIntent]:
        npc_xy = tuple(self._config.npc_screen_xy)
        if not npc_xy:
            return [ActionIntent.set_state("scan")]
        return [
            ActionIntent.click(npc_xy, label="unloading.interact_banker"),
            ActionIntent.wait(800),
            ActionIntent.set_state("unloading_click_hablar"),
        ]

    def _decide_click_hablar(self, state: RuntimeState) -> list[ActionIntent]:
        # Buscar template "Banco" o "Hablar" en flags (puesto por VisionAdapter)
        if state.flags.get("ui_Banco_found"):
            pos = tuple(state.flags.get("ui_Banco_pos", []))
            return [ActionIntent.quick_click(pos, label="unloading.click_banco"),
                    ActionIntent.set_state("unloading_open_bank")]
        if state.flags.get("ui_Hablar_found"):
            pos = tuple(state.flags.get("ui_Hablar_pos", []))
            return [ActionIntent.quick_click(pos, label="unloading.click_hablar"),
                    ActionIntent.set_state("unloading_open_bank")]
        # Timeout check
        start_ts = state.flags.get("unloading_hablar_start_ts", time.time())
        if time.time() - start_ts > 5.0:
            return [ActionIntent.set_state("scan")]
        return [ActionIntent.wait(200, label="unloading.wait_hablar")]

    def _decide_open_bank(self, state: RuntimeState) -> list[ActionIntent]:
        # Esperar señal de que el banco está abierto (template "Depositar" en flags)
        if state.flags.get("bank_panel_open"):
            return [ActionIntent.set_state("unloading_transfer_1")]
        return [ActionIntent.wait(300, label="unloading.wait_bank_open")]

    def _decide_transfer(self, state: RuntimeState, transfer_num: int) -> list[ActionIntent]:
        # Lógica de transferencia por tipo. En v1 era click en botón "Depositar todo"
        # En v2: buscar botón en flags o usar coordenada de config
        transfer_xy = tuple(state.flags.get(f"ui_transfer_{transfer_num}_pos", []))
        if transfer_xy:
            intents = [ActionIntent.click(transfer_xy, label=f"unloading.transfer_{transfer_num}")]
        else:
            intents = [ActionIntent.wait(100)]

        next_state = f"unloading_transfer_{transfer_num + 1}" if transfer_num < self._config.transfer_types else "unloading_finish"
        intents.append(ActionIntent.set_state(next_state))
        return intents

    def _decide_finish(self, state: RuntimeState) -> list[ActionIntent]:
        logger.info("BankingCoordinator: banco completado, cerrando")
        if state.flags.get("ui_Cerrar_found"):
            pos = tuple(state.flags.get("ui_Cerrar_pos", []))
            return [
                ActionIntent.quick_click(pos, label="unloading.close_bank"),
                ActionIntent.emit(FlagsUpdateEvent(key="mob_detection_enabled", value=True)),
                ActionIntent.set_state("unloading_wait_return"),
            ]
        return [ActionIntent.wait(200, label="unloading.wait_cerrar")]

    def _decide_wait_return(self, state: RuntimeState) -> list[ActionIntent]:
        origin_map = state.flags.get("banking_origin_map", "")
        if state.map.coords == origin_map or not origin_map:
            return [ActionIntent.set_state("scan")]
        return [ActionIntent.wait(500, label="unloading.wait_return")]

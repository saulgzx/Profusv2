"""
profus/coordinators/farming.py — FarmingCoordinator.

Gestión de recursos y leveling. 100% sniffer-driven via MapEntityTracker.
Los .png solo se usan para confirmar menús: Segar.png, Atacar.png, Unirse.png.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from profus.domain.events import FlagsUpdateEvent
from profus.domain.state import RuntimeState
from profus.executor.intents import ActionIntent, IntentType

if TYPE_CHECKING:
    from profus.projection.map_entity_tracker import MapEntityTracker

logger = logging.getLogger(__name__)


@dataclass
class FarmingNavConfig:
    enabled: bool = True
    empty_scans_before_move: int = 3


@dataclass
class FarmingConfig:
    mode: str = "resource"                  # "resource" | "leveling"
    nav: FarmingNavConfig = field(default_factory=FarmingNavConfig)
    scan_idle_delay_ms: float = 600.0
    menu_timeout_s: float = 4.0
    done_confirms: int = 4
    mob_filter: dict = field(default_factory=dict)


class FarmingCoordinator:
    """
    Coordinador de farming. Recibe RuntimeState → list[ActionIntent].
    No hace I/O. No llama pyautogui. No usa OpenCV.
    """

    def __init__(
        self,
        config: FarmingConfig,
        tracker: "MapEntityTracker",
    ) -> None:
        self._config = config
        self._tracker = tracker

    def decide(self, state: RuntimeState) -> list[ActionIntent]:
        s = state.bot.state
        dispatch = {
            "scan":                 self._decide_scan,
            "click_resource":       self._decide_click_resource,
            "wait_first_segar":     self._decide_wait_segar,
            "wait_harvest_confirm": self._decide_wait_harvest,
            "harvesting_wait":      self._decide_harvesting,
            "scan_mobs":            self._decide_scan_mobs,
            "click_mob":            self._decide_click_mob,
        }
        handler = dispatch.get(s)
        if handler is None:
            return []
        return handler(state)

    # ── SCAN ─────────────────────────────────────────────────────────

    def _decide_scan(self, state: RuntimeState) -> list[ActionIntent]:
        if state.map.map_id == -1:
            return [ActionIntent.wait(500, label="scan.wait_map")]

        if self._config.mode == "leveling":
            return [ActionIntent.set_state("scan_mobs")]

        nodes = self._tracker.get_available_resources()
        if nodes:
            return [
                ActionIntent.emit(FlagsUpdateEvent(key="pending_resources", value=[
                    {"profession": n.profession, "resource_name": n.resource_name,
                     "screen_xy": list(n.screen_xy), "cell_id": n.cell_id}
                    for n in nodes
                ])),
                ActionIntent.emit(FlagsUpdateEvent(key="empty_scan_count", value=0)),
                ActionIntent.set_state("click_resource"),
            ]

        # Sin nodos: incrementar contador de scans vacíos
        empty = state.flags.get("empty_scan_count", 0) + 1
        intents: list[ActionIntent] = [
            ActionIntent.emit(FlagsUpdateEvent(key="empty_scan_count", value=empty)),
        ]
        nav = self._config.nav
        if nav.enabled and empty >= nav.empty_scans_before_move:
            intents.append(ActionIntent.set_state("change_map"))
        else:
            intents.append(ActionIntent.wait(self._config.scan_idle_delay_ms, label="scan.idle"))
        return intents

    # ── CLICK RESOURCE ───────────────────────────────────────────────

    def _decide_click_resource(self, state: RuntimeState) -> list[ActionIntent]:
        pending = state.flags.get("pending_resources", [])
        if not pending:
            return [ActionIntent.set_state("scan")]

        node = pending[0]
        screen_xy = tuple(node.get("screen_xy", []))
        if not screen_xy:
            return [ActionIntent.set_state("scan")]

        return [
            ActionIntent.click(screen_xy, label=f"resource.{node.get('resource_name')}"),
            ActionIntent.emit(FlagsUpdateEvent(key="current_resource_node", value=node)),
            ActionIntent.emit(FlagsUpdateEvent(key="wait_segar_start_ts", value=time.time())),
            ActionIntent.emit(FlagsUpdateEvent(key="harvest_confirmed", value=False)),
            ActionIntent.set_state("wait_first_segar"),
        ]

    # ── WAIT SEGAR ───────────────────────────────────────────────────

    def _decide_wait_segar(self, state: RuntimeState) -> list[ActionIntent]:
        if state.flags.get("ui_Segar_found"):
            pos = state.flags.get("ui_Segar_pos", [])
            return [
                ActionIntent.quick_click(tuple(pos), label="click_Segar"),
                ActionIntent.emit(FlagsUpdateEvent(key="ui_Segar_found", value=False)),
                ActionIntent.set_state("wait_harvest_confirm"),
            ]

        # Timeout: el recurso ya estaba cosechado
        start = state.flags.get("wait_segar_start_ts", 0.0)
        if isinstance(start, float) and time.time() - start > self._config.menu_timeout_s:
            node = state.flags.get("current_resource_node")
            if node:
                from profus.projection.map_entity_tracker import ResourceNode
                rn = ResourceNode(
                    profession=node.get("profession", ""),
                    resource_name=node.get("resource_name", ""),
                    cell_id=node.get("cell_id"),
                    screen_xy=tuple(node.get("screen_xy", [])),
                )
                self._tracker.mark_harvested(rn, cooldown_s=8.0)
            return [ActionIntent.set_state("scan")]

        return [ActionIntent.wait(100, label="wait_segar")]

    # ── WAIT HARVEST CONFIRM ─────────────────────────────────────────

    def _decide_wait_harvest(self, state: RuntimeState) -> list[ActionIntent]:
        if state.flags.get("harvest_confirmed"):
            return [
                ActionIntent.emit(FlagsUpdateEvent(key="no_segar_count", value=0)),
                ActionIntent.set_state("harvesting_wait"),
            ]
        return [ActionIntent.wait(100, label="wait_harvest_confirm")]

    # ── HARVESTING WAIT ──────────────────────────────────────────────

    def _decide_harvesting(self, state: RuntimeState) -> list[ActionIntent]:
        if not state.flags.get("ui_Segar_found"):
            count = state.flags.get("no_segar_count", 0) + 1
            if count >= self._config.done_confirms:
                node = state.flags.get("current_resource_node")
                if node:
                    from profus.projection.map_entity_tracker import ResourceNode
                    rn = ResourceNode(
                        profession=node.get("profession", ""),
                        resource_name=node.get("resource_name", ""),
                        cell_id=node.get("cell_id"),
                        screen_xy=tuple(node.get("screen_xy", [])),
                    )
                    self._tracker.mark_harvested(rn, cooldown_s=5.0)
                return [ActionIntent.set_state("scan")]
            return [
                ActionIntent.emit(FlagsUpdateEvent(key="no_segar_count", value=count)),
                ActionIntent.wait(300),
            ]
        # Segar aún visible: reset contador
        return [
            ActionIntent.emit(FlagsUpdateEvent(key="no_segar_count", value=0)),
            ActionIntent.wait(300),
        ]

    # ── SCAN MOBS ────────────────────────────────────────────────────

    def _decide_scan_mobs(self, state: RuntimeState) -> list[ActionIntent]:
        targets = self._tracker.get_mob_targets(self._config.mob_filter)
        valid = [t for t in targets if t.screen_xy]

        if valid:
            return [
                ActionIntent.emit(FlagsUpdateEvent(key="mob_targets", value=[
                    {"actor_id": m.actor_id, "screen_xy": list(m.screen_xy),
                     "mob_signature": m.mob_signature, "total_monsters": m.total_monsters}
                    for m in valid
                ])),
                ActionIntent.emit(FlagsUpdateEvent(key="empty_mob_scan_count", value=0)),
                ActionIntent.set_state("click_mob"),
            ]

        if targets and not valid:
            # Mobs detectados pero sin proyección → esperar calibración
            return [ActionIntent.wait(500, label="scan_mobs.no_projection")]

        # Sin mobs
        empty = state.flags.get("empty_mob_scan_count", 0) + 1
        intents: list[ActionIntent] = [
            ActionIntent.emit(FlagsUpdateEvent(key="empty_mob_scan_count", value=empty)),
        ]
        nav = self._config.nav
        if nav.enabled and empty >= nav.empty_scans_before_move:
            intents.append(ActionIntent.set_state("change_map"))
        else:
            intents.append(ActionIntent.wait(500))
        return intents

    # ── CLICK MOB ────────────────────────────────────────────────────

    def _decide_click_mob(self, state: RuntimeState) -> list[ActionIntent]:
        mob_targets = state.flags.get("mob_targets", [])
        if not mob_targets:
            return [ActionIntent.set_state("scan_mobs")]

        mob = mob_targets[0]
        screen_xy = tuple(mob.get("screen_xy", []))
        if not screen_xy:
            return [ActionIntent.set_state("scan_mobs")]

        intents: list[ActionIntent] = [
            ActionIntent.click(screen_xy, label=f"mob.{mob.get('mob_signature')}"),
            ActionIntent.wait(600),
        ]

        if state.flags.get("ui_Atacar_found"):
            pos = tuple(state.flags.get("ui_Atacar_pos", []))
            intents.append(ActionIntent.quick_click(pos, label="Atacar"))
        elif state.flags.get("ui_Unirse_found"):
            pos = tuple(state.flags.get("ui_Unirse_pos", []))
            intents.append(ActionIntent.quick_click(pos, label="Unirse"))

        intents.append(ActionIntent.emit(
            FlagsUpdateEvent(key="combat_origin", value="scan_mobs")
        ))
        return intents

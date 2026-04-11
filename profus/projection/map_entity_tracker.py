"""
profus/projection/map_entity_tracker.py — Estado de entidades del mapa via sniffer.

Fuente de datos: eventos MapActorEvent (GM paquete del sniffer).
Reemplaza TODA detección visual de mobs y recursos. Sin OpenCV. Sin sprites.

Mobs:    Detectados via GM → mob_group con cell_id → proyectar screen_xy
Recursos: Posiciones estáticas de config: resource_nodes_by_map_id[map_id]
          NO hay paquete de sniffer que anuncie recursos en Dofus Retro 1.x.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from profus.domain.events import (
    BotEvent,
    FightMarkerEvent,
    MapActorEvent,
    MapLoadedEvent,
    MobGroupDetectedEvent,
    MobGroupRemovedEvent,
    PodsUpdateEvent,
    ResourceAvailableEvent,
    ResourceHarvestedEvent,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MobGroup:
    actor_id: str
    cell_id: int
    screen_xy: tuple
    template_ids: tuple
    mob_signature: str
    total_monsters: int
    total_level: int
    leader_template_id: int | None = None


@dataclass(frozen=True)
class ResourceNode:
    profession: str
    resource_name: str
    cell_id: int | None
    screen_xy: tuple
    harvested_until: float = 0.0

    @property
    def available(self) -> bool:
        return time.time() >= self.harvested_until


class MapEntityTracker:
    """
    Mantiene estado de entidades del mapa (mobs, recursos) via sniffer.
    No hace I/O de pantalla. No usa OpenCV. No usa sprites.
    """

    def __init__(
        self,
        config: dict,
        emit: Callable[[BotEvent], Awaitable[None]],
        grid_projector=None,   # GridProjector opcional para proyectar screen_xy
    ) -> None:
        self._config = config
        self._emit = emit
        self._grid = grid_projector
        self._mob_groups: dict[str, MobGroup] = {}
        self._resource_nodes: dict[int, list[ResourceNode]] = {}
        self._current_map_id: int = -1
        self._current_node: ResourceNode | None = None
        # Centro del game region para ordenar por distancia
        self._game_center: tuple = (960, 540)  # default 1080p

    # ------------------------------------------------------------------
    # Handlers de eventos
    # ------------------------------------------------------------------

    def on_map_actor(self, event: MapActorEvent) -> None:
        """Procesa un actor del mapa (desde GM paquete)."""
        kind = event.entity_kind

        if kind == "mob_group" and event.cell_id >= 0:
            screen_xy = self._project_cell(event.cell_id)
            mob = MobGroup(
                actor_id=event.actor_id,
                cell_id=event.cell_id,
                screen_xy=screen_xy or (),
                template_ids=tuple(event.template_ids),
                mob_signature=event.mob_signature,
                total_monsters=event.total_monsters,
                total_level=event.total_level,
                leader_template_id=event.leader_template_id,
            )
            self._mob_groups[event.actor_id] = mob
            asyncio.create_task(self._emit(MobGroupDetectedEvent(
                actor_id=mob.actor_id,
                cell_id=mob.cell_id,
                screen_xy=mob.screen_xy,
                mob_signature=mob.mob_signature,
                total_monsters=mob.total_monsters,
                total_level=mob.total_level,
            )))

        elif kind == "removed" or event.operation in {"-", "~"} or event.cell_id < 0:
            if event.actor_id in self._mob_groups:
                del self._mob_groups[event.actor_id]
                asyncio.create_task(self._emit(MobGroupRemovedEvent(
                    actor_id=event.actor_id,
                )))

        elif kind == "fight_marker":
            asyncio.create_task(self._emit(FightMarkerEvent(
                actor_id=event.actor_id,
                cell_id=event.cell_id,
            )))

    def on_map_loaded(self, event: MapLoadedEvent) -> None:
        """Resetea mobs al cambiar de mapa. Carga nodos de recursos del config."""
        self._mob_groups.clear()
        self._current_map_id = event.map_id
        self._current_node = None
        self._load_resource_nodes(event.map_id)

    def on_pods_update(self, event: PodsUpdateEvent) -> None:
        """
        pods_update (Ow) es la confirmación de que se cosechó algo.
        Marca el nodo actual como cosechado.
        """
        if self._current_node:
            self.mark_harvested(self._current_node, cooldown_s=5.0)
            asyncio.create_task(self._emit(ResourceHarvestedEvent(
                profession=self._current_node.profession,
                resource_name=self._current_node.resource_name,
                screen_xy=self._current_node.screen_xy,
            )))
            self._current_node = None

    # ------------------------------------------------------------------
    # Consultas para coordinadores
    # ------------------------------------------------------------------

    def get_mob_targets(self, mob_filter: dict | None = None) -> list[MobGroup]:
        """
        Retorna mob groups que cumplen el filtro.
        Ordenados por distancia al centro del game region.
        Solo incluye grupos con screen_xy proyectado válido.
        """
        filt = mob_filter or {}
        min_monsters = filt.get("min_monsters", filt.get("min", 1))
        max_monsters = filt.get("max_monsters", filt.get("max", 99))
        blacklist: list = filt.get("blacklist_template_ids", filt.get("blacklist", []))
        whitelist: list = filt.get("whitelist_template_ids", filt.get("whitelist", []))
        max_total_level: int = filt.get("max_total_level", 0)

        results = []
        for mob in self._mob_groups.values():
            # Filtro de cantidad
            if mob.total_monsters < min_monsters:
                continue
            if mob.total_monsters > max_monsters:
                continue
            # Filtro de nivel total
            if max_total_level > 0 and mob.total_level > max_total_level:
                continue
            # Blacklist
            if blacklist and any(tid in blacklist for tid in mob.template_ids):
                continue
            # Whitelist
            if whitelist and not any(tid in whitelist for tid in mob.template_ids):
                continue
            results.append(mob)

        # Ordenar por distancia al centro (solo mobs con screen_xy)
        valid = [m for m in results if m.screen_xy]
        invalid = [m for m in results if not m.screen_xy]

        cx, cy = self._game_center
        valid.sort(key=lambda m: abs(m.screen_xy[0] - cx) + abs(m.screen_xy[1] - cy))
        return valid + invalid

    def get_available_resources(self) -> list[ResourceNode]:
        """
        Retorna nodos de recursos del map_id actual que no están en cooldown.
        Ordenados por proximidad al centro.
        """
        nodes = self._resource_nodes.get(self._current_map_id, [])
        available = [n for n in nodes if n.available]
        cx, cy = self._game_center
        available.sort(key=lambda n: abs(n.screen_xy[0] - cx) + abs(n.screen_xy[1] - cy))
        return available

    def mark_harvested(self, node: ResourceNode, cooldown_s: float = 5.0) -> None:
        """Marca un nodo como cosechado durante cooldown_s segundos."""
        nodes = self._resource_nodes.get(self._current_map_id, [])
        updated = []
        for n in nodes:
            if n.screen_xy == node.screen_xy and n.resource_name == node.resource_name:
                updated.append(ResourceNode(
                    profession=n.profession,
                    resource_name=n.resource_name,
                    cell_id=n.cell_id,
                    screen_xy=n.screen_xy,
                    harvested_until=time.time() + cooldown_s,
                ))
            else:
                updated.append(n)
        self._resource_nodes[self._current_map_id] = updated

    def set_current_node(self, node: ResourceNode | None) -> None:
        """Registra el nodo que se está cosechando actualmente."""
        self._current_node = node

    def set_game_center(self, cx: int, cy: int) -> None:
        """Actualiza el centro del game region (para ordenar por distancia)."""
        self._game_center = (cx, cy)

    # ------------------------------------------------------------------
    # Internos
    # ------------------------------------------------------------------

    def _load_resource_nodes(self, map_id: int) -> None:
        """Carga nodos de recursos desde config para un map_id."""
        raw = self._config.get("resource_nodes_by_map_id", {})
        map_nodes = raw.get(str(map_id), raw.get(map_id, []))
        nodes = []
        for n in map_nodes:
            # screen_xy puede venir como [x, y] o necesita proyección desde cell_id
            screen_xy = tuple(n.get("screen_xy", []))
            cell_id = n.get("cell_id")
            if not screen_xy and cell_id is not None:
                projected = self._project_cell(cell_id)
                screen_xy = projected or ()
            nodes.append(ResourceNode(
                profession=n.get("profession", ""),
                resource_name=n.get("resource_name", ""),
                cell_id=cell_id,
                screen_xy=screen_xy,
                harvested_until=0.0,
            ))
        self._resource_nodes[map_id] = nodes
        if nodes:
            logger.debug("MapEntityTracker: %d nodos de recursos cargados para mapa %d", len(nodes), map_id)

    def _project_cell(self, cell_id: int) -> tuple | None:
        """Proyecta cell_id a screen_xy usando GridProjector si está disponible."""
        if self._grid is not None:
            return self._grid.cell_to_screen(cell_id)
        return None

    @property
    def mob_count(self) -> int:
        return len(self._mob_groups)

    @property
    def current_map_id(self) -> int:
        return self._current_map_id

"""
profus/domain/events.py — Todos los eventos tipados del sistema.

Protocolo base: Dofus Retro 1.x, TCP puerto 443, sin TLS.
Todos los eventos son frozen dataclasses (inmutables, hashables).
Todos heredan de BotEvent con: type, timestamp, schema_version.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BotEvent:
    type: str = ""
    timestamp: float = field(default_factory=time.time)
    schema_version: int = 1

    def to_dict(self) -> dict:
        d = {}
        for f in self.__dataclass_fields__:
            v = getattr(self, f)
            if isinstance(v, tuple):
                v = list(v)
            d[f] = v
        return d


# ---------------------------------------------------------------------------
# Eventos de turno — GTS / GTF
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TurnStartEvent(BotEvent):
    type: str = "combat.turn_start"
    actor_id: str = ""


@dataclass(frozen=True)
class TurnEndEvent(BotEvent):
    type: str = "combat.turn_end"
    actor_id: str = ""


# ---------------------------------------------------------------------------
# Eventos de combate
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FightEndEvent(BotEvent):
    type: str = "combat.fight_end"
    raw: str = ""


@dataclass(frozen=True)
class PlacementEvent(BotEvent):
    type: str = "combat.placement"
    raw: str = ""


@dataclass(frozen=True)
class JoinFighterEvent(BotEvent):
    """Desde GJK — IMPORTANTE: split por '|', NO por ';'."""
    type: str = "combat.join_fighter"
    fighter_id: str = ""
    team_id: str = ""   # "0" = aliados, "1" = enemigos
    cell_id: int = -1


@dataclass(frozen=True)
class FighterMovedEvent(BotEvent):
    """Desde GM — actor que se movió."""
    type: str = "combat.fighter_moved"
    actor_id: str = ""
    cell_id: int = -1


@dataclass(frozen=True)
class ActorStatsEvent(BotEvent):
    """
    Desde GTM.
    hp = parts[7] si existe, sino parts[2].
    pa = parts[3], pm = parts[4], cell_id = parts[5].
    Muerte en Dofus: hp < 0 (no hp <= 0).
    """
    type: str = "combat.actor_stats"
    actor_id: str = ""
    hp: int = 0
    pa: int = 0
    pm: int = 0
    cell_id: int = -1


@dataclass(frozen=True)
class PaUpdateEvent(BotEvent):
    """Desde GA action 129."""
    type: str = "combat.pa_update"
    actor_id: str = ""
    pa: int = 0
    pm: int = 0


@dataclass(frozen=True)
class GameActionEvent(BotEvent):
    """Desde GA — acción genérica."""
    type: str = "combat.game_action"
    actor_id: str = ""
    action_id: str = ""
    params: tuple = ()


@dataclass(frozen=True)
class SpellCastEvent(BotEvent):
    """Confirmación de hechizo lanzado (derivado de GA con spell_id)."""
    type: str = "combat.spell_cast"
    actor_id: str = ""
    spell_id: int = 0
    target_cell: int = -1


@dataclass(frozen=True)
class SpellCooldownEvent(BotEvent):
    """Desde SC — cooldown de hechizo actualizado."""
    type: str = "combat.spell_cooldown"
    actor_id: str = ""
    spell_id: int = 0
    turns_remaining: int = 0


# ---------------------------------------------------------------------------
# Eventos de arena / mapa
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ArenaStateEvent(BotEvent):
    """Desde GIC — posiciones de aros de combate."""
    type: str = "arena.state"
    fighters: tuple = ()          # tuple de dicts {id, cell_id}
    fingerprint: str = ""         # sorted cell_ids joined: "185,301,302"


@dataclass(frozen=True)
class MapLoadedEvent(BotEvent):
    """Desde GDM — mapa cargado."""
    type: str = "map.loaded"
    map_id: int = -1
    coords: str = ""              # "x,y" si disponible


@dataclass(frozen=True)
class MapReadyEvent(BotEvent):
    """Desde GDK — confirmación de carga de mapa."""
    type: str = "map.ready"


@dataclass(frozen=True)
class MapActorEvent(BotEvent):
    """Desde GM paquete — actor del mapa (mob, jugador, NPC, etc.)."""
    type: str = "map.actor"
    actor_id: str = ""
    entity_kind: str = ""         # "mob_group" | "fight_marker" | "player" | "npc" | "removed" | "other"
    cell_id: int = -1
    direction: int = 0
    template_ids: tuple = ()
    mob_signature: str = ""       # template_ids joined por ","
    total_monsters: int = 0
    total_level: int = 0
    levels: tuple = ()            # niveles individuales por monstruo
    leader_template_id: int | None = None
    sprite_type: str = ""
    extras: str = ""              # todo lo que viene después de parts[4]
    operation: str = ""           # "+" | "-" | "~"
    raw: str = ""                 # datos crudos para debug


# ---------------------------------------------------------------------------
# Eventos de personaje
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PodsUpdateEvent(BotEvent):
    """Desde Ow — actualización de peso/pods."""
    type: str = "char.pods_update"
    current: int = 0
    max: int = 0


@dataclass(frozen=True)
class PlayerProfileEvent(BotEvent):
    """Desde PM~ — hint fuerte del actor propio."""
    type: str = "char.player_profile"
    actor_id: str = ""
    name: str = ""


@dataclass(frozen=True)
class InfoMsgEvent(BotEvent):
    """Desde Im — mensaje del sistema."""
    type: str = "system.info_msg"
    msg_id: str = ""
    args: str = ""


# ---------------------------------------------------------------------------
# Eventos de visión — VisionAdapter
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ResourceDetectedEvent(BotEvent):
    type: str = "vision.resource_detected"
    profession: str = ""
    resource_name: str = ""
    screen_xy: tuple = ()
    confidence: float = 0.0


@dataclass(frozen=True)
class MobDetectedEvent(BotEvent):
    type: str = "vision.mob_detected"
    mob_name: str = ""
    screen_xy: tuple = ()
    distance_to_center: float = 0.0


@dataclass(frozen=True)
class UIElementEvent(BotEvent):
    """Detección de elemento de UI (Segar, Atacar, OK, Cerrar, Listo, etc.)."""
    type: str = "vision.ui_element"
    element: str = ""
    screen_xy: tuple = ()
    found: bool = False


@dataclass(frozen=True)
class SelfPositionEvent(BotEvent):
    type: str = "vision.self_position"
    screen_xy: tuple = ()
    confidence: float = 0.0
    certain: bool = True


@dataclass(frozen=True)
class SpellFailedEvent(BotEvent):
    type: str = "vision.spell_failed"
    reason: str = ""              # "out_of_range" | "cooldown_active" | "obstructed"


# ---------------------------------------------------------------------------
# Eventos de grid — GridProjector
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GridCalibratedEvent(BotEvent):
    type: str = "grid.calibrated"
    origin: tuple = ()
    score: int = 0
    spread: float = 0.0
    fingerprint: str = ""
    map_id: int = -1


@dataclass(frozen=True)
class GridCalibrationFailedEvent(BotEvent):
    type: str = "grid.calibration_failed"
    reason: str = ""              # "insufficient_rings" | "ransac_failed"
    rings_detected: int = 0
    map_id: int = -1
    fingerprint: str = ""


@dataclass(frozen=True)
class LiveMapSnapshotEvent(BotEvent):
    type: str = "grid.livemap_snapshot"
    map_id: int = -1
    origin: tuple = ()
    slopes: dict | None = None
    fighters: tuple = ()
    resources: tuple = ()
    grid_score: int = 0
    cell_count: int = 560
    map_actors: tuple = ()     # datos completos de todos los actores GM (para panel de entidades)
    calibration_method: str = ""
    calibration_sample_count: int = 0
    calibration_rms_error: float = 0.0
    calibration_max_error: float = 0.0
    calibration_sample_cells: tuple = ()


# ---------------------------------------------------------------------------
# Eventos de entidades del mapa — MapEntityTracker
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MobGroupDetectedEvent(BotEvent):
    type: str = "map.mob_group_detected"
    actor_id: str = ""
    cell_id: int = -1
    screen_xy: tuple = ()
    mob_signature: str = ""
    total_monsters: int = 0
    total_level: int = 0


@dataclass(frozen=True)
class MobGroupRemovedEvent(BotEvent):
    type: str = "map.mob_group_removed"
    actor_id: str = ""


@dataclass(frozen=True)
class FightMarkerEvent(BotEvent):
    type: str = "map.fight_marker"
    actor_id: str = ""
    cell_id: int = -1


@dataclass(frozen=True)
class ResourceAvailableEvent(BotEvent):
    type: str = "map.resource_available"
    profession: str = ""
    resource_name: str = ""
    screen_xy: tuple = ()
    cell_id: int | None = None


@dataclass(frozen=True)
class ResourceHarvestedEvent(BotEvent):
    type: str = "map.resource_harvested"
    profession: str = ""
    resource_name: str = ""
    screen_xy: tuple = ()


# ---------------------------------------------------------------------------
# Eventos de sistema / bot
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BotStateChangedEvent(BotEvent):
    type: str = "bot.state_changed"
    new_state: str = ""
    previous_state: str = ""


@dataclass(frozen=True)
class BotModeChangedEvent(BotEvent):
    type: str = "bot.mode_changed"
    new_mode: str = ""
    previous_mode: str = ""


@dataclass(frozen=True)
class ConfigReloadedEvent(BotEvent):
    type: str = "config.reloaded"
    changed_files: tuple = ()


@dataclass(frozen=True)
class FlagsUpdateEvent(BotEvent):
    """Evento interno para actualizar flags del RuntimeState."""
    type: str = "bot.flags_update"
    key: str = ""
    value: Any = None


@dataclass(frozen=True)
class StatsUpdateEvent(BotEvent):
    """Emitido por StatsTracker para actualizar SessionStats en el state."""
    type: str = "stats.update"
    stats_dict: dict | None = None


@dataclass(frozen=True)
class RawPacketEvent(BotEvent):
    """Solo en debug_mode — payload crudo del sniffer."""
    type: str = "sniffer.raw_packet"
    direction: str = ""           # "client" | "server"
    payload: str = ""


# ---------------------------------------------------------------------------
# Registry de todos los tipos conocidos (para validación)
# ---------------------------------------------------------------------------

ALL_EVENT_TYPES: frozenset[str] = frozenset({
    "combat.turn_start",
    "combat.turn_end",
    "combat.fight_end",
    "combat.placement",
    "combat.join_fighter",
    "combat.fighter_moved",
    "combat.actor_stats",
    "combat.pa_update",
    "combat.game_action",
    "combat.spell_cast",
    "combat.spell_cooldown",
    "arena.state",
    "map.loaded",
    "map.ready",
    "map.actor",
    "char.pods_update",
    "char.player_profile",
    "system.info_msg",
    "vision.resource_detected",
    "vision.mob_detected",
    "vision.ui_element",
    "vision.self_position",
    "vision.spell_failed",
    "grid.calibrated",
    "grid.calibration_failed",
    "grid.livemap_snapshot",
    "map.mob_group_detected",
    "map.mob_group_removed",
    "map.fight_marker",
    "map.resource_available",
    "map.resource_harvested",
    "bot.state_changed",
    "bot.mode_changed",
    "bot.flags_update",
    "config.reloaded",
    "stats.update",
    "sniffer.raw_packet",
})

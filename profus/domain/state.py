"""
profus/domain/state.py — RuntimeState: única fuente de verdad del sistema.

Frozen dataclasses: inmutables, hashables, serializables a dict/JSON.
NUNCA mutar directamente. Solo via EventProjector.apply(state, event) → new_state.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace, asdict
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# BotMode
# ---------------------------------------------------------------------------

class BotMode(str, Enum):
    IDLE       = "IDLE"
    FARMING    = "FARMING"
    LEVELING   = "LEVELING"
    IN_COMBAT  = "IN_COMBAT"
    BANKING    = "BANKING"
    TELEPORT   = "TELEPORT"
    NAVIGATING = "NAVIGATING"
    PAUSED     = "PAUSED"
    ERROR      = "ERROR"
    RECOVERY   = "RECOVERY"


# ---------------------------------------------------------------------------
# Sub-states
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class BotState:
    mode: BotMode = BotMode.IDLE
    state: str = "scan"
    actor_id: str = ""
    paused: bool = False
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "mode": self.mode.value,
            "state": self.state,
            "actor_id": self.actor_id,
            "paused": self.paused,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class CharState:
    hp: int = 0
    hp_max: int = 0
    pa: int = 0
    pm: int = 0
    pods_current: int = 0
    pods_max: int = 0
    pods_pct: float = 0.0
    my_cell: int | None = None

    def to_dict(self) -> dict:
        return {
            "hp": self.hp,
            "hp_max": self.hp_max,
            "pa": self.pa,
            "pm": self.pm,
            "pods_current": self.pods_current,
            "pods_max": self.pods_max,
            "pods_pct": self.pods_pct,
            "my_cell": self.my_cell,
        }


@dataclass(frozen=True, slots=True)
class MapState:
    map_id: int = -1
    coords: str = ""
    area: str = ""
    sub_area: str = ""
    fingerprint: str = ""
    origin: tuple = ()
    slopes: dict | None = None

    def to_dict(self) -> dict:
        return {
            "map_id": self.map_id,
            "coords": self.coords,
            "area": self.area,
            "sub_area": self.sub_area,
            "fingerprint": self.fingerprint,
            "origin": list(self.origin),
            "slopes": self.slopes,
        }


@dataclass(frozen=True, slots=True)
class FighterState:
    id: str = ""
    team: int = 0
    cell_id: int = -1
    screen_xy: tuple = ()
    hp: int = 0
    alive: bool = True

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "team": self.team,
            "cell_id": self.cell_id,
            "screen_xy": list(self.screen_xy),
            "hp": self.hp,
            "alive": self.alive,
        }


@dataclass(frozen=True, slots=True)
class CombatState:
    in_combat: bool = False
    is_my_turn: bool = False
    my_cell: int | None = None
    fighters: dict | None = None          # dict[str, FighterState]
    turn_number: int = 0
    spell_cooldowns: dict | None = None   # dict[str, int] → turns remaining
    buff_flags: dict | None = None        # dict[str, bool]
    placement_phase: bool = False

    def to_dict(self) -> dict:
        fighters_dict = {}
        if self.fighters:
            for fid, fs in self.fighters.items():
                fighters_dict[fid] = fs.to_dict() if isinstance(fs, FighterState) else fs
        return {
            "in_combat": self.in_combat,
            "is_my_turn": self.is_my_turn,
            "my_cell": self.my_cell,
            "fighters": fighters_dict,
            "turn_number": self.turn_number,
            "spell_cooldowns": dict(self.spell_cooldowns or {}),
            "buff_flags": dict(self.buff_flags or {}),
            "placement_phase": self.placement_phase,
        }


@dataclass(frozen=True, slots=True)
class SessionStats:
    fights_total: int = 0
    fights_per_hour: float = 0.0
    gather_total: int = 0
    gather_per_hour: float = 0.0
    kamas_start: int = 0
    kamas_delta: int = 0
    xp_delta: int = 0
    session_start: float = 0.0
    uptime_seconds: float = 0.0

    def to_dict(self) -> dict:
        return {
            "fights_total": self.fights_total,
            "fights_per_hour": self.fights_per_hour,
            "gather_total": self.gather_total,
            "gather_per_hour": self.gather_per_hour,
            "kamas_start": self.kamas_start,
            "kamas_delta": self.kamas_delta,
            "xp_delta": self.xp_delta,
            "session_start": self.session_start,
            "uptime_seconds": self.uptime_seconds,
        }


# ---------------------------------------------------------------------------
# RuntimeState — única fuente de verdad
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class RuntimeState:
    bot: BotState = field(default_factory=BotState)
    char: CharState = field(default_factory=CharState)
    map: MapState = field(default_factory=MapState)
    combat: CombatState = field(default_factory=CombatState)
    session: SessionStats = field(default_factory=SessionStats)
    flags: dict = field(default_factory=dict)
    schema_version: int = 1

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "bot": self.bot.to_dict(),
            "char": self.char.to_dict(),
            "map": self.map.to_dict(),
            "combat": self.combat.to_dict(),
            "session": self.session.to_dict(),
            "flags": _serialize_flags(self.flags),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def initial(cls) -> "RuntimeState":
        return cls()

    # Helpers de lectura rápida

    @property
    def in_combat(self) -> bool:
        return self.combat.in_combat

    @property
    def is_my_turn(self) -> bool:
        return self.combat.is_my_turn

    @property
    def paused(self) -> bool:
        return self.bot.paused


# ---------------------------------------------------------------------------
# RuntimeSnapshot — para IPC / WebSocket
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    schema_version: int
    timestamp: float
    bot: dict
    char: dict
    map: dict
    combat: dict
    session: dict
    flags: dict

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "timestamp": self.timestamp,
            "bot": self.bot,
            "char": self.char,
            "map": self.map,
            "combat": self.combat,
            "session": self.session,
            "flags": self.flags,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


def make_snapshot(state: RuntimeState, timestamp: float) -> RuntimeSnapshot:
    return RuntimeSnapshot(
        schema_version=state.schema_version,
        timestamp=timestamp,
        bot=state.bot.to_dict(),
        char=state.char.to_dict(),
        map=state.map.to_dict(),
        combat=state.combat.to_dict(),
        session=state.session.to_dict(),
        flags=_serialize_flags(state.flags),
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _serialize_flags(flags: dict) -> dict:
    """Serializa flags a tipos JSON-safe (elimina objetos no serializables)."""
    result = {}
    for k, v in flags.items():
        try:
            json.dumps(v)
            result[k] = v
        except (TypeError, ValueError):
            result[k] = repr(v)
    return result

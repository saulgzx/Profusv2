"""
profus/compat/legacy_bridge.py — LegacyBridge.

Puente de compatibilidad entre el sniffer/estado de v1 y el sistema de eventos de v2.

Propósito:
- Permite correr el bot v2 usando el sniffer de v1 sin modificarlo.
- Traduce los dicts raw de v1 a BotEvents tipados de v2.
- Modo de uso: instanciar LegacyBridge, pasarle el objeto sniffer de v1,
  y suscribirse a sus eventos via on_raw_packet().

v1 emite dicts con clave "type" (str) y payload flat.
v2 espera dataclasses tipados de profus.domain.events.

NOTA: Solo se traduce el subconjunto de paquetes de v1 que v2 consume.
Paquetes no reconocidos se ignoran silenciosamente.
"""

from __future__ import annotations

import logging
from typing import Awaitable, Callable

from profus.domain.events import (
    ActorStatsEvent,
    ArenaStateEvent,
    BotEvent,
    FightEndEvent,
    FighterMovedEvent,
    GameActionEvent,
    JoinFighterEvent,
    MapLoadedEvent,
    MapReadyEvent,
    PaUpdateEvent,
    PlacementEvent,
    PlayerProfileEvent,
    PodsUpdateEvent,
    SpellCooldownEvent,
    TurnEndEvent,
    TurnStartEvent,
    UIElementEvent,
)

logger = logging.getLogger(__name__)

# Tipo del callback que LegacyBridge usa para emitir eventos al bus v2
EmitFn = Callable[[BotEvent], Awaitable[None]]


class LegacyBridge:
    """
    Traduce paquetes raw de v1 a BotEvents tipados de v2.

    Uso:
        bridge = LegacyBridge(emit=bus.publish)
        # Conectar al sniffer de v1:
        legacy_sniffer.on_packet = bridge.on_raw_packet
    """

    def __init__(self, emit: EmitFn) -> None:
        self._emit = emit
        self._unknown_types: set[str] = set()

    async def on_raw_packet(self, packet: dict) -> None:
        """
        Punto de entrada principal.
        Recibe un dict de v1 y lo traduce a un BotEvent de v2.

        packet esperado: {"type": "GTS", "actor_id": "12345", ...}
        """
        pkt_type = packet.get("type", "")
        event = self._translate(pkt_type, packet)
        if event is not None:
            await self._emit(event)
        else:
            if pkt_type not in self._unknown_types:
                self._unknown_types.add(pkt_type)
                logger.debug("LegacyBridge: tipo desconocido '%s' (no se repetirá)", pkt_type)

    def on_raw_packet_sync(self, packet: dict) -> BotEvent | None:
        """
        Versión síncrona: solo traduce, no emite.
        Útil para tests o para llamar desde código no-async de v1.
        """
        return self._translate(packet.get("type", ""), packet)

    # ------------------------------------------------------------------
    # Traductor principal
    # ------------------------------------------------------------------

    def _translate(self, pkt_type: str, p: dict) -> BotEvent | None:
        match pkt_type:
            case "GTS":
                return TurnStartEvent(actor_id=str(p.get("actor_id", "")))

            case "GTF":
                return TurnEndEvent(actor_id=str(p.get("actor_id", "")))

            case "GE":
                return FightEndEvent(raw=str(p.get("raw", "")))

            case "Gp":
                return PlacementEvent(raw=str(p.get("raw", "")))

            case "GJK":
                # v1 splitteaba por ';' en algunos parsers — ya corregido en v2
                return JoinFighterEvent(
                    fighter_id=str(p.get("fighter_id", "")),
                    team_id=int(p.get("team_id", 0)),
                    cell_id=int(p.get("cell_id", -1)),
                )

            case "GM":
                op = str(p.get("operation", "+"))
                if op == "-":
                    return FighterMovedEvent(
                        actor_id=str(p.get("actor_id", "")),
                        cell_id=int(p.get("cell_id", -1)),
                    )
                # mob_group / fight_marker se delegan al MapEntityTracker
                # en v2 via MapActorEvent — no existe como BotEvent directo
                return None

            case "GTM":
                return ActorStatsEvent(
                    actor_id=str(p.get("actor_id", "")),
                    hp=int(p.get("hp", 0)),
                    pa=int(p.get("pa", 0)),
                    pm=int(p.get("pm", 0)),
                    cell_id=int(p.get("cell_id", -1)),
                )

            case "GA":
                action_id = int(p.get("action_id", 0))
                actor_id = str(p.get("actor_id", ""))
                params = p.get("params", "")
                if action_id == 129:
                    # PA/PM update
                    parts = str(params).split(";") if params else []
                    pa = int(parts[0]) if len(parts) > 0 and parts[0].lstrip("-").isdigit() else 0
                    pm = int(parts[1]) if len(parts) > 1 and parts[1].lstrip("-").isdigit() else 0
                    return PaUpdateEvent(actor_id=actor_id, pa=pa, pm=pm)
                return GameActionEvent(actor_id=actor_id, action_id=action_id, params=str(params))

            case "SC":
                return SpellCooldownEvent(
                    spell_id=int(p.get("spell_id", 0)),
                    turns_remaining=int(p.get("turns_remaining", 0)),
                )

            case "GIC":
                fighters_raw = p.get("fighters", ())
                fighters = tuple(fighters_raw) if fighters_raw else ()
                cells = sorted(int(c) for c in p.get("cells", []) if str(c).isdigit())
                fingerprint = ",".join(str(c) for c in cells)
                return ArenaStateEvent(fighters=fighters, fingerprint=fingerprint)

            case "GDM":
                return MapLoadedEvent(
                    map_id=int(p.get("map_id", -1)),
                    coords=str(p.get("coords", "")),
                )

            case "GDK":
                return MapReadyEvent()

            case "Ow":
                return PodsUpdateEvent(
                    current=int(p.get("current", 0)),
                    max=int(p.get("max", 0)),
                )

            case "PM~":
                return PlayerProfileEvent(
                    actor_id=str(p.get("actor_id", "")),
                    name=str(p.get("name", "")),
                )

            case "UI":
                # Template UI detectado por VisionAdapter de v1
                return UIElementEvent(
                    element=str(p.get("element", "")),
                    found=bool(p.get("found", False)),
                    screen_xy=tuple(p.get("pos", ())),
                )

            case _:
                return None

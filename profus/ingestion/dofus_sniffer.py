"""
profus/ingestion/dofus_sniffer.py — Sniffer TCP nativo para Dofus Retro 1.29.

Usa Scapy para capturar paquetes server→client en puerto 443 y parsear el
protocolo de texto de Dofus Retro.

Requiere: Npcap instalado + privilegios de administrador en Windows.

Protocolo:
- TCP puerto 443, sin TLS
- Mensajes delimitados por \\x00
- Dirección server→client: src_port == 443
- GJK split por | (no ;) — bug conocido de parsers viejos
- GTM: hp = parts[7] si existe, sino parts[2]
- Muerte: hp < 0
- GA 129: pa_update con PA y PM
- PM~: hint del actor propio
"""

from __future__ import annotations

import logging
import re
from typing import Callable

logger = logging.getLogger(__name__)

OnEventFn = Callable[[str, dict], None]  # callback(event_type, data_dict)


def _parse_sprite_type(raw: str) -> tuple[int | None, str]:
    token = str(raw or "").strip()
    if not token:
        return None, ""
    try:
        return int(token), token
    except ValueError:
        pass
    head = token.split(",", 1)[0].strip()
    try:
        return int(head), token
    except ValueError:
        return None, token


def _looks_like_numeric_list(raw: str) -> bool:
    token = str(raw or "").strip()
    if not token:
        return False
    parts = [p.strip() for p in token.split(",") if p.strip()]
    return bool(parts) and all(part.lstrip("-").isdigit() for part in parts)


def _looks_like_player_name(raw: str) -> bool:
    token = str(raw or "").strip()
    if not token:
        return False
    if token.lstrip("-").isdigit():
        return False
    if _looks_like_numeric_list(token):
        return False
    return any(ch.isalpha() for ch in token)


def _classify_map_actor(actor_id: str, sprite_type: int | None, primary_field: str) -> str:
    actor = str(actor_id or "").strip()
    if sprite_type == -3:
        return "mob_group"
    if sprite_type in {-1, -2}:
        return "fight_marker"
    if actor.lstrip("+-").isdigit():
        try:
            parsed = int(actor)
            if parsed < 0:
                return "mob_group"
            if 0 < parsed < 10000:
                return "npc"
        except ValueError:
            pass
    if _looks_like_player_name(primary_field):
        return "player"
    if primary_field and not _looks_like_player_name(primary_field):
        return "npc"
    return "other"


class DofusSniffer:
    """
    Sniffer nativo para Dofus Retro 1.29.

    Uso:
        sniffer = DofusSniffer(port=443, on_event=callback)
        # En hilo separado:
        sniffer.start()   # bloquea hasta stop()
        # Para parar:
        sniffer.stop()
    """

    def __init__(
        self,
        port: int = 443,
        interface: str | None = None,
        on_event: OnEventFn | None = None,
        debug_mode: bool = False,
    ) -> None:
        self._port = port
        self._interface = interface
        self._on_event = on_event
        self._debug = debug_mode
        self._running = False
        self._streams: dict[tuple, bytes] = {}   # (src_ip, src_port, dst_ip, dst_port) → buffer
        self._my_actor_id: str | None = None
        self._unknown_types: set[str] = set()
        self._packets_captured = 0
        self._messages_parsed = 0
        self._last_packet_type = ""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Inicia el sniffing. Bloquea hasta stop(). Llamar en hilo separado."""
        from scapy.all import sniff  # type: ignore
        self._running = True
        logger.info("DofusSniffer: escuchando en puerto %d (iface=%s)", self._port, self._interface or "auto")
        try:
            sniff(
                filter=f"tcp port {self._port}",
                prn=self._handle_packet,
                store=False,
                iface=self._interface or None,
                stop_filter=lambda _: not self._running,
            )
        except Exception as exc:
            logger.error("DofusSniffer: error en sniff(): %s", exc)
        finally:
            self._running = False
            logger.info("DofusSniffer: detenido")

    def stop(self) -> None:
        self._running = False

    def set_my_actor_id(self, actor_id: str) -> None:
        actor = str(actor_id or "").strip()
        if actor:
            self._my_actor_id = actor

    @property
    def active(self) -> bool:
        return self._running

    @property
    def packets_captured(self) -> int:
        return self._packets_captured

    @property
    def messages_parsed(self) -> int:
        return self._messages_parsed

    @property
    def last_packet_type(self) -> str:
        return self._last_packet_type

    @property
    def my_actor_id(self) -> str:
        return self._my_actor_id or ""

    # ------------------------------------------------------------------
    # Captura de paquetes
    # ------------------------------------------------------------------

    def _handle_packet(self, pkt) -> None:
        try:
            from scapy.layers.inet import TCP, IP  # type: ignore
            if not pkt.haslayer(TCP) or not pkt.haslayer(IP):
                return
            tcp = pkt[TCP]
            # Solo dirección server→client: source port = 443
            if tcp.sport != self._port:
                return
            payload = bytes(tcp.payload)
            if not payload:
                return
            self._packets_captured += 1

            key = (pkt[IP].src, tcp.sport, pkt[IP].dst, tcp.dport)
            buf = self._streams.get(key, b"") + payload

            # Separar mensajes completos (delimitados por \x00 o \n)
            while True:
                split = self._split_next_message(buf)
                if split is None:
                    break
                msg_bytes, buf = split
                try:
                    msg = msg_bytes.decode("utf-8", errors="replace").strip()
                    if msg:
                        if self._debug:
                            self._emit("raw_packet", {"direction": "server", "data": msg[:420]})
                        self._parse_message(msg)
                except Exception as exc:
                    if self._debug:
                        logger.debug("DofusSniffer: error decodificando mensaje: %s", exc)

            self._streams[key] = buf

        except Exception as exc:
            if self._debug:
                logger.debug("DofusSniffer: error procesando paquete: %s", exc)

    # ------------------------------------------------------------------
    # Parser principal
    # ------------------------------------------------------------------

    def _emit(self, event_type: str, data: dict) -> None:
        self._last_packet_type = event_type
        if self._on_event:
            try:
                self._on_event(event_type, data)
            except Exception as exc:
                logger.error("DofusSniffer: error en callback on_event: %s", exc)

    def _parse_message(self, msg: str) -> None:
        self._messages_parsed += 1
        if self._debug:
            logger.debug("DofusSniffer RAW ← %r", msg[:150])

        if len(msg) < 2:
            return

        if msg.startswith("GTS"):
            self._parse_GTS(msg)
        elif msg.startswith("GTF"):
            self._parse_GTF(msg)
        elif msg.startswith("GTM"):
            self._parse_GTM(msg)
        elif msg.startswith("GDM"):
            self._parse_GDM(msg)
        elif msg.startswith("GDK"):
            self._emit("map_ready", {})
        elif msg.startswith("GM"):
            self._parse_GM_packet(msg[2:])
        elif msg.startswith("GA"):
            self._parse_GA(msg)
        elif msg.startswith("GJK"):
            self._parse_GJK(msg)
        elif msg.startswith("GE"):
            self._emit("fight_end", {"raw": msg})
        elif msg.startswith("Gp"):
            self._emit("placement", {"raw": msg[2:]})
        elif msg.startswith("GIC"):
            self._parse_GIC(msg)
        elif msg.startswith("Ow"):
            self._parse_Ow(msg)
        elif msg.startswith("SC"):
            self._parse_SC(msg)
        elif msg.startswith("PM~"):
            self._parse_PM_own(msg)
        elif msg.startswith("Im"):
            self._parse_Im(msg)
        else:
            ptype = msg[:4]
            if ptype not in self._unknown_types:
                self._unknown_types.add(ptype)
                logger.debug("DofusSniffer: tipo no reconocido '%s' (no se repetirá)", ptype)

    # ------------------------------------------------------------------
    # Parsers individuales
    # ------------------------------------------------------------------

    def _parse_GTS(self, msg: str) -> None:
        """GTS|<actor_id> — Inicio de turno."""
        actor_id = msg[3:].lstrip("|").strip()
        if actor_id:
            self._emit("turn_start", {"actor_id": actor_id})

    def _parse_GTF(self, msg: str) -> None:
        """GTF o GTF|<actor_id> — Fin de turno."""
        actor_id = msg[3:].lstrip("|").strip()
        self._emit("turn_end", {"actor_id": actor_id or ""})

    def _parse_GTM(self, msg: str) -> None:
        """
        GTM|<actor_id>;<?>;<hp_fallback>;<PA>;<PM>;<cell_id>;<?>;<hp_main>;...
        Según CONTRACTS.md: hp = parts[7] si existe, sino parts[2]
        PA = parts[3], PM = parts[4], cell_id = parts[5]
        """
        raw = msg[3:].lstrip("|")
        parts = raw.split(";")
        if len(parts) < 2 and "|" in raw:
            parts = raw.split("|")
        if len(parts) < 3:
            return
        actor_id = parts[0]
        try:
            hp = int(parts[7]) if len(parts) > 7 else int(parts[2])
        except (ValueError, IndexError):
            hp = 0
        try:
            pa = int(parts[3]) if len(parts) > 3 else 0
        except ValueError:
            pa = 0
        try:
            pm = int(parts[4]) if len(parts) > 4 else 0
        except ValueError:
            pm = 0
        try:
            cell_id = int(parts[5]) if len(parts) > 5 else -1
        except ValueError:
            cell_id = -1
        # hp < 0 = muerto (Dofus Retro no usa 0)
        self._emit("actor_stats", {
            "actor_id": actor_id,
            "hp": hp,
            "pa": pa,
            "pm": pm,
            "cell_id": cell_id,
        })

    def _parse_GDM(self, msg: str) -> None:
        """GDM|<mapid>|<key>|... — Datos del mapa (Dofus Retro 1.29, campos separados por |)."""
        raw = msg[3:].lstrip("|")
        parts = raw.split("|")
        map_id = -1
        coords = ""
        try:
            map_id = int(parts[0].strip())
        except (ValueError, IndexError):
            pass
        self._emit("map_loaded", {"map_id": map_id, "coords": coords})

    def _parse_GM_add(self, data: str) -> None:
        """
        GM+<data> (ya se recibe sin el GM+).

        Formato real Dofus Retro 1.29 (confirmado en tráfico real):
          parts[0] = cell_id
          parts[1] = direction (0-7)
          parts[2] = "0" (desconocido)
          parts[3] = actor_id  (negativo = grupo de mobs, positivo = jugador/npc)
          parts[4] = nombre (jugador) | template_ids separados por coma (mob)
          parts[5] = sprite_type (mob: "-3")
          parts[6] = "sprite^max_lvl,..." (mob)
          parts[7] = "lvl1,lvl2,..." (niveles individuales por monstruo)

        Ejemplo jugador: 390;5;0;22240;Eltrespiernas;10;100^100;0;...
        Ejemplo mob:     18;1;0;-1;48,61,101,59;-3;1569^90,...;8,2,12,3;...
        """
        parts = data.split(";")
        if len(parts) < 4:
            return

        try:
            cell_id = int(parts[0])
        except ValueError:
            cell_id = -1

        try:
            direction = int(parts[1])
        except (ValueError, IndexError):
            direction = 0

        actor_id = parts[3]
        entity_kind = "other"
        template_ids: list[int] = []
        mob_signature = ""
        total_monsters = 0
        total_level = 0
        levels: list[int] = []
        leader_template_id = None
        sprite_type = ""
        sprite_value = None
        extras = ";".join(parts[4:]) if len(parts) > 4 else ""
        primary_field = parts[4].strip() if len(parts) > 4 else ""

        if len(parts) > 5:
            sprite_value, sprite_type = _parse_sprite_type(parts[5])

        entity_kind = _classify_map_actor(actor_id, sprite_value, primary_field)

        if entity_kind == "mob_group":
            if len(parts) > 4:
                gfx_field = parts[4]
                mob_signature = gfx_field
                try:
                    template_ids = [
                        int(x) for x in gfx_field.split(",")
                        if x.strip().lstrip("-").isdigit()
                    ]
                    total_monsters = len(template_ids)
                    leader_template_id = template_ids[0] if template_ids else None
                except ValueError:
                    pass
            if len(parts) > 7:
                try:
                    levels = [
                        int(x) for x in parts[7].split(",")
                        if x.strip().lstrip("-").isdigit()
                    ]
                    total_level = sum(levels)
                except (ValueError, IndexError):
                    pass
            if total_level == 0 and len(parts) > 6:
                try:
                    total_level = sum(
                        int(seg.split("^")[0])
                        for seg in parts[6].split(",")
                        if seg.split("^")[0].lstrip("-").isdigit()
                    )
                except (ValueError, IndexError):
                    pass

        self._emit("map_actor", {
            "actor_id": actor_id,
            "entity_kind": entity_kind,
            "cell_id": cell_id,
            "direction": direction,
            "template_ids": template_ids,
            "mob_signature": mob_signature,
            "total_monsters": total_monsters,
            "total_level": total_level,
            "levels": levels,
            "leader_template_id": leader_template_id,
            "sprite_type": sprite_type,
            "extras": extras,
            "operation": "+",
            "raw": data,
        })
        if actor_id and cell_id >= 0:
            self._emit("fighter_moved", {
                "actor_id": actor_id,
                "cell_id": cell_id,
            })

    def _parse_GM_packet(self, data: str) -> None:
        """
        Parsea cualquier variante de GM como hacía el legado:
        - GM+<data>
        - GM-<id>
        - GM~<id>
        - GM|+data|+data|...
        - GM+data|+data|...
        """
        for raw_part in data.split("|"):
            part = raw_part.strip()
            if not part:
                continue
            op = part[0]
            if op == "+":
                self._parse_GM_add(part[1:])
            elif op in {"-", "~"}:
                self._parse_GM_remove(part[1:])

    def _parse_GM_remove(self, data: str) -> None:
        """GM-<id> (ya se recibe sin el GM-)."""
        actor_id = data.strip()
        logger.info("GM- remove actor=%s", actor_id)
        self._emit("map_actor", {
            "actor_id": actor_id,
            "entity_kind": "removed",
            "cell_id": -1,
            "template_ids": [],
            "mob_signature": "",
            "total_monsters": 0,
            "total_level": 0,
            "leader_template_id": None,
            "operation": "-",
        })

    def _parse_GA(self, msg: str) -> None:
        """
        GA;<action_id>;... — Acción de juego.

        Formato según action_id:
          GA;0;<seq>;<actor_id>;<path>   → movimiento (action 0 con sequence_id extra)
          GA;129;<actor_id>;<pa>;<pm>    → PA/PM update
          GA;<id>;<actor_id>;<params>    → otras acciones
        """
        raw = msg[2:]
        if raw.startswith(";"):
            raw = raw[1:]
        parts = raw.split(";")
        if len(parts) < 2:
            return
        try:
            action_id = int(parts[0])
        except ValueError:
            return

        if action_id in {0, 1}:
            # Movimiento:
            #   GA;0;<seq>;<actor_id>;<path_encoded>
            #   GA;1;<actor_id>;<path_encoded>
            #   GA0;<seq>;<actor_id>;<path_encoded>
            #   GA1;<actor_id>;<path_encoded>
            if action_id == 0:
                if len(parts) < 4:
                    return
                actor_id = parts[2]
                path = parts[3]
            else:
                if len(parts) < 3:
                    return
                actor_id = parts[1]
                path = parts[2]

            dest_cell = self._decode_path_destination(path)
            if dest_cell is not None:
                self._emit("fighter_moved", {"actor_id": actor_id, "cell_id": dest_cell})
            self._emit("game_action", {"actor_id": actor_id, "action_id": action_id, "params": path})

        elif action_id == 129:
            # PA/PM update: GA;129;<actor_id>;<pa>;<pm>
            #                GA129;<actor_id>;<pa>;<pm>
            if len(parts) < 2:
                return
            actor_id = parts[1]
            try:
                pa = int(parts[2]) if len(parts) > 2 else 0
            except (ValueError, IndexError):
                pa = 0
            try:
                pm = int(parts[3]) if len(parts) > 3 else 0
            except (ValueError, IndexError):
                pm = 0
            self._emit("pa_update", {"actor_id": actor_id, "pa": pa, "pm": pm})

        else:
            actor_id = parts[1] if len(parts) > 1 else ""
            params = ";".join(parts[2:]) if len(parts) > 2 else ""
            self._emit("game_action", {"actor_id": actor_id, "action_id": action_id, "params": params})

    # Tabla de direcciones para decodificación de path Dofus Retro
    _PATH_CHARS = "abcdefghijklmnopqrstuvwx"  # 0-7 en base 3 comprimida, aprox
    _DIRECTION_DELTA: dict[str, tuple[int, int]] = {
        # (row_delta, col_delta) para cada char de dirección
        # Basado en Dofus Retro: 8 direcciones, 2 chars por paso
    }

    @staticmethod
    def _decode_path_destination(path: str) -> int | None:
        """
        Decodifica el destino final de un path de movimiento Dofus Retro.
        El path es una cadena donde cada 2 chars representan una celda.
        Retorna el cell_id destino, o None si no se puede decodificar.

        Encoding Dofus Retro: cada char representa un cell_id en base 64
        usando el alfabeto "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
        Cada 2 chars = 1 cell_id: cell = (ord64[c1] << 6) | ord64[c2]
        """
        if not path or len(path) < 2:
            return None
        # Tomar los últimos 2 caracteres del path (destino)
        CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
        c1 = path[-2]
        c2 = path[-1]
        try:
            v1 = CHARS.index(c1)
            v2 = CHARS.index(c2)
            return (v1 << 6) | v2
        except (ValueError, IndexError):
            return None

    def _parse_GJK(self, msg: str) -> None:
        """
        GJK|<fighter_id>|<team_id>|<cell_id>|<aura>|<alive>|...
        Split por | (NO por ; — bug conocido de parsers viejos).
        """
        raw = msg[3:].lstrip("|")
        parts = raw.split("|")
        if len(parts) < 3:
            return
        fighter_id = parts[0]
        team_id = parts[1] if len(parts) > 1 else "0"
        try:
            cell_id = int(parts[2]) if len(parts) > 2 else -1
        except ValueError:
            cell_id = -1
        self._emit("join_fighter", {
            "fighter_id": fighter_id,
            "team_id": team_id,
            "cell_id": cell_id,
        })

    def _parse_GIC(self, msg: str) -> None:
        """GIC|<cell>|<cell>|... — Celdas iniciales de combate (arena state)."""
        raw = msg[3:].lstrip("|")
        fighters: list[dict] = []
        cells: list[int] = []
        if "|" in raw and ";" in raw:
            for raw_entry in raw.split("|"):
                entry = raw_entry.strip()
                if not entry:
                    continue
                parts = entry.split(";")
                if len(parts) < 2:
                    continue
                actor_id = parts[0].strip()
                try:
                    cell_id = int(parts[1].strip())
                except ValueError:
                    continue
                fighters.append({
                    "actor_id": actor_id,
                    "cell_id": cell_id,
                    "direction": parts[2].strip() if len(parts) > 2 else "",
                })
                cells.append(cell_id)
        else:
            if "|" in raw:
                cells_raw = raw.split("|")
            elif ";" in raw:
                cells_raw = raw.split(";")
            else:
                cells_raw = raw.split(",")
            for c in cells_raw:
                c = c.strip()
                try:
                    cells.append(int(c))
                except ValueError:
                    pass
        self._emit("arena_state", {"fighters": fighters, "cells": cells})

    def _parse_Ow(self, msg: str) -> None:
        """Ow<current>~<max> — Actualización de pods (peso del inventario)."""
        raw = msg[2:]
        sep = "~" if "~" in raw else ("|" if "|" in raw else None)
        if sep is None:
            return
        parts = raw.split(sep, 1)
        try:
            current = int(parts[0])
            max_pods = int(parts[1]) if len(parts) > 1 else 1000
        except ValueError:
            return
        self._emit("pods_update", {"current": current, "max": max_pods})

    def _parse_SC(self, msg: str) -> None:
        """SC|<name>;<level>;... — Datos del personaje (Server Character)."""
        raw = msg[2:].lstrip("|")
        parts = raw.split(";")
        if len(parts) < 2:
            return
        try:
            spell_id = int(parts[0].strip())
            turns_remaining = int(parts[1].strip())
        except ValueError:
            return
        self._emit("spell_cooldown", {
            "actor_id": self._my_actor_id or "",
            "spell_id": spell_id,
            "turns_remaining": turns_remaining,
        })

    def _parse_PM_own(self, msg: str) -> None:
        """PM~<actor_id> — Identificador del propio jugador."""
        actor_id = msg[2:].lstrip("~").strip()
        if actor_id:
            self._my_actor_id = actor_id
            self._emit("player_profile", {"actor_id": actor_id, "name": ""})
            logger.info("DofusSniffer: actor_id propio detectado: %s", actor_id)

    def _parse_Im(self, msg: str) -> None:
        """Im<msg_id>;<args> — Mensaje de información del servidor."""
        raw = msg[2:].lstrip("|")
        parts = raw.split(";", 1)
        msg_id = parts[0]
        args = parts[1] if len(parts) > 1 else ""
        self._emit("info_msg", {"msg_id": msg_id, "args": args})

    @staticmethod
    def _split_next_message(buf: bytes) -> tuple[bytes, bytes] | None:
        match = re.search(rb"[\x00\n]", buf)
        if match is None:
            return None
        idx = match.start()
        return buf[:idx], buf[idx + 1:]

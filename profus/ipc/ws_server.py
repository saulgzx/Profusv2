"""
profus/ipc/ws_server.py — WebSocket IPC Server.

Comunicación en tiempo real con el Control Center C#.
Puerto: configurable (default: 8765)
Auth: shared token en header Authorization: Bearer <token>
Protocol: JSON, una línea por mensaje

Streams disponibles:
  "snapshots" → RuntimeSnapshot cada snapshot_interval_ms (default: 500ms)
  "log"       → LogLine en tiempo real
  "livemap"   → LiveMapSnapshot a 2 FPS

Backpressure:
  Dropear "log" primero, luego "livemap", NUNCA "snapshots".
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

logger = logging.getLogger(__name__)


@dataclass
class IPCConfig:
    host: str = "localhost"
    port: int = 8765
    token: str = ""
    snapshot_interval_ms: int = 500
    max_log_queue: int = 1000
    max_snapshot_queue: int = 100
    max_livemap_queue: int = 50


BOT_VERSION = "2.0.0"
SCHEMA_VERSION = 1

HELLO_MSG = {
    "type": "system.hello",
    "schema_version": SCHEMA_VERSION,
    "capabilities": ["snapshots", "log", "livemap", "commands"],
    "bot_version": BOT_VERSION,
}

# Comandos válidos recibidos del cliente
VALID_COMMANDS = {
    "bot.start", "bot.stop", "bot.pause", "bot.resume",
    "bot.reload_config", "bot.change_mode", "nav.set_route",
    "combat.set_profile", "grid.calibrate", "stats.reset",
    # Comandos adicionales usados por el Control Center
    "set_combat_config", "set_route", "set_config",
    "force_end_turn", "save_calibration",
    "grid.capture_sample", "grid.clear_samples",
    "grid.set_default_origin",
}


class WebSocketServer:
    """
    WebSocket IPC Server asyncio.
    Requiere: pip install websockets
    """

    def __init__(
        self,
        config: IPCConfig,
        bus,          # EventBus
        state_getter: Callable,   # () → RuntimeState
        diagnostics_getter: Callable | None = None,
    ) -> None:
        self._config = config
        self._bus = bus
        self._get_state = state_getter
        self._get_diagnostics = diagnostics_getter
        self._server = None
        self._clients: dict[int, dict] = {}   # id(client) → client dict
        self._running = False

    async def start(self) -> None:
        try:
            import websockets
        except ImportError:
            logger.error("WebSocketServer: 'websockets' no instalado. Ejecuta: pip install websockets")
            return

        self._running = True
        self._server = await websockets.serve(
            self._ws_handler,
            self._config.host,
            self._config.port,
        )
        logger.info("WebSocketServer: escuchando en ws://%s:%d", self._config.host, self._config.port)
        # Iniciar loop de snapshots
        asyncio.create_task(self._snapshot_loop())
        # Suscribir al EventBus para livemap
        async def _on_livemap_event(event):
            map_actors = list(getattr(event, "map_actors", ()))
            players = [a for a in map_actors if a.get("entity_kind") == "player"]
            npcs = [a for a in map_actors if a.get("entity_kind") == "npc"]

            # Usar map_id del estado real como fallback si el GridProjector aún no lo tiene
            map_id = event.map_id
            if map_id <= 0 and self._get_state is not None:
                state = self._get_state()
                if state is not None:
                    map_id = state.map.map_id

            await self.broadcast_livemap({
                "map_id":     map_id,
                "fighters":   list(event.fighters),
                "players":    players,
                "npcs":       npcs,
                "resources":  list(event.resources),
                "grid_score": event.grid_score,
                "cell_count": getattr(event, "cell_count", 560),
                "origin":     list(event.origin) if event.origin else [],
                "slopes":     event.slopes or {},
                "map_actors": map_actors,
                "calibration_method": getattr(event, "calibration_method", ""),
                "calibration_sample_count": getattr(event, "calibration_sample_count", 0),
                "calibration_rms_error": getattr(event, "calibration_rms_error", 0.0),
                "calibration_max_error": getattr(event, "calibration_max_error", 0.0),
                "calibration_sample_cells": list(getattr(event, "calibration_sample_cells", ()) or ()),
                "ts":         time.time(),
            })
        self._bus.subscribe("grid.livemap_snapshot", _on_livemap_event)
        # Enganchar logging de Python → GUI
        _install_ws_log_handler(self)

    async def stop(self) -> None:
        self._running = False
        if self._server:
            self._server.close()
            await self._server.wait_closed()
        logger.info("WebSocketServer: detenido")

    # ------------------------------------------------------------------
    # Handler por conexión
    # ------------------------------------------------------------------

    async def _ws_handler(self, websocket) -> None:
        """Handler por conexión (una coroutine por cliente)."""
        # 1. Autenticar token
        if self._config.token:
            auth_header = websocket.request_headers.get("Authorization", "")
            expected = f"Bearer {self._config.token}"
            if auth_header != expected:
                await websocket.close(4003, "Unauthorized")
                logger.warning("WebSocketServer: conexión rechazada (token inválido)")
                return

        # 2. Enviar system.hello
        await self._send(websocket, HELLO_MSG)

        # Estado del cliente
        client = {
            "ws": websocket,
            "streams": set(),
            "snapshot_queue": asyncio.Queue(maxsize=self._config.max_snapshot_queue),
            "log_queue": asyncio.Queue(maxsize=self._config.max_log_queue),
            "livemap_queue": asyncio.Queue(maxsize=self._config.max_livemap_queue),
        }
        self._clients[id(client)] = client

        try:
            # 3. Loop: recibir comandos + enviar streams
            receive_task = asyncio.create_task(self._receive_loop(websocket, client))
            send_task = asyncio.create_task(self._send_loop(websocket, client))
            done, pending = await asyncio.wait(
                [receive_task, send_task],
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
        except Exception as e:
            logger.error("WebSocketServer: error en handler: %s", e)
        finally:
            self._clients.pop(id(client), None)

    async def _receive_loop(self, websocket, client: dict) -> None:
        """Loop de recepción de mensajes del cliente."""
        try:
            async for raw in websocket:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    logger.warning("WebSocketServer: JSON inválido: %s", raw[:100])
                    continue

                msg_type = msg.get("type", "")

                if msg_type == "subscribe":
                    streams = set(msg.get("streams", []))
                    client["streams"] = streams
                    await self._send(websocket, {"type": "subscribed", "streams": list(streams)})

                elif msg_type == "command":
                    await self._handle_command(websocket, msg)

                elif msg_type == "ping":
                    await self._send(websocket, {"type": "pong", "ts": time.time()})

        except Exception as e:
            logger.debug("WebSocketServer: receive_loop terminado: %s", e)

    async def _send_loop(self, websocket, client: dict) -> None:
        """Loop de envío de streams suscritos."""
        try:
            while True:
                streams = client["streams"]

                # Snapshot
                if "snapshots" in streams:
                    try:
                        msg = client["snapshot_queue"].get_nowait()
                        await self._send(websocket, msg)
                    except asyncio.QueueEmpty:
                        pass

                # Log
                if "log" in streams:
                    try:
                        msg = client["log_queue"].get_nowait()
                        await self._send(websocket, msg)
                    except asyncio.QueueEmpty:
                        pass

                # LiveMap
                if "livemap" in streams:
                    try:
                        msg = client["livemap_queue"].get_nowait()
                        await self._send(websocket, msg)
                    except asyncio.QueueEmpty:
                        pass

                await asyncio.sleep(0.05)
        except Exception as e:
            logger.debug("WebSocketServer: send_loop terminado: %s", e)

    async def _handle_command(self, websocket, msg: dict) -> None:
        """Procesa un comando del cliente y emite al EventBus."""
        command = msg.get("command", "")
        params = msg.get("params", {})
        request_id = msg.get("request_id", str(uuid.uuid4()))

        if command not in VALID_COMMANDS:
            await self._send(websocket, {
                "type": "ack",
                "request_id": request_id,
                "ok": False,
                "error": f"Comando desconocido: {command}",
            })
            return

        # Emitir al EventBus como evento de sistema
        from profus.domain.events import FlagsUpdateEvent
        try:
            await self._bus.publish(FlagsUpdateEvent(
                key="ws_command",
                value={"command": command, "params": params, "request_id": request_id},
            ))
            await self._send(websocket, {
                "type": "ack",
                "request_id": request_id,
                "ok": True,
                "error": None,
            })
        except Exception as e:
            await self._send(websocket, {
                "type": "ack",
                "request_id": request_id,
                "ok": False,
                "error": str(e),
            })

    # ------------------------------------------------------------------
    # Broadcast
    # ------------------------------------------------------------------

    async def broadcast_snapshot(self, snapshot_dict: dict) -> None:
        """Envía un snapshot a todos los clientes suscritos a 'snapshots'."""
        msg = {"type": "bot.snapshot", **snapshot_dict}
        for client in list(self._clients.values()):
            if "snapshots" in client.get("streams", set()):
                try:
                    client["snapshot_queue"].put_nowait(msg)
                except asyncio.QueueFull:
                    pass  # Backpressure: dropear snapshot viejo

    async def broadcast_livemap(self, data: dict) -> None:
        """Envía un snapshot de livemap a los clientes suscritos a 'livemap'."""
        msg = {"type": "grid.livemap_snapshot", **data}
        for client in list(self._clients.values()):
            if "livemap" in client.get("streams", set()):
                try:
                    client["livemap_queue"].put_nowait(msg)
                except asyncio.QueueFull:
                    pass  # Backpressure: dropear livemap viejo

    async def broadcast_log(self, line: str, level: str = "INFO") -> None:
        """Envía una línea de log a los clientes suscritos a 'log'."""
        msg = {
            "type": "bot.log",
            "level": level,
            "tag": _tag_from_log_line(line),
            "message": line,
            "ts": time.time(),
        }
        for client in list(self._clients.values()):
            if "log" in client.get("streams", set()):
                try:
                    client["log_queue"].put_nowait(msg)
                except asyncio.QueueFull:
                    pass  # Backpressure: dropear log

    # ------------------------------------------------------------------
    # Loop de snapshots periódicos
    # ------------------------------------------------------------------

    async def _snapshot_loop(self) -> None:
        interval = self._config.snapshot_interval_ms / 1000.0
        while self._running:
            try:
                if self._clients:
                    state = self._get_state()
                    if state is not None:
                        diagnostics = self._get_diagnostics() if self._get_diagnostics else None
                        snap = _build_flat_snapshot(state, diagnostics)
                        await self.broadcast_snapshot(snap)
            except Exception as e:
                logger.error("WebSocketServer: error en snapshot_loop: %s", e)
            await asyncio.sleep(interval)

    # ------------------------------------------------------------------
    # Helper
    # ------------------------------------------------------------------

    @staticmethod
    async def _send(websocket, msg: dict) -> None:
        try:
            await websocket.send(json.dumps(msg, ensure_ascii=False))
        except Exception as e:
            logger.debug("WebSocketServer: error al enviar: %s", e)

    @property
    def client_count(self) -> int:
        return len(self._clients)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_flat_snapshot(state, diagnostics: dict | None = None) -> dict:
    """
    Construye el snapshot plano que espera RuntimeSnapshot.cs del Control Center.
    Mapea el RuntimeState anidado a un dict con claves flat.
    """
    b = state.bot
    c = state.char
    m = state.map
    cb = state.combat
    s = state.session

    snap = {
        # Bot
        "bot_state":        b.state,
        "bot_mode":         b.mode.value,
        "paused":           b.paused,
        "actor_id":         b.actor_id,

        # Char
        "hp":               c.hp,
        "hp_max":           c.hp_max,
        "pa":               c.pa,
        "pm":               c.pm,
        "pods_current":     c.pods_current,
        "pods_max":         c.pods_max,

        # Map
        "map_id":           m.map_id,
        "map_coords":       m.coords,

        # Combat
        "in_combat":        cb.in_combat,
        "my_turn":          cb.is_my_turn,
        "my_cell":          cb.my_cell,
        "turn_number":      cb.turn_number,
        "spell_cooldowns":  dict(cb.spell_cooldowns or {}),

        # Session
        "fights_total":     s.fights_total,
        "fights_per_hour":  s.fights_per_hour,
        "gather_total":     s.gather_total,
        "gather_per_hour":  s.gather_per_hour,
        "kamas_delta":      s.kamas_delta,
        "xp_delta":         s.xp_delta,
        "session_start":    s.session_start,
        "uptime_seconds":   s.uptime_seconds,

        # Timestamp
        "ts":               time.time(),
    }
    if diagnostics:
        snap.update(diagnostics)
    return snap


# ---------------------------------------------------------------------------
# WebSocket Log Handler — rutar logging de Python al GUI
# ---------------------------------------------------------------------------

import logging as _logging


class _WsLogHandler(_logging.Handler):
    """
    Logging handler que reenvía registros al WebSocket broadcast_log.
    Se instala sobre el logger raíz para capturar todos los módulos.
    Evita recursión ignorando mensajes del propio ws_server.
    """

    def __init__(self, server: "WebSocketServer") -> None:
        super().__init__()
        self._server = server
        self._loop: asyncio.AbstractEventLoop | None = None
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

    def emit(self, record: _logging.LogRecord) -> None:
        # Evitar recursión desde websockets/ws_server internos
        if record.name.startswith("websockets"):
            return
        try:
            line = self.format(record)
            level = record.levelname
            loop = self._loop
            if loop and not loop.is_closed():
                asyncio.run_coroutine_threadsafe(
                    self._server.broadcast_log(line, level), loop
                )
        except Exception:
            pass  # nunca crashear el bot por un log


def _install_ws_log_handler(server: "WebSocketServer") -> None:
    """Instala el WsLogHandler en el logger raíz."""
    handler = _WsLogHandler(server)
    handler.setFormatter(_logging.Formatter("%(name)s: %(message)s"))
    handler.setLevel(_logging.DEBUG)
    root = _logging.getLogger()
    # Evitar duplicados si se llama más de una vez
    root.handlers = [h for h in root.handlers if not isinstance(h, _WsLogHandler)]
    root.addHandler(handler)


def _tag_from_log_line(line: str) -> str:
    text = (line or "").lower()
    if "sniffer" in text or "dofussniffer" in text:
        return "SNF"
    if "grid" in text:
        return "GRD"
    if "vision" in text:
        return "VIS"
    if "combat" in text:
        return "CMB"
    if "navigation" in text or "teleport" in text:
        return "NAV"
    if "bank" in text:
        return "BNK"
    if "safety" in text:
        return "SAF"
    return "BOT"

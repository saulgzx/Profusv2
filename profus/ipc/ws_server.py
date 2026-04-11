"""
profus/ipc/ws_server.py — WebSocket IPC Server.

Comunicación en tiempo real con el Control Center C#.
Puerto: configurable (default: 8765)
Auth: shared token en header Authorization: Bearer <token>
Protocol: JSON, una línea por mensaje

Streams disponibles:
  "snapshot" → RuntimeSnapshot cada snapshot_interval_ms (default: 500ms)
  "log"      → LogLine en tiempo real
  "livemap"  → LiveMapSnapshot a 2 FPS

Backpressure:
  Dropear "log" primero, luego "livemap", NUNCA "snapshot".
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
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
    "capabilities": ["snapshot", "log", "livemap", "commands"],
    "bot_version": BOT_VERSION,
}

# Comandos válidos recibidos del cliente
VALID_COMMANDS = {
    "bot.start", "bot.stop", "bot.pause", "bot.resume",
    "bot.reload_config", "bot.change_mode", "nav.set_route",
    "combat.set_profile", "grid.calibrate", "stats.reset",
    # Comandos del Control Center C# (nombre corto)
    "pause", "resume", "stop", "start",
    "set_combat_config", "force_end_turn", "set_route", "set_config",
    "save_calibration",
}


def _state_to_flat_snap(state, ts: float) -> dict:
    """
    Convierte RuntimeState → dict plano que coincide con RuntimeSnapshot.cs del Control Center.
    """
    d = state.to_dict()
    bot = d.get("bot", {})
    char = d.get("char", {})
    mp = d.get("map", {})
    combat = d.get("combat", {})
    session = d.get("session", {})
    return {
        "type": "bot.snapshot",
        "ts": ts,
        "bot_state":       bot.get("state", "idle"),
        "bot_mode":        bot.get("mode", "farming"),
        "paused":          bot.get("paused", False),
        "actor_id":        bot.get("actor_id", ""),
        "hp":              char.get("hp", 0),
        "hp_max":          char.get("hp_max", 0),
        "pa":              char.get("pa", 0),
        "pm":              char.get("pm", 0),
        "pods_current":    char.get("pods_current", 0),
        "pods_max":        char.get("pods_max", 0),
        "map_id":          mp.get("map_id", -1),
        "map_coords":      mp.get("coords", ""),
        "in_combat":       combat.get("in_combat", False),
        "my_turn":         combat.get("is_my_turn", False),
        "my_cell":         combat.get("my_cell", None),
        "turn_number":     combat.get("turn_number", 0),
        "fights_total":    session.get("fights_total", 0),
        "fights_per_hour": session.get("fights_per_hour", 0.0),
        "gather_total":    session.get("gather_total", 0),
        "gather_per_hour": session.get("gather_per_hour", 0.0),
        "kamas_delta":     session.get("kamas_delta", 0),
        "xp_delta":        session.get("xp_delta", 0),
        "session_start":   session.get("session_start", 0.0),
        "uptime_seconds":  session.get("uptime_seconds", 0.0),
    }


class WebSocketServer:
    """
    WebSocket IPC Server asyncio.
    Requiere: pip install websockets
    """

    def __init__(
        self,
        config: IPCConfig,
        bus,                    # EventBus
        state_getter: Callable, # () → RuntimeState
    ) -> None:
        self._config = config
        self._bus = bus
        self._get_state = state_getter
        self._server = None
        # dict[int, client_dict] — id(client) → client dict completo
        self._clients: dict[int, dict] = {}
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
        asyncio.create_task(self._snapshot_loop())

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
        client: dict = {
            "ws": websocket,
            "streams": set(),
            "snapshot_queue": asyncio.Queue(maxsize=self._config.max_snapshot_queue),
            "log_queue": asyncio.Queue(maxsize=self._config.max_log_queue),
            "livemap_queue": asyncio.Queue(maxsize=self._config.max_livemap_queue),
        }
        cid = id(client)
        self._clients[cid] = client
        logger.info("WebSocketServer: cliente conectado (total: %d)", len(self._clients))

        try:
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
            self._clients.pop(cid, None)
            logger.info("WebSocketServer: cliente desconectado (total: %d)", len(self._clients))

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
                    logger.debug("WebSocketServer: cliente suscrito a %s", streams)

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

                # Snapshot (prioridad máxima — nunca dropear)
                if "snapshot" in streams:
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
        # C# envía "payload", Python internamente usa "params"
        params = msg.get("payload", msg.get("params", {})) or {}
        request_id = msg.get("request_id", str(uuid.uuid4()))

        if command not in VALID_COMMANDS:
            await self._send(websocket, {
                "type": "ack",
                "request_id": request_id,
                "ok": False,
                "error": f"Comando desconocido: {command}",
            })
            return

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
    # Broadcast público
    # ------------------------------------------------------------------

    def push_log(self, level: str, tag: str, message: str) -> None:
        """Empuja una línea de log a todos los clientes suscritos. Llamable desde cualquier thread."""
        msg = {
            "type": "bot.log",
            "ts": time.time(),
            "level": level,
            "tag": tag,
            "message": message,
        }
        for client in list(self._clients.values()):
            if "log" in client["streams"]:
                try:
                    client["log_queue"].put_nowait(msg)
                except asyncio.QueueFull:
                    pass  # Dropear log si la cola está llena

    def push_livemap(self, livemap_dict: dict) -> None:
        """Empuja un LiveMapSnapshot a todos los clientes suscritos."""
        msg = {"type": "grid.livemap_snapshot", **livemap_dict}
        for client in list(self._clients.values()):
            if "livemap" in client["streams"]:
                try:
                    client["livemap_queue"].put_nowait(msg)
                except asyncio.QueueFull:
                    pass

    # ------------------------------------------------------------------
    # Loop de snapshots periódicos
    # ------------------------------------------------------------------

    async def _snapshot_loop(self) -> None:
        interval = self._config.snapshot_interval_ms / 1000.0
        while self._running:
            try:
                state = self._get_state()
                if state is not None and self._clients:
                    snap = _state_to_flat_snap(state, time.time())
                    for client in list(self._clients.values()):
                        if "snapshot" in client["streams"]:
                            try:
                                client["snapshot_queue"].put_nowait(snap)
                            except asyncio.QueueFull:
                                # Dropear el más viejo y encolar el nuevo
                                try:
                                    client["snapshot_queue"].get_nowait()
                                    client["snapshot_queue"].put_nowait(snap)
                                except asyncio.QueueEmpty:
                                    pass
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

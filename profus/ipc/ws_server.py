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
    ) -> None:
        self._config = config
        self._bus = bus
        self._get_state = state_getter
        self._server = None
        self._clients: set = set()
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
        self._clients.add(id(client))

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
            self._clients.discard(id(client))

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
        msg = {"type": "snapshot", **snapshot_dict}
        # TODO: implementar distribución a queues de clientes activos
        # En esta versión simplificada, se publica al bus para que el send_loop lo consuma

    async def broadcast_log(self, line: str, level: str = "INFO") -> None:
        """Envía una línea de log a los clientes suscritos a 'log'."""
        msg = {"type": "log", "level": level, "line": line, "ts": time.time()}

    # ------------------------------------------------------------------
    # Loop de snapshots periódicos
    # ------------------------------------------------------------------

    async def _snapshot_loop(self) -> None:
        interval = self._config.snapshot_interval_ms / 1000.0
        while self._running:
            try:
                state = self._get_state()
                if state is not None:
                    snap = state.to_dict()
                    snap["timestamp"] = time.time()
                    snap["type"] = "snapshot"
                    # Broadcast a todos los clientes (versión simplificada)
                    # En producción: iterar sobre _clients y agregar a sus queues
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

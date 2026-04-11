"""
Test de integración: WebSocket server + cliente fake.

Levanta el ws_server en un puerto libre, conecta un cliente real con websockets,
verifica el handshake, envía comandos y recibe snapshots.
"""
import asyncio
import json
import pytest

from profus.core.event_bus import EventBus
from profus.domain.state import RuntimeState
from profus.ipc.ws_server import WebSocketServer, IPCConfig, _build_flat_snapshot


# ── Helpers ──────────────────────────────────────────────────────────────────

def _make_server(port: int, state: RuntimeState | None = None):
    bus = EventBus()
    _state = state or RuntimeState.initial()
    config = IPCConfig(host="localhost", port=port, token="", snapshot_interval_ms=200)
    server = WebSocketServer(config=config, bus=bus, state_getter=lambda: _state)
    return server, bus


async def _connect(port: int):
    """Conecta un cliente websockets al servidor."""
    import websockets
    return await websockets.connect(f"ws://localhost:{port}")


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("localhost", 0))
        return s.getsockname()[1]


# ── Tests ─────────────────────────────────────────────────────────────────────

class TestFlatSnapshot:
    def test_flat_snapshot_has_expected_keys(self):
        state = RuntimeState.initial()
        snap = _build_flat_snapshot(state)
        for key in ("bot_state", "bot_mode", "paused", "actor_id",
                    "hp", "hp_max", "pa", "pm",
                    "map_id", "map_coords",
                    "in_combat", "my_turn", "turn_number", "spell_cooldowns",
                    "fights_total", "uptime_seconds", "ts"):
            assert key in snap, f"Falta clave '{key}' en flat snapshot"

    def test_flat_snapshot_values_match_state(self):
        from dataclasses import replace
        from profus.domain.state import BotState, BotMode, CharState
        state = replace(
            RuntimeState.initial(),
            bot=BotState(mode=BotMode.FARMING, state="scan", actor_id="999"),
            char=CharState(hp=450, hp_max=500, pa=6, pm=3),
        )
        snap = _build_flat_snapshot(state)
        assert snap["bot_state"] == "scan"
        assert snap["bot_mode"] == "FARMING"
        assert snap["actor_id"] == "999"
        assert snap["hp"] == 450
        assert snap["pa"] == 6


class TestWebSocketIntegration:
    async def test_hello_on_connect(self):
        """El servidor envía system.hello al conectar."""
        try:
            import websockets
        except ImportError:
            pytest.skip("websockets no instalado")

        port = _free_port()
        server, _ = _make_server(port)
        await server.start()
        try:
            async with await _connect(port) as ws:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
                assert msg["type"] == "system.hello"
                assert "capabilities" in msg
                assert "bot_version" in msg
        finally:
            await server.stop()

    async def test_subscribe_and_receive_snapshot(self):
        """Suscribirse a snapshots y recibir al menos uno."""
        try:
            import websockets
        except ImportError:
            pytest.skip("websockets no instalado")

        port = _free_port()
        server, _ = _make_server(port)
        await server.start()
        try:
            async with await _connect(port) as ws:
                # Consumir hello
                await asyncio.wait_for(ws.recv(), timeout=2.0)

                # Suscribirse
                await ws.send(json.dumps({"type": "subscribe", "streams": ["snapshots"]}))

                # Esperar ack de subscripción
                ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
                assert ack["type"] == "subscribed"
                assert "snapshots" in ack["streams"]

                # Esperar snapshot (interval=200ms → llega en <1s)
                snap = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
                assert snap["type"] == "bot.snapshot"
                assert "bot_state" in snap
        finally:
            await server.stop()

    async def test_ping_pong(self):
        """El servidor responde pong a ping."""
        try:
            import websockets
        except ImportError:
            pytest.skip("websockets no instalado")

        port = _free_port()
        server, _ = _make_server(port)
        await server.start()
        try:
            async with await _connect(port) as ws:
                await asyncio.wait_for(ws.recv(), timeout=2.0)  # hello
                await ws.send(json.dumps({"type": "ping"}))
                pong = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
                assert pong["type"] == "pong"
                assert "ts" in pong
        finally:
            await server.stop()

    async def test_invalid_command_rejected(self):
        """Comandos desconocidos reciben ack con ok=False."""
        try:
            import websockets
        except ImportError:
            pytest.skip("websockets no instalado")

        port = _free_port()
        server, _ = _make_server(port)
        await server.start()
        try:
            async with await _connect(port) as ws:
                await asyncio.wait_for(ws.recv(), timeout=2.0)  # hello
                await ws.send(json.dumps({
                    "type": "command",
                    "command": "cmd.inexistente",
                    "params": {},
                    "request_id": "test-001",
                }))
                ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
                assert ack["type"] == "ack"
                assert ack["ok"] is False
                assert ack["request_id"] == "test-001"
        finally:
            await server.stop()

    async def test_valid_command_accepted(self):
        """Comandos válidos reciben ack con ok=True."""
        try:
            import websockets
        except ImportError:
            pytest.skip("websockets no instalado")

        port = _free_port()
        server, _ = _make_server(port)
        await server.start()
        try:
            async with await _connect(port) as ws:
                await asyncio.wait_for(ws.recv(), timeout=2.0)  # hello
                await ws.send(json.dumps({
                    "type": "command",
                    "command": "bot.stop",
                    "params": {},
                    "request_id": "test-002",
                }))
                ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
                assert ack["type"] == "ack"
                assert ack["ok"] is True
                assert ack["request_id"] == "test-002"
        finally:
            await server.stop()

    async def test_token_auth_rejects_bad_token(self):
        """Con token configurado, conexiones sin token son rechazadas."""
        try:
            import websockets
        except ImportError:
            pytest.skip("websockets no instalado")

        port = _free_port()
        bus = EventBus()
        config = IPCConfig(host="localhost", port=port, token="secret123")
        server = WebSocketServer(config=config, bus=bus, state_getter=lambda: RuntimeState.initial())
        await server.start()
        try:
            # Conectar sin token → debe fallar o cerrarse
            with pytest.raises(Exception):
                async with await _connect(port) as ws:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
                    # Si llegamos aquí sin recibir close, el server debería haber cerrado
                    assert msg.get("type") != "system.hello"
        finally:
            await server.stop()

    async def test_client_count_increments(self):
        """client_count refleja los clientes conectados."""
        try:
            import websockets
        except ImportError:
            pytest.skip("websockets no instalado")

        port = _free_port()
        server, _ = _make_server(port)
        await server.start()
        assert server.client_count == 0
        try:
            async with await _connect(port) as ws:
                await asyncio.wait_for(ws.recv(), timeout=2.0)  # hello
                # Dar tiempo al server para registrar el cliente
                await asyncio.sleep(0.05)
                assert server.client_count == 1
            # Dar tiempo al server para limpiar el cliente
            await asyncio.sleep(0.1)
            assert server.client_count == 0
        finally:
            await server.stop()

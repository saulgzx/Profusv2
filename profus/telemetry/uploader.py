"""
profus/telemetry/uploader.py — TelemetryUploader.

Envía métricas de sesión a Railway (o cualquier endpoint HTTP).
- POST /api/session   → snapshot de sesión completo al finalizar
- POST /api/heartbeat → latido periódico con stats básicas
- SSE  /api/stream    → opcional: escucha eventos de control remoto

Configuración vía config/bot.yaml:
  telemetry:
    enabled: true
    endpoint: "https://profus.up.railway.app"
    token: ""
    heartbeat_interval_s: 60
    session_post_on_stop: true
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Callable

logger = logging.getLogger(__name__)


@dataclass
class TelemetryConfig:
    enabled: bool = False
    endpoint: str = ""
    token: str = ""
    heartbeat_interval_s: float = 60.0
    session_post_on_stop: bool = True
    sse_enabled: bool = False
    timeout_s: float = 10.0


class TelemetryUploader:
    """
    Sube métricas de sesión a Railway vía HTTP.

    Diseño:
    - No bloquea el loop principal: todas las operaciones son async con timeout.
    - Si el endpoint no está disponible → log warning, continúa silenciosamente.
    - No guarda estado local entre sesiones (Railway es la fuente de verdad).
    """

    def __init__(
        self,
        config: TelemetryConfig,
        state_getter: Callable | None = None,
    ) -> None:
        self._config = config
        self._get_state = state_getter
        self._running = False
        self._session_id = f"session_{int(time.time())}"
        self._heartbeat_task: asyncio.Task | None = None
        self._sse_task: asyncio.Task | None = None

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if not self._config.enabled or not self._config.endpoint:
            logger.debug("TelemetryUploader: desactivado o sin endpoint configurado")
            return

        self._running = True
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        if self._config.sse_enabled:
            self._sse_task = asyncio.create_task(self._sse_loop())
        logger.info("TelemetryUploader: iniciado → %s", self._config.endpoint)

    async def stop(self) -> None:
        self._running = False
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
        if self._sse_task:
            self._sse_task.cancel()

        if self._config.session_post_on_stop:
            await self._post_session_end()

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    async def post_session_start(self, meta: dict | None = None) -> None:
        """Notifica el inicio de una nueva sesión."""
        payload = {
            "event": "session.start",
            "session_id": self._session_id,
            "ts": time.time(),
            **(meta or {}),
        }
        await self._post("/api/session", payload)

    async def post_event(self, event_name: str, data: dict | None = None) -> None:
        """Envía un evento puntual (muerte, banco, level-up, etc.)."""
        payload = {
            "event": event_name,
            "session_id": self._session_id,
            "ts": time.time(),
            **(data or {}),
        }
        await self._post("/api/event", payload)

    # ------------------------------------------------------------------
    # Loops internos
    # ------------------------------------------------------------------

    async def _heartbeat_loop(self) -> None:
        interval = self._config.heartbeat_interval_s
        while self._running:
            try:
                await self._send_heartbeat()
            except Exception as e:
                logger.debug("TelemetryUploader: error en heartbeat: %s", e)
            await asyncio.sleep(interval)

    async def _send_heartbeat(self) -> None:
        payload: dict = {
            "event": "heartbeat",
            "session_id": self._session_id,
            "ts": time.time(),
        }
        if self._get_state is not None:
            state = self._get_state()
            if state is not None:
                s = state.session
                payload.update({
                    "fights_total":     s.fights_total,
                    "gather_total":     s.gather_total,
                    "kamas_delta":      s.kamas_delta,
                    "xp_delta":         s.xp_delta,
                    "uptime_seconds":   s.uptime_seconds,
                    "map_coords":       state.map.coords,
                    "bot_state":        state.bot.state,
                })
        await self._post("/api/heartbeat", payload)

    async def _post_session_end(self) -> None:
        payload: dict = {
            "event": "session.end",
            "session_id": self._session_id,
            "ts": time.time(),
        }
        if self._get_state is not None:
            state = self._get_state()
            if state is not None:
                payload["session_summary"] = state.session.to_dict()
        await self._post("/api/session", payload)

    async def _sse_loop(self) -> None:
        """
        Escucha Server-Sent Events del servidor Railway para control remoto.
        Reconecta automáticamente con backoff en caso de error.
        """
        url = f"{self._config.endpoint.rstrip('/')}/api/stream"
        backoff = 2.0

        while self._running:
            try:
                await self._listen_sse(url)
                backoff = 2.0
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("TelemetryUploader: SSE desconectado (%s), reintento en %.0fs", e, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60.0)

    async def _listen_sse(self, url: str) -> None:
        try:
            import aiohttp
        except ImportError:
            logger.warning("TelemetryUploader: 'aiohttp' no instalado, SSE desactivado. pip install aiohttp")
            self._running = False
            return

        headers = self._build_headers()
        headers["Accept"] = "text/event-stream"

        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=None)) as resp:
                if resp.status != 200:
                    logger.warning("TelemetryUploader: SSE respondió %d", resp.status)
                    return
                async for line in resp.content:
                    if not self._running:
                        break
                    decoded = line.decode("utf-8").strip()
                    if decoded.startswith("data:"):
                        data_str = decoded[5:].strip()
                        try:
                            data = json.loads(data_str)
                            self._handle_sse_event(data)
                        except json.JSONDecodeError:
                            pass

    def _handle_sse_event(self, data: dict) -> None:
        """Maneja un evento SSE del servidor (control remoto)."""
        event_type = data.get("type", "")
        logger.info("TelemetryUploader: SSE evento '%s'", event_type)
        # TODO: emitir al EventBus si se necesita control remoto

    # ------------------------------------------------------------------
    # HTTP helper
    # ------------------------------------------------------------------

    async def _post(self, path: str, payload: dict) -> None:
        if not self._config.endpoint:
            return

        url = f"{self._config.endpoint.rstrip('/')}{path}"
        try:
            import aiohttp
        except ImportError:
            await self._post_urllib(url, payload)
            return

        try:
            headers = self._build_headers()
            timeout = aiohttp.ClientTimeout(total=self._config.timeout_s)
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload, headers=headers, timeout=timeout) as resp:
                    if resp.status >= 400:
                        logger.warning("TelemetryUploader: POST %s → HTTP %d", path, resp.status)
                    else:
                        logger.debug("TelemetryUploader: POST %s → %d", path, resp.status)
        except asyncio.TimeoutError:
            logger.warning("TelemetryUploader: timeout en POST %s", path)
        except Exception as e:
            logger.debug("TelemetryUploader: error en POST %s: %s", path, e)

    async def _post_urllib(self, url: str, payload: dict) -> None:
        """Fallback sin aiohttp: urllib en executor para no bloquear."""
        import urllib.request
        import urllib.error

        data = json.dumps(payload).encode("utf-8")
        headers = self._build_headers()
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        req.add_header("Content-Type", "application/json")

        loop = asyncio.get_event_loop()
        try:
            await asyncio.wait_for(
                loop.run_in_executor(None, lambda: urllib.request.urlopen(req, timeout=self._config.timeout_s)),
                timeout=self._config.timeout_s + 1,
            )
            logger.debug("TelemetryUploader: urllib POST %s OK", url)
        except Exception as e:
            logger.debug("TelemetryUploader: urllib error %s: %s", url, e)

    def _build_headers(self) -> dict:
        headers: dict = {"Content-Type": "application/json"}
        if self._config.token:
            headers["Authorization"] = f"Bearer {self._config.token}"
        return headers

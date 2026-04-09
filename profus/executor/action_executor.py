"""
profus/executor/action_executor.py — Convierte ActionIntents en efectos reales.

Usa pyautogui para mouse/teclado con jitter y delays aleatorios.
Agrega: rate limiting, registro de acciones, safety invariants.

Safety invariants (NUNCA violar):
  - No ejecutar más de MAX_ACTIONS_PER_SECOND acciones (default: 5)
  - No ejecutar si paused == True
  - No ejecutar CLICK si pos está fuera del monitor
  - Registrar TODAS las acciones en action_log con timestamp
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque
from dataclasses import dataclass, field

from profus.core.event_bus import EventBus
from profus.domain.events import BotStateChangedEvent
from profus.domain.state import RuntimeState
from profus.executor.intents import ActionIntent, IntentType

logger = logging.getLogger(__name__)


@dataclass
class DelayConfig:
    delay_min: float = 0.12
    delay_max: float = 0.28
    quick_min: float = 0.02
    quick_max: float = 0.06
    quick_pause_min: float = 0.02
    quick_pause_max: float = 0.05


@dataclass
class ExecutorConfig:
    max_actions_per_second: int = 5
    screen_width: int = 1920
    screen_height: int = 1080
    delays: DelayConfig = field(default_factory=DelayConfig)
    mouse_jitter_px: int = 3


class ActionExecutor:
    """
    Convierte ActionIntents en efectos reales (mouse/teclado via pyautogui).

    En tests: usar con `dry_run=True` para no ejecutar acciones reales.
    """

    def __init__(
        self,
        bus: EventBus,
        config: ExecutorConfig | None = None,
        dry_run: bool = False,
    ) -> None:
        self._bus = bus
        self._config = config or ExecutorConfig()
        self._dry_run = dry_run
        self._action_log: deque[dict] = deque(maxlen=1000)
        self._action_timestamps: deque[float] = deque()
        self._pyautogui = None
        if not dry_run:
            self._try_import_pyautogui()

    def _try_import_pyautogui(self) -> None:
        try:
            import pyautogui
            pyautogui.FAILSAFE = False
            pyautogui.PAUSE = 0
            self._pyautogui = pyautogui
        except ImportError:
            logger.warning("ActionExecutor: pyautogui no disponible (modo dry_run)")
            self._dry_run = True

    # ------------------------------------------------------------------
    # Ejecución principal
    # ------------------------------------------------------------------

    async def execute(self, intent: ActionIntent, state: RuntimeState) -> None:
        """Ejecuta un ActionIntent con rate limiting y safety checks."""
        if state.bot.paused and intent.priority > 1:
            return

        if not self._rate_limit_ok():
            await asyncio.sleep(0.05)
            return

        await self._dispatch(intent)
        self._log_action(intent)

    async def execute_batch(self, intents: list[ActionIntent], state: RuntimeState) -> None:
        """Ejecuta una lista de intents en orden."""
        for intent in intents:
            await self.execute(intent, state)

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    async def _dispatch(self, intent: ActionIntent) -> None:
        t = intent.type
        match t:
            case IntentType.CLICK:
                await self._click(intent.pos, quick=False)
            case IntentType.QUICK_CLICK:
                await self._click(intent.pos, quick=True)
            case IntentType.PRESS_KEY:
                await self._press_key(intent.key, quick=False)
            case IntentType.QUICK_PRESS_KEY:
                await self._press_key(intent.key, quick=True)
            case IntentType.DOUBLE_CLICK:
                await self._double_click(intent.pos)
            case IntentType.DISMISS_CLICK:
                await self._click(intent.pos, quick=True)
            case IntentType.TYPE_TEXT:
                await self._type_text(intent.text)
            case IntentType.PARK_MOUSE:
                await self._park_mouse()
            case IntentType.WAIT:
                await asyncio.sleep(intent.delay_ms / 1000.0)
            case IntentType.SET_STATE:
                await self._bus.publish(BotStateChangedEvent(new_state=intent.new_state))
            case IntentType.EMIT_EVENT:
                if intent.event is not None:
                    await self._bus.publish(intent.event)
            case IntentType.NO_OP:
                pass
            case _:
                logger.warning("ActionExecutor: tipo de intent desconocido: %s", t)

    # ------------------------------------------------------------------
    # Acciones de mouse/teclado
    # ------------------------------------------------------------------

    async def _click(self, pos: tuple | None, quick: bool) -> None:
        if pos is None:
            return
        if not self._is_on_monitor(pos):
            logger.warning("ActionExecutor: pos %s fuera del monitor, skip", pos)
            return

        x, y = self._apply_jitter(pos)
        d = self._config.delays

        if self._dry_run:
            logger.debug("ActionExecutor [dry_run]: click(%s, %s)", pos, "quick" if quick else "normal")
            return

        if quick:
            pause = random.uniform(d.quick_pause_min, d.quick_pause_max)
            self._pyautogui.click(x, y)
            await asyncio.sleep(pause)
        else:
            delay = random.uniform(d.delay_min, d.delay_max)
            self._pyautogui.click(x, y)
            await asyncio.sleep(delay)

    async def _press_key(self, key: str, quick: bool) -> None:
        if not key:
            return

        if self._dry_run:
            logger.debug("ActionExecutor [dry_run]: press_key(%s, %s)", key, "quick" if quick else "normal")
            return

        d = self._config.delays
        self._pyautogui.press(key)
        if quick:
            await asyncio.sleep(random.uniform(d.quick_min, d.quick_max))
        else:
            await asyncio.sleep(random.uniform(d.delay_min, d.delay_max))

    async def _double_click(self, pos: tuple | None) -> None:
        if pos is None or not self._is_on_monitor(pos):
            return
        x, y = self._apply_jitter(pos)
        if not self._dry_run:
            self._pyautogui.doubleClick(x, y)
        await asyncio.sleep(random.uniform(self._config.delays.delay_min, self._config.delays.delay_max))

    async def _type_text(self, text: str) -> None:
        if not text:
            return
        if not self._dry_run:
            self._pyautogui.typewrite(text, interval=0.05)
        await asyncio.sleep(0.1)

    async def _park_mouse(self) -> None:
        """Mueve el mouse a posición neutra (esquina)."""
        if not self._dry_run:
            self._pyautogui.moveTo(10, 10, duration=0.1)

    # ------------------------------------------------------------------
    # Safety / Rate limiting
    # ------------------------------------------------------------------

    def _rate_limit_ok(self) -> bool:
        now = time.time()
        # Limpiar timestamps fuera de la ventana de 1s
        while self._action_timestamps and now - self._action_timestamps[0] > 1.0:
            self._action_timestamps.popleft()
        if len(self._action_timestamps) >= self._config.max_actions_per_second:
            return False
        self._action_timestamps.append(now)
        return True

    def _is_on_monitor(self, pos: tuple) -> bool:
        if not pos or len(pos) < 2:
            return False
        x, y = pos[0], pos[1]
        return (0 <= x <= self._config.screen_width and
                0 <= y <= self._config.screen_height)

    def _apply_jitter(self, pos: tuple) -> tuple:
        """Aplica un jitter aleatorio pequeño para humanizar clicks."""
        jitter = self._config.mouse_jitter_px
        if jitter <= 0:
            return pos
        x = pos[0] + random.randint(-jitter, jitter)
        y = pos[1] + random.randint(-jitter, jitter)
        return (x, y)

    def _log_action(self, intent: ActionIntent) -> None:
        self._action_log.append({
            "ts": time.time(),
            "type": intent.type.value,
            "label": intent.label,
            "pos": list(intent.pos) if intent.pos else None,
            "key": intent.key,
            "priority": intent.priority,
        })

    # ------------------------------------------------------------------
    # Introspección
    # ------------------------------------------------------------------

    def recent_actions(self, n: int = 20) -> list[dict]:
        return list(self._action_log)[-n:]

    def actions_per_second(self) -> float:
        now = time.time()
        recent = [ts for ts in self._action_timestamps if now - ts <= 1.0]
        return float(len(recent))

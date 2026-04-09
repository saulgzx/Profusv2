"""
profus/executor/intents.py — ActionIntent: contrato entre coordinadores y ActionExecutor.

Los coordinadores retornan list[ActionIntent].
El ActionExecutor convierte cada ActionIntent en efectos reales (pyautogui).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from profus.domain.events import BotEvent


class IntentType(str, Enum):
    CLICK           = "click"
    QUICK_CLICK     = "quick_click"
    PRESS_KEY       = "press_key"
    QUICK_PRESS_KEY = "quick_press_key"
    DOUBLE_CLICK    = "double_click"
    DISMISS_CLICK   = "dismiss_click"
    TYPE_TEXT       = "type_text"
    PARK_MOUSE      = "park_mouse"
    WAIT            = "wait"
    SET_STATE       = "set_state"
    EMIT_EVENT      = "emit_event"
    NO_OP           = "no_op"


@dataclass(frozen=True)
class ActionIntent:
    """
    Intent de acción producido por un coordinador.
    El ActionExecutor lo convierte en efectos reales.

    priority: 1=crítico (siempre ejecutar), 10=bajo (puede dropear bajo presión)
    label: para logging y debug
    """
    type: IntentType = IntentType.NO_OP
    pos: tuple | None = None          # (x, y) para clicks
    key: str = ""                     # para press_key
    text: str = ""                    # para type_text
    new_state: str = ""               # para SET_STATE
    event: Any = None                 # BotEvent para EMIT_EVENT
    delay_ms: float = 0.0             # espera explícita en ms
    priority: int = 5                 # 1=crítico, 10=bajo
    label: str = ""                   # para logging/debug

    # Factories para los tipos más comunes

    @classmethod
    def click(cls, pos: tuple, label: str = "", priority: int = 5) -> "ActionIntent":
        return cls(type=IntentType.CLICK, pos=pos, label=label, priority=priority)

    @classmethod
    def quick_click(cls, pos: tuple, label: str = "", priority: int = 5) -> "ActionIntent":
        return cls(type=IntentType.QUICK_CLICK, pos=pos, label=label, priority=priority)

    @classmethod
    def press_key(cls, key: str, label: str = "", priority: int = 5) -> "ActionIntent":
        return cls(type=IntentType.PRESS_KEY, key=key, label=label, priority=priority)

    @classmethod
    def quick_key(cls, key: str, label: str = "", priority: int = 5) -> "ActionIntent":
        return cls(type=IntentType.QUICK_PRESS_KEY, key=key, label=label, priority=priority)

    @classmethod
    def wait(cls, delay_ms: float, label: str = "") -> "ActionIntent":
        return cls(type=IntentType.WAIT, delay_ms=delay_ms, label=label, priority=10)

    @classmethod
    def set_state(cls, new_state: str, label: str = "") -> "ActionIntent":
        return cls(type=IntentType.SET_STATE, new_state=new_state, label=label, priority=5)

    @classmethod
    def emit(cls, event: Any, label: str = "", priority: int = 5) -> "ActionIntent":
        return cls(type=IntentType.EMIT_EVENT, event=event, label=label, priority=priority)

    @classmethod
    def noop(cls) -> "ActionIntent":
        return cls(type=IntentType.NO_OP)

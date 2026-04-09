"""Fixtures comunes para todos los tests de Profus v2."""
import pytest

from profus.core.event_bus import EventBus
from profus.domain.state import (
    BotMode,
    BotState,
    CharState,
    CombatState,
    FighterState,
    RuntimeState,
)


@pytest.fixture
def initial_state():
    return RuntimeState.initial()


@pytest.fixture
def combat_state():
    fighters = {
        "99999": FighterState(id="99999", team=1, cell_id=301, alive=True, hp=200)
    }
    return RuntimeState(
        bot=BotState(mode=BotMode.IN_COMBAT, state="in_combat", actor_id="12345"),
        char=CharState(hp=450, hp_max=500, pa=6, pm=3, my_cell=185),
        combat=CombatState(
            in_combat=True,
            is_my_turn=True,
            my_cell=185,
            fighters=fighters,
        ),
    )


@pytest.fixture
def event_bus():
    bus = EventBus()
    yield bus
    bus.clear()

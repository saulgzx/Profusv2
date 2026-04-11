"""Tests para profus/coordinators/teleport.py — TeleportCoordinator."""
import time
import pytest
from dataclasses import replace

from profus.domain.state import BotMode, BotState, MapState, RuntimeState
from profus.executor.intents import ActionIntent, IntentType


def _make_coord(zaap_xy=(800, 600), destinations=None):
    from profus.coordinators.teleport import TeleportCoordinator, TeleportConfig, ZaapDestination
    dests = destinations or [
        ZaapDestination(name="Bonta", map_coords="-32,-56", list_screen_xy=(960, 400)),
        ZaapDestination(name="Astrub", map_coords="5,-17", list_screen_xy=(960, 430)),
    ]
    config = TeleportConfig(
        zaap_screen_xy=zaap_xy,
        destinations=dests,
        utilizar_timeout_s=5.0,
        confirm_timeout_s=5.0,
        map_change_timeout_s=10.0,
    )
    return TeleportCoordinator(config=config)


def _state(bot_state="teleport_start", map_coords="5,-17", flags=None):
    return RuntimeState(
        bot=BotState(mode=BotMode.TELEPORT, state=bot_state),
        map=MapState(coords=map_coords),
        flags=flags or {},
    )


class TestTeleportCoordinatorDecide:
    def test_non_teleport_state_returns_empty(self):
        coord = _make_coord()
        state = _state("scan")
        assert coord.decide(state) == []

    def test_start_emits_flags_and_clicks_zaap(self):
        coord = _make_coord(zaap_xy=(800, 600))
        state = _state("teleport_start", flags={"teleport_return_state": "scan"})
        intents = coord.decide(state)

        types = [i.type for i in intents]
        assert IntentType.EMIT_EVENT in types
        assert IntentType.CLICK in types
        assert IntentType.SET_STATE in types

        set_state = next(i for i in intents if i.type == IntentType.SET_STATE)
        assert set_state.new_state == "teleport_click_use"

    def test_start_no_zaap_xy_skips_click(self):
        coord = _make_coord(zaap_xy=())
        state = _state("teleport_start")
        intents = coord.decide(state)
        clicks = [i for i in intents if i.type == IntentType.CLICK]
        assert len(clicks) == 0
        # Pero sí emite flags y cambia estado
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert set_states[0].new_state == "teleport_click_use"

    def test_start_saves_return_state(self):
        coord = _make_coord()
        state = _state("teleport_start", flags={"teleport_return_state": "scan_mobs"})
        intents = coord.decide(state)
        emits = [i for i in intents if i.type == IntentType.EMIT_EVENT]
        return_emit = next(
            (i for i in emits if i.event.key == "teleport_return_state"), None
        )
        assert return_emit is not None
        assert return_emit.event.value == "scan_mobs"


class TestTeleportClickUse:
    def test_utilizar_found_clicks_and_transitions(self):
        coord = _make_coord()
        state = _state("teleport_click_use", flags={
            "ui_Utilizar_found": True,
            "ui_Utilizar_pos": [640, 400],
            "teleport_start_ts": time.time(),
        })
        intents = coord.decide(state)
        quick_clicks = [i for i in intents if i.type == IntentType.QUICK_CLICK]
        assert len(quick_clicks) == 1
        assert quick_clicks[0].pos == (640, 400)
        set_state = next(i for i in intents if i.type == IntentType.SET_STATE)
        assert set_state.new_state == "teleport_select_dest"

    def test_utilizar_not_found_waits(self):
        coord = _make_coord()
        state = _state("teleport_click_use", flags={
            "ui_Utilizar_found": False,
            "teleport_start_ts": time.time(),
        })
        intents = coord.decide(state)
        waits = [i for i in intents if i.type == IntentType.WAIT]
        assert len(waits) > 0

    def test_utilizar_timeout_aborts(self):
        coord = _make_coord()
        state = _state("teleport_click_use", flags={
            "ui_Utilizar_found": False,
            "teleport_start_ts": time.time() - 10.0,   # 10s > 5s timeout
            "teleport_return_state": "scan",
        })
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert set_states[0].new_state == "scan"


class TestTeleportSelectDest:
    def test_known_dest_clicks_and_transitions(self):
        coord = _make_coord()
        state = _state("teleport_select_dest", flags={
            "teleport_destination": "Bonta",
        })
        intents = coord.decide(state)
        clicks = [i for i in intents if i.type == IntentType.CLICK]
        assert clicks[0].pos == (960, 400)   # list_screen_xy de Bonta
        set_state = next(i for i in intents if i.type == IntentType.SET_STATE)
        assert set_state.new_state == "teleport_confirm"

    def test_saves_target_coords(self):
        coord = _make_coord()
        state = _state("teleport_select_dest", flags={"teleport_destination": "Astrub"})
        intents = coord.decide(state)
        emits = [i for i in intents if i.type == IntentType.EMIT_EVENT]
        coords_emit = next(i for i in emits if i.event.key == "teleport_target_coords")
        assert coords_emit.event.value == "5,-17"

    def test_unknown_dest_aborts(self):
        coord = _make_coord()
        state = _state("teleport_select_dest", flags={
            "teleport_destination": "Inexistente",
            "teleport_return_state": "scan",
        })
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert set_states[0].new_state == "scan"

    def test_dest_from_flags_fallback(self):
        """Si el destino no está en config, se busca en flags['teleport_dest_list']."""
        coord = _make_coord(destinations=[])
        state = _state("teleport_select_dest", flags={
            "teleport_destination": "Custom",
            "teleport_dest_list": [
                {"name": "Custom", "map_coords": "1,1", "list_screen_xy": [700, 500]}
            ],
        })
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert set_states[0].new_state == "teleport_confirm"

    def test_dest_no_list_xy_aborts(self):
        from profus.coordinators.teleport import ZaapDestination
        coord = _make_coord(destinations=[
            ZaapDestination(name="SinPos", map_coords="0,0", list_screen_xy=())
        ])
        state = _state("teleport_select_dest", flags={
            "teleport_destination": "SinPos",
            "teleport_return_state": "scan",
        })
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert set_states[0].new_state == "scan"


class TestTeleportConfirm:
    def test_ok_found_clicks_and_transitions(self):
        coord = _make_coord()
        state = _state("teleport_confirm", flags={
            "ui_OK_found": True,
            "ui_OK_pos": [512, 350],
            "teleport_start_ts": time.time(),
        })
        intents = coord.decide(state)
        clicks = [i for i in intents if i.type == IntentType.QUICK_CLICK]
        assert clicks[0].pos == (512, 350)
        assert clicks[0].priority == 1
        set_state = next(i for i in intents if i.type == IntentType.SET_STATE)
        assert set_state.new_state == "teleport_wait_map"

    def test_ok_not_found_waits(self):
        coord = _make_coord()
        state = _state("teleport_confirm", flags={
            "ui_OK_found": False,
            "teleport_start_ts": time.time(),
        })
        intents = coord.decide(state)
        waits = [i for i in intents if i.type == IntentType.WAIT]
        assert len(waits) > 0

    def test_confirm_timeout_aborts(self):
        coord = _make_coord()
        state = _state("teleport_confirm", flags={
            "ui_OK_found": False,
            "teleport_start_ts": time.time() - 15.0,   # > 5+5s timeout
            "teleport_return_state": "scan",
        })
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert set_states[0].new_state == "scan"


class TestTeleportWaitMap:
    def test_arrived_at_target_returns_to_return_state(self):
        coord = _make_coord()
        state = _state("teleport_wait_map", map_coords="-32,-56", flags={
            "teleport_target_coords": "-32,-56",
            "teleport_return_state": "scan",
            "teleport_confirm_ts": time.time(),
        })
        intents = coord.decide(state)
        set_state = next(i for i in intents if i.type == IntentType.SET_STATE)
        assert set_state.new_state == "scan"

    def test_arrived_clears_destination_flag(self):
        coord = _make_coord()
        state = _state("teleport_wait_map", map_coords="-32,-56", flags={
            "teleport_target_coords": "-32,-56",
            "teleport_return_state": "scan",
            "teleport_confirm_ts": time.time(),
        })
        intents = coord.decide(state)
        emits = [i for i in intents if i.type == IntentType.EMIT_EVENT]
        clear_emit = next(i for i in emits if i.event.key == "teleport_destination")
        assert clear_emit.event.value == ""

    def test_not_arrived_waits(self):
        coord = _make_coord()
        state = _state("teleport_wait_map", map_coords="5,-17", flags={
            "teleport_target_coords": "-32,-56",
            "teleport_confirm_ts": time.time(),
        })
        intents = coord.decide(state)
        waits = [i for i in intents if i.type == IntentType.WAIT]
        assert len(waits) > 0

    def test_map_change_timeout_returns_to_return_state(self):
        coord = _make_coord()
        state = _state("teleport_wait_map", map_coords="5,-17", flags={
            "teleport_target_coords": "-32,-56",
            "teleport_confirm_ts": time.time() - 20.0,   # > 10s timeout
            "teleport_return_state": "scan",
        })
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert set_states[0].new_state == "scan"

    def test_empty_target_coords_waits(self):
        coord = _make_coord()
        state = _state("teleport_wait_map", flags={
            "teleport_target_coords": "",
            "teleport_confirm_ts": time.time(),
        })
        intents = coord.decide(state)
        waits = [i for i in intents if i.type == IntentType.WAIT]
        assert len(waits) > 0

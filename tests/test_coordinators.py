"""Tests para profus/coordinators/ — combat, farming, navigation, safety."""
import asyncio
import time
import pytest
from dataclasses import replace
from unittest.mock import MagicMock

from profus.domain.state import (
    BotMode, BotState, CharState, CombatState, FighterState, RuntimeState,
)
from profus.domain.events import FlagsUpdateEvent
from profus.executor.intents import ActionIntent, IntentType


# ── CombatCoordinator ────────────────────────────────────────────────────────

class TestCombatCoordinator:
    def _make(self, profile=None):
        from profus.coordinators.combat import CombatCoordinator, CombatConfig
        from profus.combat.sadida_v2 import SadidaProfile

        grid = MagicMock()
        grid.cell_to_screen.return_value = (500, 400)
        grid.cell_distance.return_value = 5
        grid.has_line_of_sight.return_value = True

        prof = profile or SadidaProfile()
        return CombatCoordinator(profile=prof, grid=grid, config=CombatConfig(combat_timeout_s=45.0))

    def _combat_state(self, actor_id="12345", pa=6, pm=3, my_cell=185, is_my_turn=True):
        fighters = {"99": FighterState(id="99", team=1, cell_id=301, hp=200, alive=True)}
        return RuntimeState(
            bot=BotState(actor_id=actor_id, mode=BotMode.IN_COMBAT, state="in_combat"),
            char=CharState(pa=pa, pm=pm, hp=450, hp_max=500, my_cell=my_cell),
            combat=CombatState(
                in_combat=True,
                is_my_turn=is_my_turn,
                my_cell=my_cell,
                fighters=fighters,
            ),
        )

    def test_decide_returns_empty_when_not_in_combat(self):
        coord = self._make()
        state = RuntimeState.initial()
        assert coord.decide(state) == []

    def test_decide_returns_empty_when_not_my_turn(self):
        coord = self._make()
        state = self._combat_state(is_my_turn=False)
        assert coord.decide(state) == []

    def test_decide_returns_empty_when_my_cell_none(self):
        """Fix Issue #4."""
        coord = self._make()
        state = self._combat_state(my_cell=None)
        # Cambiar my_cell a None manualmente
        s = replace(state, combat=replace(state.combat, my_cell=None))
        assert coord.decide(s) == []

    def test_decide_returns_empty_after_turn_end_sent(self):
        coord = self._make()
        coord._turn_end_sent = True
        state = self._combat_state()
        assert coord.decide(state) == []

    def test_decide_with_pa_returns_intents(self):
        coord = self._make()
        coord.on_turn_start()
        state = self._combat_state(pa=6)
        intents = coord.decide(state)
        assert len(intents) > 0

    def test_combat_timeout_forces_space(self):
        coord = self._make()
        coord._turn_start_ts = time.time() - 50.0  # 50s > 45s timeout
        state = self._combat_state()
        intents = coord.decide(state)
        assert any(i.key == "space" and i.priority == 1 for i in intents)

    def test_on_turn_start_resets_sent_flag(self):
        coord = self._make()
        coord._turn_end_sent = True
        coord.on_turn_start()
        assert coord._turn_end_sent is False


# ── SadidaProfile ────────────────────────────────────────────────────────────

class TestSadidaProfile:
    def _make_ctx(self, pa=6, mp=3, spell_cooldowns=None, my_cell=185, enemies=None):
        from profus.combat.base import CombatContextV2

        grid = MagicMock()
        grid.cell_to_screen.return_value = (500, 400)
        grid.cell_distance.return_value = 5
        grid.has_line_of_sight.return_value = True

        if enemies is None:
            enemies = [FighterState(id="99", team=1, cell_id=301, hp=200, alive=True)]

        return CombatContextV2(
            my_cell=my_cell,
            self_screen=(500, 400),
            current_pa=pa,
            current_mp=mp,
            hp=450,
            hp_max=500,
            turn_number=1,
            spell_cooldowns=spell_cooldowns or {},
            buff_flags={},
            enemies=enemies,
            allies=[],
            grid=grid,
        )

    def test_pa_zero_pm_zero_returns_only_space(self):
        from profus.combat.sadida_v2 import SadidaProfile
        prof = SadidaProfile()
        ctx = self._make_ctx(pa=0, mp=0)
        intents = prof.decide(ctx)
        assert len(intents) == 1
        assert intents[0].key == "space"

    def test_combo1_ready_no_cooldown(self):
        """Potencia Silvestre disponible → combo 1."""
        from profus.combat.sadida_v2 import SadidaProfile, _SPELL_POTENCIA_SILVESTRE
        prof = SadidaProfile()
        ctx = self._make_ctx(pa=8, spell_cooldowns={str(_SPELL_POTENCIA_SILVESTRE): 0})
        intents = prof.decide(ctx)
        labels = [i.label for i in intents]
        assert any("h1_temblor" in l for l in labels)
        assert any("h2_viento" in l for l in labels)
        assert any("h3_potencia" in l for l in labels)
        assert intents[-1].key == "space"

    def test_combo1_pa5_goes_to_combo2(self):
        """PA=5 < COMBO1_MIN_PA(8) → no se entra al Combo 1 → va a Combo 2 (Zarza).
        _h3_pending no se activa porque el Combo 1 nunca comenzó."""
        from profus.combat.sadida_v2 import SadidaProfile, _SPELL_POTENCIA_SILVESTRE
        prof = SadidaProfile()
        ctx = self._make_ctx(pa=5, spell_cooldowns={str(_SPELL_POTENCIA_SILVESTRE): 0})
        intents = prof.decide(ctx)
        labels = [i.label for i in intents]
        # No entra en Combo 1: no Temblor, no Viento
        assert not any("h1_temblor" in l for l in labels)
        assert not any("h2_viento" in l for l in labels)
        # _h3_pending no se activa
        assert prof._h3_pending is False
        # Termina con space
        assert intents[-1].key == "space"

    def test_h3_pending_retried_next_turn(self):
        """Si _h3_pending=True y PA>=3 → reintenta H3."""
        from profus.combat.sadida_v2 import SadidaProfile
        prof = SadidaProfile()
        prof._h3_pending = True
        ctx = self._make_ctx(pa=3)
        intents = prof.decide(ctx)
        labels = [i.label for i in intents]
        assert any("h3_pending" in l for l in labels)
        assert prof._h3_pending is False
        assert intents[-1].key == "space"

    def test_combo2_with_cooldown(self):
        """Potencia en cooldown → combo 2 (Zarza)."""
        from profus.combat.sadida_v2 import SadidaProfile, _SPELL_POTENCIA_SILVESTRE, _SPELL_ZARZA
        prof = SadidaProfile()
        ctx = self._make_ctx(pa=8, spell_cooldowns={str(_SPELL_POTENCIA_SILVESTRE): 3})
        intents = prof.decide(ctx)
        labels = [i.label for i in intents]
        assert any("zarza" in l for l in labels)
        assert intents[-1].key == "space"

    def test_decide_no_enemies_returns_space(self):
        from profus.combat.sadida_v2 import SadidaProfile
        prof = SadidaProfile()
        ctx = self._make_ctx(pa=6, enemies=[])
        intents = prof.decide(ctx)
        assert intents[-1].key == "space"

    def test_on_fight_end_clears_state(self):
        from profus.combat.sadida_v2 import SadidaProfile
        prof = SadidaProfile()
        prof._h3_pending = True
        prof._zarza_casts_this_turn = 2
        prof.on_fight_end()
        assert prof._h3_pending is False
        assert prof._zarza_casts_this_turn == 0

    def test_zarza_max_2_per_turn(self):
        """Zarza máximo 2 veces por turno."""
        from profus.combat.sadida_v2 import SadidaProfile, _SPELL_POTENCIA_SILVESTRE
        prof = SadidaProfile()
        ctx = self._make_ctx(pa=16, spell_cooldowns={str(_SPELL_POTENCIA_SILVESTRE): 3})
        intents = prof.decide(ctx)
        zarza_intents = [i for i in intents if "zarza" in i.label.lower()]
        assert len(zarza_intents) <= 2


# ── FarmingCoordinator ───────────────────────────────────────────────────────

class TestFarmingCoordinator:
    def _make(self, mode="resource", nodes=None, mobs=None):
        from profus.coordinators.farming import FarmingCoordinator, FarmingConfig, FarmingNavConfig
        from profus.projection.map_entity_tracker import MapEntityTracker, ResourceNode, MobGroup
        from unittest.mock import MagicMock

        tracker = MagicMock(spec=MapEntityTracker)
        tracker.get_available_resources.return_value = nodes or []
        tracker.get_mob_targets.return_value = mobs or []
        tracker.mark_harvested.return_value = None

        config = FarmingConfig(
            mode=mode,
            nav=FarmingNavConfig(enabled=True, empty_scans_before_move=3),
        )
        return FarmingCoordinator(config=config, tracker=tracker), tracker

    def _state(self, bot_state="scan", map_id=673, flags=None):
        return RuntimeState(
            bot=BotState(mode=BotMode.FARMING, state=bot_state),
            map=__import__("profus.domain.state", fromlist=["MapState"]).MapState(map_id=map_id),
            flags=flags or {},
        )

    def test_scan_with_resources_returns_set_state(self):
        from profus.projection.map_entity_tracker import ResourceNode
        coord, tracker = self._make(nodes=[
            ResourceNode("Camp", "Trigo", 100, (320, 450))
        ])
        state = self._state("scan", map_id=673)
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert any(i.new_state == "click_resource" for i in set_states)

    def test_scan_no_resources_increments_empty_count(self):
        coord, _ = self._make(nodes=[])
        state = self._state("scan", map_id=673, flags={"empty_scan_count": 1})
        intents = coord.decide(state)
        emits = [i for i in intents if i.type == IntentType.EMIT_EVENT]
        assert any(i.event.key == "empty_scan_count" for i in emits if hasattr(i.event, "key"))

    def test_scan_empty_threshold_triggers_change_map(self):
        coord, _ = self._make(nodes=[])
        state = self._state("scan", map_id=673, flags={"empty_scan_count": 2})
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert any(i.new_state == "change_map" for i in set_states)

    def test_scan_leveling_mode_goes_to_scan_mobs(self):
        coord, _ = self._make(mode="leveling")
        state = self._state("scan", map_id=673)
        intents = coord.decide(state)
        set_states = [i for i in intents if i.type == IntentType.SET_STATE]
        assert any(i.new_state == "scan_mobs" for i in set_states)

    def test_scan_map_id_minus1_returns_wait(self):
        coord, _ = self._make()
        state = self._state("scan", map_id=-1)
        intents = coord.decide(state)
        waits = [i for i in intents if i.type == IntentType.WAIT]
        assert len(waits) > 0

    def test_wait_segar_found_clicks_segar(self):
        coord, _ = self._make()
        state = self._state("wait_first_segar", flags={
            "ui_Segar_found": True,
            "ui_Segar_pos": [320, 450],
        })
        intents = coord.decide(state)
        clicks = [i for i in intents if i.type == IntentType.QUICK_CLICK]
        assert len(clicks) > 0

    def test_click_mob_with_atacar(self):
        from profus.projection.map_entity_tracker import MobGroup
        coord, _ = self._make(mode="leveling")
        state = self._state("click_mob", flags={
            "mob_targets": [{"actor_id": "m1", "screen_xy": [200, 300], "mob_signature": "207", "total_monsters": 2}],
            "ui_Atacar_found": True,
            "ui_Atacar_pos": [250, 350],
        })
        intents = coord.decide(state)
        clicks = [i for i in intents if i.type in (IntentType.CLICK, IntentType.QUICK_CLICK)]
        assert len(clicks) >= 2  # click mob + click Atacar


# ── SafetyCoordinator ────────────────────────────────────────────────────────

class TestSafetyCoordinator:
    def _make(self):
        from profus.coordinators.safety import SafetyCoordinator, SafetyConfig
        return SafetyCoordinator(config=SafetyConfig(nav_timeout_s=30.0, combat_timeout_s=45.0))

    def test_ok_popup_returns_click_priority_1(self):
        coord = self._make()
        state = RuntimeState(flags={"ui_OK_found": True, "ui_OK_pos": [500, 400]})
        intents = coord.decide(state)
        assert len(intents) == 1
        assert intents[0].priority == 1
        assert intents[0].type == IntentType.QUICK_CLICK

    def test_no_issues_returns_empty(self):
        coord = self._make()
        state = RuntimeState.initial()
        intents = coord.decide(state)
        assert intents == []

    def test_combat_timeout_forces_space(self):
        coord = self._make()
        state = RuntimeState(
            bot=BotState(mode=BotMode.IN_COMBAT),
            char=CharState(hp=450, hp_max=500),
            combat=CombatState(in_combat=True, is_my_turn=True),
            flags={"turn_start_ts": time.time() - 50.0},  # 50s > 45s
        )
        intents = coord.decide(state)
        assert any(i.key == "space" and i.priority == 1 for i in intents)

    def test_stuck_recovery_emits_flags_update(self):
        coord = self._make()
        state = RuntimeState(
            bot=BotState(mode=BotMode.NAVIGATING, state="change_map"),
            flags={"nav": {"last_map_change_ts": time.time() - 35.0, "last_direction": "right"}},
        )
        intents = coord.decide(state)
        emits = [i for i in intents if i.type == IntentType.EMIT_EVENT]
        assert len(emits) > 0

    def test_banking_mode_skips_checks(self):
        coord = self._make()
        state = RuntimeState(
            bot=BotState(mode=BotMode.BANKING, state="unloading_start"),
        )
        intents = coord.decide(state)
        # No debe hacer recovery durante banking
        assert not any(i.label.startswith("safety.stuck") for i in intents)


# ── ActionExecutor ───────────────────────────────────────────────────────────

class TestActionExecutor:
    def _make(self):
        from profus.executor.action_executor import ActionExecutor, ExecutorConfig
        from profus.core.event_bus import EventBus
        bus = EventBus()
        return ActionExecutor(bus=bus, config=ExecutorConfig(), dry_run=True), bus

    async def test_click_in_dry_run(self):
        executor, _ = self._make()
        state = RuntimeState.initial()
        intent = ActionIntent.click((500, 400), label="test")
        await executor.execute(intent, state)
        log = executor.recent_actions(1)
        assert len(log) == 1
        assert log[0]["type"] == "click"

    async def test_paused_skips_non_critical(self):
        executor, _ = self._make()
        state = replace(RuntimeState.initial(),
                       bot=BotState(paused=True))
        intent = ActionIntent.click((500, 400), priority=5)
        await executor.execute(intent, state)
        assert len(executor.recent_actions(1)) == 0

    async def test_paused_allows_priority_1(self):
        executor, _ = self._make()
        state = replace(RuntimeState.initial(),
                       bot=BotState(paused=True))
        intent = ActionIntent(type=IntentType.QUICK_PRESS_KEY, key="space", priority=1)
        await executor.execute(intent, state)
        assert len(executor.recent_actions(1)) == 1

    async def test_set_state_publishes_event(self):
        executor, bus = self._make()
        received = []

        async def handler(event):
            received.append(event)

        bus.subscribe("bot.state_changed", handler)
        state = RuntimeState.initial()
        intent = ActionIntent.set_state("in_combat")
        await executor.execute(intent, state)
        assert len(received) == 1
        assert received[0].new_state == "in_combat"

    def test_is_on_monitor_valid(self):
        executor, _ = self._make()
        assert executor._is_on_monitor((500, 400)) is True
        assert executor._is_on_monitor((0, 0)) is True
        assert executor._is_on_monitor((1920, 1080)) is True

    def test_is_on_monitor_invalid(self):
        executor, _ = self._make()
        assert executor._is_on_monitor((-1, 0)) is False
        assert executor._is_on_monitor((2000, 0)) is False
        assert executor._is_on_monitor(()) is False

    async def test_rate_limiting(self):
        from profus.executor.action_executor import ActionExecutor, ExecutorConfig
        from profus.core.event_bus import EventBus
        bus = EventBus()
        executor = ActionExecutor(bus=bus, config=ExecutorConfig(max_actions_per_second=3), dry_run=True)
        state = RuntimeState.initial()

        # Ejecutar 5 acciones rápidas
        for _ in range(5):
            await executor.execute(ActionIntent.noop(), state)

        # Rate limiter debe haber bloqueado algunas
        # (No todas pasan porque rate limit es 3/s)
        log = executor.recent_actions(10)
        assert len(log) <= 3

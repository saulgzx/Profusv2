"""Tests para profus/core/event_bus.py"""
import asyncio
import pytest

from profus.core.event_bus import EventBus
from profus.domain.events import (
    BotEvent,
    TurnStartEvent,
    TurnEndEvent,
    MapLoadedEvent,
)


@pytest.fixture
def bus():
    return EventBus()


class TestSubscribePublish:
    async def test_publish_reaches_subscriber(self, bus):
        received = []

        async def handler(event):
            received.append(event)

        bus.subscribe("combat.turn_start", handler)
        event = TurnStartEvent(actor_id="123")
        await bus.publish(event)

        assert len(received) == 1
        assert received[0] is event

    async def test_unsubscribed_does_not_receive(self, bus):
        received = []

        async def handler(event):
            received.append(event)

        bus.subscribe("combat.turn_start", handler)
        bus.unsubscribe("combat.turn_start", handler)
        await bus.publish(TurnStartEvent(actor_id="123"))

        assert len(received) == 0

    async def test_multiple_subscribers_all_receive(self, bus):
        received_a = []
        received_b = []

        async def handler_a(event): received_a.append(event)
        async def handler_b(event): received_b.append(event)

        bus.subscribe("combat.turn_start", handler_a)
        bus.subscribe("combat.turn_start", handler_b)
        await bus.publish(TurnStartEvent(actor_id="123"))

        assert len(received_a) == 1
        assert len(received_b) == 1

    async def test_subscribe_same_handler_twice_only_once(self, bus):
        received = []

        async def handler(event): received.append(event)

        bus.subscribe("combat.turn_start", handler)
        bus.subscribe("combat.turn_start", handler)
        await bus.publish(TurnStartEvent(actor_id="123"))

        assert len(received) == 1

    async def test_different_type_not_received(self, bus):
        received = []

        async def handler(event): received.append(event)

        bus.subscribe("combat.turn_start", handler)
        await bus.publish(TurnEndEvent(actor_id="123"))

        assert len(received) == 0


class TestSubscribeAll:
    async def test_subscribe_all_receives_all_types(self, bus):
        received = []

        async def handler(event): received.append(event)

        bus.subscribe_all(handler)
        await bus.publish(TurnStartEvent(actor_id="123"))
        await bus.publish(MapLoadedEvent(map_id=673))
        await bus.publish(TurnEndEvent(actor_id="123"))

        assert len(received) == 3

    async def test_unsubscribe_all_stops_delivery(self, bus):
        received = []

        async def handler(event): received.append(event)

        bus.subscribe_all(handler)
        bus.unsubscribe_all(handler)
        await bus.publish(TurnStartEvent(actor_id="123"))

        assert len(received) == 0

    async def test_type_handler_and_all_handler_both_fire(self, bus):
        type_received = []
        all_received = []

        async def type_handler(event): type_received.append(event)
        async def all_handler(event): all_received.append(event)

        bus.subscribe("combat.turn_start", type_handler)
        bus.subscribe_all(all_handler)
        await bus.publish(TurnStartEvent(actor_id="123"))

        assert len(type_received) == 1
        assert len(all_received) == 1


class TestOrdering:
    async def test_events_delivered_in_order(self, bus):
        received = []

        async def handler(event): received.append(event.actor_id)

        bus.subscribe("combat.turn_start", handler)
        for i in range(5):
            await bus.publish(TurnStartEvent(actor_id=str(i)))

        assert received == ["0", "1", "2", "3", "4"]


class TestErrorHandling:
    async def test_failing_handler_does_not_stop_others(self, bus):
        received = []

        async def bad_handler(event):
            raise RuntimeError("intentional failure")

        async def good_handler(event):
            received.append(event)

        bus.subscribe("combat.turn_start", bad_handler)
        bus.subscribe("combat.turn_start", good_handler)
        await bus.publish(TurnStartEvent(actor_id="123"))

        # El good_handler debe recibir el evento a pesar del error en bad_handler
        assert len(received) == 1


class TestIntrospection:
    def test_subscriber_count(self, bus):
        async def h(e): pass
        assert bus.subscriber_count("combat.turn_start") == 0
        bus.subscribe("combat.turn_start", h)
        assert bus.subscriber_count("combat.turn_start") == 1

    def test_global_subscriber_count(self, bus):
        async def h(e): pass
        assert bus.global_subscriber_count() == 0
        bus.subscribe_all(h)
        assert bus.global_subscriber_count() == 1

    def test_clear(self, bus):
        async def h(e): pass
        bus.subscribe("combat.turn_start", h)
        bus.subscribe_all(h)
        bus.clear()
        assert bus.subscriber_count("combat.turn_start") == 0
        assert bus.global_subscriber_count() == 0

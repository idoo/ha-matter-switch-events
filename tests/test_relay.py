"""The relay reports every press of a multi-press switch while the gesture runs."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from conftest import WHEEL_NODE, FakeClient


def capture(hass: HomeAssistant) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    hass.bus.async_listen("matter_switch_event", lambda e: seen.append(dict(e.data)))
    return seen


async def test_turn_reports_every_new_notch_while_it_turns(hass, client: FakeClient, wheel_device: str, freezer) -> None:
    assert await async_setup_component(hass, "matter_switch_events", {"matter_switch_events": None})
    seen = capture(hass)
    client.turn(1, 8, 14)  # 14 notches: more than the core event entity's 8
    await hass.async_block_till_done()
    assert [(e["type"], e["count"], e["delta"]) for e in seen] == [
        ("initial_press", None, 1),
        ("multi_press_ongoing", 8, 7),
        ("short_release", None, 0),
        ("initial_press", None, 1),  # the second batch: its press is in the next count
        ("multi_press_ongoing", 14, 5),
        ("short_release", None, 0),
        ("multi_press_complete", 14, 0),
    ]
    assert {(e["device_id"], e["node_id"], e["endpoint_id"]) for e in seen} == {(wheel_device, WHEEL_NODE, 1)}
    # A lost InitialPress: the running count still adds up to the gesture's total.
    seen.clear()
    client.switch(2, 5, {"currentNumberOfPressesCounted": 3})
    client.switch(2, 6, {"totalNumberOfPressesCounted": 5})
    await hass.async_block_till_done()
    assert [e["delta"] for e in seen] == [3, 2]
    # A lost complete: the next turn, seconds later, starts from zero again.
    seen.clear()
    client.switch(1, 1, {})
    client.switch(1, 5, {"currentNumberOfPressesCounted": 4})
    freezer.tick(timedelta(seconds=3))
    client.switch(1, 1, {})
    client.switch(1, 5, {"currentNumberOfPressesCounted": 3})
    await hass.async_block_till_done()
    assert [e["delta"] for e in seen] == [1, 3, 1, 2]


async def test_relay_moves_to_the_new_client_after_a_matter_reload(hass, client: FakeClient, matter_entry) -> None:
    assert await async_setup_component(hass, "matter_switch_events", {"matter_switch_events": None})
    seen = capture(hass)
    new = FakeClient()
    matter_entry.runtime_data.adapter.matter_client = new
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert client.subscribers == [] and len(new.subscribers) == 1
    new.turn(1)
    await hass.async_block_till_done()
    assert [e["delta"] for e in seen] == [1, 0, 0]
    assert seen[0]["device_id"] is None  # no registry device for it: still reported

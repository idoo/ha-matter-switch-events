"""Tests: the Matter switch event relay, in a real hass.

The Matter integration is not set up: a loaded `matter` config entry carries a fake client
(the only thing the relay reads), and `matter_server.common.models.EventType` is stubbed
because the test venv has no python-matter-server.
"""

from __future__ import annotations

import enum
import sys
import types
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

FABRIC = 0xA659002EF551E92B
WHEEL_NODE = 14


class _EventType(enum.Enum):
    NODE_EVENT = "node_event"


_models = types.ModuleType("matter_server.common.models")
_models.EventType = _EventType
for name in ("matter_server", "matter_server.common"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules.setdefault("matter_server.common.models", _models)


# Before HA's loader: makes `custom_components` this repo's custom_components.
import custom_components.matter_switch_events  # noqa: E402,F401


@pytest.fixture(autouse=True)
def expected_lingering_timers() -> bool:
    """The registries' delayed store writes may still be scheduled when hass stops."""
    return True


class FakeClient:
    """The part of MatterClient the relay uses."""

    def __init__(self) -> None:
        self.server_info = types.SimpleNamespace(compressed_fabric_id=FABRIC)
        self.subscribers: list[Any] = []

    def subscribe_events(self, callback: Any, event_filter: Any = None) -> Any:
        assert event_filter is _EventType.NODE_EVENT
        self.subscribers.append(callback)
        return lambda: self.subscribers.remove(callback)

    def switch(self, endpoint: int, event_id: int, data: dict[str, Any] | None = None, node: int = WHEEL_NODE) -> None:
        ev = types.SimpleNamespace(
            node_id=node, endpoint_id=endpoint, cluster_id=0x003B, event_id=event_id, data=data
        )
        for cb in list(self.subscribers):
            cb(_EventType.NODE_EVENT, ev)

    def turn(self, endpoint: int, *running: int) -> None:
        """One gesture as the BILRESA sends it (live 2026-12-07): per batch InitialPress, then the
        running count (MultiPressOngoing, from 2 notches), ShortRelease; MultiPressComplete at the end."""
        for n in running or (1,):
            self.switch(endpoint, 1, {"newPosition": 1})
            if n > 1:
                self.switch(endpoint, 5, {"newPosition": 1, "currentNumberOfPressesCounted": n})
            self.switch(endpoint, 3, {"previousPosition": 1})
        self.switch(endpoint, 6, {"previousPosition": 1, "totalNumberOfPressesCounted": (running or (1,))[-1]})


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    return


@pytest.fixture
def client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def matter_entry(hass: HomeAssistant, client: FakeClient) -> Any:
    entry = MockConfigEntry(domain="matter", title="Matter")
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    entry.runtime_data = types.SimpleNamespace(adapter=types.SimpleNamespace(matter_client=client))
    yield entry
    # Not loaded again, so stopping hass does not unload (import) the real Matter integration.
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


@pytest.fixture
def wheel_device(hass: HomeAssistant, matter_entry: MockConfigEntry) -> str:
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=matter_entry.entry_id,
        identifiers={("matter", f"deviceid_{FABRIC:016X}-{WHEEL_NODE:016X}-MatterNodeDevice")},
        name="Wheel",
    )
    return dev.id

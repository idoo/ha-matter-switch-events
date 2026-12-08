"""Every Matter Switch event as a `matter_switch_event` on the HA bus, while it happens.

The core Matter event entity reports a multi-press switch only at MultiPressComplete, after the
gesture ends, and drops a complete with more presses than 8 (homeassistant/components/matter/
event.py; home-assistant/core#159035, #191303). The IKEA BILRESA wheel is such a switch: one
notch is one press, up to 18 per gesture. While it turns it sends batches about every 0.3-0.5 s:
InitialPress (one per batch, not per notch), MultiPressOngoing with the running count of the
gesture, ShortRelease; MultiPressComplete after it stops (seen 2026-12-07: initial, ongoing 8,
initial, ongoing 18, complete 18). This component listens to the core Matter integration's own
client (no second connection) and fires, per Switch cluster event:

    device_id, node_id, endpoint_id, type, count, delta

type: initial_press, long_press, short_release, long_release, multi_press_ongoing,
multi_press_complete, switch_latched. count: the press count the event carries (ongoing: so far,
complete: total), else none. delta: presses not reported before in this gesture, so the delta
sum of one gesture is its total: initial_press is one press (the next running count includes
it), ongoing/complete report what their count adds. A gesture with no event for GESTURE_GAP is
over even if its complete was lost.

Configuration: `matter_switch_events:` (no options). It attaches once HA has started and checks
every 30 s that it is on the Matter integration's current client (the entry reloads replace it).
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

DOMAIN = "matter_switch_events"
EVENT = "matter_switch_event"
SWITCH_CLUSTER = 0x003B
# Switch cluster event ids (Matter 1.3, 1.13.6).
NAMES = {
    0: "switch_latched",
    1: "initial_press",
    2: "long_press",
    3: "short_release",
    4: "long_release",
    5: "multi_press_ongoing",
    6: "multi_press_complete",
}
CHECK_EVERY = timedelta(seconds=30)
# The wheel reports every 0.3-0.5 s while it turns and completes ~0.3 s after it stops.
GESTURE_GAP = timedelta(seconds=2)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    relay = Relay(hass)

    @callback
    def attach(_: Any = None) -> None:
        relay.attach()

    if hass.state is CoreState.running:
        attach()
    else:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, attach)
    stop_checks = async_track_time_interval(hass, attach, CHECK_EVERY)

    @callback
    def stop(_: Any) -> None:
        stop_checks()
        if relay.unsub is not None:
            relay.unsub()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop)
    return True


class Relay:
    """Holds the subscription on the Matter client and the open gestures."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.client: Any = None
        self.entry_id: str | None = None
        self.unsub: Any = None
        self.devices: dict[int, str | None] = {}
        # (node, endpoint) -> (presses already reported in the open gesture, time of its last event)
        self.counted: dict[tuple[int, int], tuple[int, datetime]] = {}

    @callback
    def attach(self) -> None:
        entries = self.hass.config_entries.async_loaded_entries("matter")
        client = entries[0].runtime_data.adapter.matter_client if entries else None
        self.entry_id = entries[0].entry_id if entries else None
        if client is self.client:
            return
        if self.unsub is not None:
            self.unsub()
            self.unsub = None
        self.client = client
        self.devices.clear()
        self.counted.clear()
        if client is None:
            return
        from matter_server.common.models import EventType  # noqa: PLC0415  (with the matter integration)

        self.unsub = client.subscribe_events(callback=self.on_event, event_filter=EventType.NODE_EVENT)
        _LOGGER.debug("Listening to Matter switch events")

    def device_id(self, node_id: int) -> str | None:
        if node_id not in self.devices:
            fabric = self.client.server_info.compressed_fabric_id
            ident = ("matter", f"deviceid_{fabric:016X}-{node_id:016X}-MatterNodeDevice")
            dev = dr.async_get(self.hass).async_get_device_by_identifier(ident, self.entry_id)
            self.devices[node_id] = dev.id if dev else None
        return self.devices[node_id]

    @callback
    def on_event(self, _event: Any, data: Any) -> None:
        if data.cluster_id != SWITCH_CLUSTER or data.event_id not in NAMES:
            return
        kind = NAMES[data.event_id]
        fields = data.data or {}
        key = (data.node_id, data.endpoint_id)
        now = dt_util.utcnow()
        done, last = self.counted.get(key, (0, now))
        if now - last > GESTURE_GAP:
            done = 0
        count = None
        delta = 0
        if kind == "initial_press":
            delta = 1
            self.counted[key] = (done + 1, now)
        elif kind in ("multi_press_ongoing", "multi_press_complete"):
            name = "currentNumberOfPressesCounted" if kind == "multi_press_ongoing" else "totalNumberOfPressesCounted"
            count = int(fields.get(name, 1))
            delta = max(count - done, 0)
            if kind == "multi_press_complete":
                self.counted.pop(key, None)
            else:
                self.counted[key] = (max(done, count), now)
        elif key in self.counted:
            self.counted[key] = (done, now)
        self.hass.bus.async_fire(
            EVENT,
            {
                "device_id": self.device_id(data.node_id),
                "node_id": data.node_id,
                "endpoint_id": data.endpoint_id,
                "type": kind,
                "count": count,
                "delta": delta,
            },
        )

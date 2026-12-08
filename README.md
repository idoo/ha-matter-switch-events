# Matter switch events

A small Home Assistant custom component. It sends every event of a Matter switch to the HA event bus as `matter_switch_event`, while the gesture runs.

The built-in Matter event entity has two problems with multi-press switches:

- It reports a gesture only at `MultiPressComplete`, after you stop.
- It drops a gesture with more than 8 presses ([#159035](https://github.com/home-assistant/core/issues/159035), [#191303](https://github.com/home-assistant/core/issues/191303)).

The IKEA BILRESA scroll wheel counts each notch as a press, up to 18 per turn. With the built-in entity a light reacts only after the turn ends, and a long turn does nothing. With this component it reacts on every batch of notches, about every 0.3-0.5 s.

It uses the Matter integration's own client. No second connection to the Matter server, no extra requirements.

## Install

HACS: add this repository as a custom repository (type Integration), install, restart. Or copy `custom_components/matter_switch_events` to your `/config/custom_components`.

Then add to `configuration.yaml` and restart:

```yaml
matter_switch_events:
```

## Event

| Field | Value |
|---|---|
| `device_id` | HA device id of the Matter node (none if it is not in the registry) |
| `node_id`, `endpoint_id` | Matter node and endpoint |
| `type` | `initial_press`, `long_press`, `short_release`, `long_release`, `multi_press_ongoing`, `multi_press_complete`, `switch_latched` |
| `count` | presses so far (`multi_press_ongoing`) or total (`multi_press_complete`), else none |
| `delta` | presses not reported before in this gesture |

The sum of `delta` over one gesture is its total press count. Use `delta` and ignore events where it is 0.

To see which endpoint is which button or wheel direction, listen to `matter_switch_event` in Developer tools > Events and press it.

## Example: dim a light with the wheel

```yaml
automation:
  - alias: Wheel dims the light
    mode: queued
    max: 50
    triggers:
      - trigger: event
        event_type: matter_switch_event
        event_data:
          device_id: YOUR_WHEEL_DEVICE_ID
    conditions:
      - condition: template
        value_template: "{{ trigger.event.data.delta > 0 and trigger.event.data.endpoint_id in [1, 2] }}"
    actions:
      - action: light.turn_on
        target:
          entity_id: light.kitchen
        data:
          brightness_step_pct: >-
            {{ (10 if trigger.event.data.endpoint_id == 1 else -10) * trigger.event.data.delta }}
```

Check the endpoint numbers of your wheel first: they differ per device.

## Tests

```sh
uv run --frozen pytest
```

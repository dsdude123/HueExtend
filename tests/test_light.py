"""Tests for the Festavia light and select entities."""

from __future__ import annotations

import asyncio

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_EFFECT, ATTR_XY_COLOR
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from custom_components.hueextend.api import HueApiError
from custom_components.hueextend.const import CONF_APP_KEY, DOMAIN

from .conftest import LIGHT_ID, ROOM_ID, ZIGBEE_ID, FakeBridge

ENTITIES = [f"light.porch_string_color_{i}" for i in range(1, 6)]
SELECT = "select.porch_string_color_style"


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="001788fffe000000",
        data={CONF_HOST: "1.2.3.4", CONF_APP_KEY: "key"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_five_entities_created(hass: HomeAssistant, fake_bridge: FakeBridge) -> None:
    """One entity per color point, only for the Festavia."""
    await _setup(hass)
    states = [hass.states.get(e) for e in ENTITIES]
    assert all(s is not None for s in states)
    assert len(hass.states.async_entity_ids("light")) == 5
    assert all(s.state == STATE_ON for s in states)
    assert all(s.attributes[ATTR_BRIGHTNESS] == 128 for s in states)
    assert states[0].attributes[ATTR_XY_COLOR] == (0.675, 0.322)
    assert states[2].attributes[ATTR_XY_COLOR] == (0.167, 0.04)
    assert states[0].attributes["effect_list"] == ["off", "Sparkle", "Candle", "Prism", "Dynamic palette"]
    assert states[0].attributes[ATTR_EFFECT] == "off"
    assert hass.states.get(SELECT).state == "Blended"


async def test_color_change_sends_combined_payload(
    hass: HomeAssistant, fake_bridge: FakeBridge
) -> None:
    """Changing one color sends all five, plus shared brightness and effect."""
    await _setup(hass)
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[1], ATTR_XY_COLOR: (0.2, 0.6)},
        blocking=True,
    )
    fake_bridge.put_light.assert_awaited_once()
    light_id, payload = fake_bridge.put_light.call_args.args
    assert light_id == LIGHT_ID
    assert payload["on"] == {"on": True}
    assert payload["dimming"] == {"brightness": 50.0}
    assert payload["effects_v2"] == {"action": {"effect": "no_effect"}}
    assert payload["gradient"]["mode"] == "interpolated_palette"
    points = [p["color"]["xy"] for p in payload["gradient"]["points"]]
    assert points == [
        {"x": 0.675, "y": 0.322},
        {"x": 0.2, "y": 0.6},
        {"x": 0.167, "y": 0.04},
        {"x": 0.45, "y": 0.41},
        {"x": 0.3, "y": 0.3},
    ]
    # Only this entity's color changed.
    assert hass.states.get(ENTITIES[0]).attributes[ATTR_XY_COLOR] == (0.675, 0.322)
    assert hass.states.get(ENTITIES[1]).attributes[ATTR_XY_COLOR] == (0.2, 0.6)


async def test_brightness_and_effect_are_shared(
    hass: HomeAssistant, fake_bridge: FakeBridge
) -> None:
    """Brightness and effect set on one entity show on all five."""
    await _setup(hass)
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[4], ATTR_BRIGHTNESS: 255, ATTR_EFFECT: "Sparkle"},
        blocking=True,
    )
    payload = fake_bridge.put_light.call_args.args[1]
    assert payload["dimming"] == {"brightness": 100.0}
    # The effect runs in the color of the entity it was started from.
    assert payload["effects_v2"] == {
        "action": {
            "effect": "sparkle",
            "parameters": {"color": {"xy": {"x": 0.3, "y": 0.3}}},
        }
    }
    assert "gradient" not in payload
    for entity_id in ENTITIES:
        state = hass.states.get(entity_id)
        assert state.attributes[ATTR_BRIGHTNESS] == 255
        assert state.attributes[ATTR_EFFECT] == "Sparkle"


async def test_effect_uses_set_color_and_restores_palette(
    hass: HomeAssistant, fake_bridge: FakeBridge
) -> None:
    """Effects run in the user's color, and the palette comes back after."""
    await _setup(hass)
    # Start an effect from the third entity with a new color.
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[2], ATTR_EFFECT: "Candle", ATTR_XY_COLOR: (0.5, 0.4)},
        blocking=True,
    )
    payload = fake_bridge.put_light.call_args.args[1]
    assert payload["effects_v2"]["action"] == {
        "effect": "candle",
        "parameters": {"color": {"xy": {"x": 0.5, "y": 0.4}}},
    }
    assert "gradient" not in payload

    # While the effect runs the bridge reports the effect's own colors.
    # They must not replace the user's palette.
    fake_bridge.events.put_nowait(
        [
            {
                "type": "update",
                "data": [
                    {
                        "id": LIGHT_ID,
                        "type": "light",
                        "gradient": {"points": [{"color": {"xy": {"x": 0.6, "y": 0.38}}}]},
                        "effects_v2": {"status": {"effect": "candle"}},
                    }
                ],
            }
        ]
    )
    await hass.async_block_till_done()
    assert hass.states.get(ENTITIES[0]).attributes[ATTR_XY_COLOR] == (0.675, 0.322)

    # Changing a color while the effect runs recolors the effect.
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[0], ATTR_XY_COLOR: (0.7, 0.3)},
        blocking=True,
    )
    payload = fake_bridge.put_light.call_args.args[1]
    assert payload["effects_v2"]["action"]["parameters"] == {
        "color": {"xy": {"x": 0.7, "y": 0.3}}
    }

    # Brightness changes keep the effect color.
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[4], ATTR_BRIGHTNESS: 255},
        blocking=True,
    )
    payload = fake_bridge.put_light.call_args.args[1]
    assert payload["effects_v2"]["action"]["parameters"] == {
        "color": {"xy": {"x": 0.7, "y": 0.3}}
    }

    # Turning the effect off sends the full palette again.
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[1], ATTR_EFFECT: "off"},
        blocking=True,
    )
    payload = fake_bridge.put_light.call_args.args[1]
    assert payload["effects_v2"] == {"action": {"effect": "no_effect"}}
    points = [p["color"]["xy"] for p in payload["gradient"]["points"]]
    assert points == [
        {"x": 0.7, "y": 0.3},
        {"x": 0.409, "y": 0.518},
        {"x": 0.5, "y": 0.4},
        {"x": 0.45, "y": 0.41},
        {"x": 0.3, "y": 0.3},
    ]


async def test_dynamic_palette_plays_all_five_colors(
    hass: HomeAssistant, fake_bridge: FakeBridge
) -> None:
    """Dynamic palette writes the five colors to a scene and recalls it."""
    await _setup(hass)
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[0], ATTR_EFFECT: "Dynamic palette"},
        blocking=True,
    )
    fake_bridge.put_light.assert_not_awaited()
    scene = fake_bridge.create_scene.call_args.args[0]
    assert scene["metadata"] == {"name": "HueExtend Porch string"}
    assert scene["group"] == {"rid": ROOM_ID, "rtype": "room"}
    assert scene["speed"] == 0.5
    assert [a["target"] for a in scene["actions"]] == [{"rid": LIGHT_ID, "rtype": "light"}]
    palette = [c["color"]["xy"]["x"] for c in scene["palette"]["color"]]
    assert palette == [0.675, 0.409, 0.167, 0.45, 0.3]
    assert scene["palette"]["color"][0]["dimming"] == {"brightness": 50.0}
    fake_bridge.put_scene.assert_awaited_once_with(
        "scene-1", {"recall": {"action": "dynamic_palette"}}
    )

    # While it plays, the bridge reports no_effect and changing colors.
    # Neither may end the effect or replace the user's colors.
    fake_bridge.events.put_nowait(
        [
            {
                "type": "update",
                "data": [
                    {
                        "id": LIGHT_ID,
                        "type": "light",
                        "gradient": {"points": [{"color": {"xy": {"x": 0.1, "y": 0.1}}}]},
                        "effects_v2": {"status": {"effect": "no_effect"}},
                    }
                ],
            }
        ]
    )
    await hass.async_block_till_done()
    assert hass.states.get(ENTITIES[0]).attributes[ATTR_EFFECT] == "Dynamic palette"
    assert hass.states.get(ENTITIES[0]).attributes[ATTR_XY_COLOR] == (0.675, 0.322)

    # Changing a color updates the existing scene and plays it again.
    fake_bridge.put_scene.reset_mock()
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[1], ATTR_XY_COLOR: (0.2, 0.6)},
        blocking=True,
    )
    fake_bridge.create_scene.assert_awaited_once()
    update, recall = (c.args for c in fake_bridge.put_scene.call_args_list)
    assert update[0] == "scene-1"
    assert set(update[1]) == {"actions", "palette", "speed"}
    assert update[1]["palette"]["color"][1]["color"]["xy"] == {"x": 0.2, "y": 0.6}
    assert recall == ("scene-1", {"recall": {"action": "dynamic_palette"}})

    # Turning the effect off sends the plain gradient, which ends the scene.
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[0], ATTR_EFFECT: "off"},
        blocking=True,
    )
    payload = fake_bridge.put_light.call_args.args[1]
    assert payload["effects_v2"] == {"action": {"effect": "no_effect"}}
    assert len(payload["gradient"]["points"]) == 5


async def test_dynamic_palette_reuses_and_recreates_scene(
    hass: HomeAssistant, fake_bridge: FakeBridge
) -> None:
    """An existing HueExtend scene is reused, and recreated if it is gone."""
    fake_bridge.resources["scene"] = [
        {
            "id": "old-scene",
            "metadata": {"name": "HueExtend Porch string"},
            "actions": [{"target": {"rid": LIGHT_ID, "rtype": "light"}}],
        }
    ]
    fake_bridge.put_scene.side_effect = [HueApiError("not found"), None]
    await _setup(hass)
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: ENTITIES[0], ATTR_EFFECT: "Dynamic palette"},
        blocking=True,
    )
    assert fake_bridge.put_scene.call_args_list[0].args[0] == "old-scene"
    fake_bridge.create_scene.assert_awaited_once()
    assert fake_bridge.put_scene.call_args.args == (
        "scene-1",
        {"recall": {"action": "dynamic_palette"}},
    )


async def test_no_dynamic_palette_without_room(
    hass: HomeAssistant, fake_bridge: FakeBridge
) -> None:
    """A Festavia outside any room or zone has no Dynamic palette."""
    fake_bridge.resources["room"] = []
    await _setup(hass)
    effects = hass.states.get(ENTITIES[0]).attributes["effect_list"]
    assert "Dynamic palette" not in effects


async def test_scene_like_change_is_one_request(
    hass: HomeAssistant, fake_bridge: FakeBridge
) -> None:
    """Setting all five colors in one call sends a single PUT."""
    await _setup(hass)
    await asyncio.gather(
        *(
            hass.services.async_call(
                "light",
                "turn_on",
                {ATTR_ENTITY_ID: entity_id, ATTR_XY_COLOR: (0.1 * (i + 1), 0.1)},
                blocking=True,
            )
            for i, entity_id in enumerate(ENTITIES)
        )
    )
    fake_bridge.put_light.assert_awaited_once()
    points = fake_bridge.put_light.call_args.args[1]["gradient"]["points"]
    assert [p["color"]["xy"]["x"] for p in points] == [0.1, 0.2, 0.3, 0.4, 0.5]


async def test_turn_off_turns_off_all(hass: HomeAssistant, fake_bridge: FakeBridge) -> None:
    """Turning off one entity turns off the whole string."""
    await _setup(hass)
    await hass.services.async_call(
        "light", "turn_off", {ATTR_ENTITY_ID: ENTITIES[0]}, blocking=True
    )
    payload = fake_bridge.put_light.call_args.args[1]
    assert payload["on"] == {"on": False}
    assert "dimming" not in payload
    assert all(hass.states.get(e).state == STATE_OFF for e in ENTITIES)


async def test_gradient_mode_select(hass: HomeAssistant, fake_bridge: FakeBridge) -> None:
    """The color style select sends the combined payload with the new mode."""
    await _setup(hass)
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: SELECT, "option": "Scattered"},
        blocking=True,
    )
    payload = fake_bridge.put_light.call_args.args[1]
    assert payload["gradient"]["mode"] == "random_pixelated"
    assert len(payload["gradient"]["points"]) == 5


async def test_bridge_events_update_entities(
    hass: HomeAssistant, fake_bridge: FakeBridge
) -> None:
    """Changes made in the Hue app arrive through the event stream."""
    await _setup(hass)
    fake_bridge.events.put_nowait(
        [
            {
                "type": "update",
                "data": [
                    {
                        "id": LIGHT_ID,
                        "type": "light",
                        "dimming": {"brightness": 100.0},
                        "gradient": {
                            "points": [
                                {"color": {"xy": {"x": 0.1, "y": 0.1}}},
                                {"color": {"xy": {"x": 0.2, "y": 0.2}}},
                            ]
                        },
                    }
                ],
            }
        ]
    )
    await hass.async_block_till_done()
    # Two colors from the app repeat across the five entities.
    xs = [hass.states.get(e).attributes[ATTR_XY_COLOR][0] for e in ENTITIES]
    assert xs == [0.1, 0.2, 0.1, 0.2, 0.1]
    assert all(hass.states.get(e).attributes[ATTR_BRIGHTNESS] == 255 for e in ENTITIES)

    fake_bridge.events.put_nowait(
        [
            {
                "type": "update",
                "data": [
                    {
                        "id": LIGHT_ID,
                        "type": "light",
                        "effects_v2": {"status": {"effect": "candle"}},
                    }
                ],
            }
        ]
    )
    await hass.async_block_till_done()
    assert hass.states.get(ENTITIES[0]).attributes[ATTR_EFFECT] == "Candle"

    fake_bridge.events.put_nowait(
        [{"type": "update", "data": [{"id": ZIGBEE_ID, "type": "zigbee_connectivity", "status": "connectivity_issue"}]}]
    )
    await hass.async_block_till_done()
    assert all(hass.states.get(e).state == STATE_UNAVAILABLE for e in ENTITIES)


async def test_unload(hass: HomeAssistant, fake_bridge: FakeBridge) -> None:
    """The entry unloads cleanly."""
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

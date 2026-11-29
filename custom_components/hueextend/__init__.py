"""HueExtend: extra control for Hue lights the core integration doesn't expose.

Currently supports the Festavia String Lights - 500 (model 585364), exposed as
five light entities, one per color point of the string's gradient.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import HueApiError, HueAuthError, HueBridgeClient, HueConnectionError
from .const import CONF_APP_KEY, FESTAVIA_POINTS, FESTAVIA_PRODUCT_NAME, SCENE_PREFIX
from .festavia import FestaviaLight

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.LIGHT, Platform.SELECT]

RECONNECT_DELAY = 5


@dataclass
class HueExtendData:
    """Runtime data for one bridge."""

    client: HueBridgeClient
    bridge_id: str
    lights: dict[str, FestaviaLight] = field(default_factory=dict)
    # zigbee_connectivity resource id -> light id
    connectivity: dict[str, str] = field(default_factory=dict)
    event_task: asyncio.Task | None = None


type HueExtendConfigEntry = ConfigEntry[HueExtendData]


def is_festavia(device: dict[str, Any], light: dict[str, Any]) -> bool:
    """Return True if the device/light pair is a Festavia string light."""
    product_name = ((device.get("product_data") or {}).get("product_name") or "").lower()
    points = (light.get("gradient") or {}).get("points_capable")
    return FESTAVIA_PRODUCT_NAME in product_name and points == FESTAVIA_POINTS


async def async_setup_entry(hass: HomeAssistant, entry: HueExtendConfigEntry) -> bool:
    """Set up HueExtend from a config entry."""
    session = async_get_clientsession(hass, verify_ssl=False)
    client = HueBridgeClient(session, entry.data[CONF_HOST], entry.data[CONF_APP_KEY])

    try:
        bridge = await client.get_bridge()
        devices = await client.get_resources("device")
        lights = await client.get_resources("light")
        connectivity = await client.get_resources("zigbee_connectivity")
        rooms = await client.get_resources("room")
        zones = await client.get_resources("zone")
        scenes = await client.get_resources("scene")
    except HueAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except (HueConnectionError, HueApiError) as err:
        raise ConfigEntryNotReady(str(err)) from err

    data = HueExtendData(client=client, bridge_id=bridge.get("bridge_id", entry.unique_id or ""))
    devices_by_id = {d["id"]: d for d in devices}

    for light in lights:
        device = devices_by_id.get((light.get("owner") or {}).get("rid"))
        if device is None or not is_festavia(device, light):
            continue
        group = _find_group(device["id"], light["id"], rooms, zones)
        festavia = FestaviaLight(
            hass, client, light, device, group, _find_scene(light["id"], scenes)
        )
        data.lights[festavia.light_id] = festavia
        _LOGGER.debug(
            "Found Festavia %s (model_id=%s, light=%s)",
            festavia.name,
            festavia.model_id,
            festavia.light_id,
        )

    by_device = {f.device_id: f for f in data.lights.values()}
    for conn in connectivity:
        owner = (conn.get("owner") or {}).get("rid")
        if (festavia := by_device.get(owner)) is not None:
            data.connectivity[conn["id"]] = festavia.light_id
            festavia.reachable = conn.get("status") == "connected"

    if not data.lights:
        _LOGGER.warning(
            "No Festavia string lights were found on bridge %s", entry.data[CONF_HOST]
        )

    entry.runtime_data = data
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    data.event_task = entry.async_create_background_task(
        hass, _async_listen(hass, entry, data), f"{entry.title} event stream"
    )
    return True


def _find_group(
    device_id: str,
    light_id: str,
    rooms: list[dict[str, Any]],
    zones: list[dict[str, Any]],
) -> dict[str, str] | None:
    """Return the room (or else zone) holding the Festavia.

    A scene has to belong to one, so without it Dynamic palette is not
    offered. Rooms list devices as children, zones list lights.
    """
    for rtype, groups, child_id in (("room", rooms, device_id), ("zone", zones, light_id)):
        for group in groups:
            if any(c.get("rid") == child_id for c in group.get("children") or []):
                return {"rid": group["id"], "rtype": rtype}
    return None


def _find_scene(light_id: str, scenes: list[dict[str, Any]]) -> str | None:
    """Return the id of HueExtend's palette scene for this light, if any."""
    for scene in scenes:
        name = (scene.get("metadata") or {}).get("name") or ""
        targets = [(a.get("target") or {}).get("rid") for a in scene.get("actions") or []]
        if name.startswith(SCENE_PREFIX) and targets == [light_id]:
            return scene["id"]
    return None


async def _async_listen(
    hass: HomeAssistant, entry: HueExtendConfigEntry, data: HueExtendData
) -> None:
    """Keep the bridge event stream open and apply updates."""
    while True:
        try:
            async for events in data.client.event_stream():
                for event in events:
                    if event.get("type") != "update":
                        continue
                    for item in event.get("data") or []:
                        _handle_update(data, item)
        except HueAuthError:
            entry.async_start_reauth(hass)
            return
        except HueConnectionError as err:
            _LOGGER.debug("Event stream disconnected: %s", err)
        await asyncio.sleep(RECONNECT_DELAY)
        # Resync after a gap so missed changes are picked up.
        try:
            for light in await data.client.get_resources("light"):
                if (festavia := data.lights.get(light["id"])) is not None:
                    festavia.apply_light_update(light)
        except HueApiError as err:
            _LOGGER.debug("Resync failed: %s", err)


@callback
def _handle_update(data: HueExtendData, item: dict[str, Any]) -> None:
    item_type = item.get("type")
    if item_type == "light":
        if (festavia := data.lights.get(item.get("id"))) is not None:
            festavia.apply_light_update(item)
    elif item_type == "zigbee_connectivity":
        light_id = data.connectivity.get(item.get("id"))
        if light_id and "status" in item:
            data.lights[light_id].set_reachable(item["status"] == "connected")


async def async_unload_entry(hass: HomeAssistant, entry: HueExtendConfigEntry) -> bool:
    """Unload a config entry."""
    data = entry.runtime_data
    if data.event_task:
        data.event_task.cancel()
    for festavia in data.lights.values():
        festavia.async_cancel()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

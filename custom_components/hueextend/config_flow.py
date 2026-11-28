"""Config flow for HueExtend.

Mirrors the core Hue integration: find the bridge (N-UPnP discovery, zeroconf
or a manually entered host), then ask the user to press the bridge's link
button so we can register an application key.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
from aiohue import LinkButtonNotPressed, create_app_key
from aiohue.discovery import DiscoveredHueBridge, discover_bridge, discover_nupnp
from aiohue.util import normalize_bridge_id
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import CONF_APP_KEY, DEVICE_TYPE, DOMAIN

_LOGGER = logging.getLogger(__name__)

HUE_MANUFACTURERURL = ("http://www.philips.com", "http://www.philips-hue.com")
CONF_ID = "id"
MANUAL = "manual"


class HueExtendConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for HueExtend."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self.bridge: DiscoveredHueBridge | None = None
        self.discovered_bridges: dict[str, DiscoveredHueBridge] = {}

    async def _get_bridge(self, host: str, bridge_id: str | None = None) -> DiscoveredHueBridge | None:
        """Return a DiscoveredHueBridge object, or None if unreachable."""
        session = aiohttp_client.async_get_clientsession(self.hass)
        if bridge_id is not None:
            bridge_id = normalize_bridge_id(bridge_id)
            # The bridge only reports v2 support over its API, but every bridge
            # that is still sold supports it, so trust zeroconf here.
            return DiscoveredHueBridge(host=host, id=bridge_id, supports_v2=True)
        try:
            return await discover_bridge(host, websession=session)
        except aiohttp.ClientError as err:
            _LOGGER.warning("Error connecting to the Hue bridge at %s: %s", host, err)
            return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick a discovered bridge, or choose to enter one manually."""
        if user_input is not None and user_input[CONF_ID] != MANUAL:
            self.bridge = self.discovered_bridges[user_input[CONF_ID]]
            await self.async_set_unique_id(self.bridge.id, raise_on_progress=False)
            self._abort_if_unique_id_configured(updates={CONF_HOST: self.bridge.host})
            return await self.async_step_link()
        if user_input is not None:
            return await self.async_step_manual()

        session = aiohttp_client.async_get_clientsession(self.hass)
        try:
            bridges = await discover_nupnp(websession=session)
        except aiohttp.ClientError:
            bridges = []

        configured = self._async_current_ids(include_ignore=False)
        self.discovered_bridges = {
            b.id: b for b in bridges if b.id not in configured and b.supports_v2
        }
        if not self.discovered_bridges:
            return await self.async_step_manual()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ID): vol.In(
                        {
                            **{b.id: b.host for b in self.discovered_bridges.values()},
                            MANUAL: "Manually add a Hue bridge",
                        }
                    )
                }
            ),
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Enter the bridge's host or IP address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})
            bridge = await self._get_bridge(user_input[CONF_HOST])
            if bridge is None:
                errors["base"] = "cannot_connect"
            elif not bridge.supports_v2:
                return self.async_abort(reason="v2_required")
            else:
                self.bridge = bridge
                await self.async_set_unique_id(bridge.id, raise_on_progress=False)
                self._abort_if_unique_id_configured(updates={CONF_HOST: bridge.host})
                return await self.async_step_link()

        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
            errors=errors,
        )

    async def async_step_link(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask the user to press the link button, then register a key."""
        assert self.bridge is not None
        if user_input is None:
            return self.async_show_form(
                step_id="link",
                description_placeholders={CONF_HOST: self.bridge.host},
            )

        errors: dict[str, str] = {}
        session = aiohttp_client.async_get_clientsession(self.hass)
        try:
            app_key = await create_app_key(self.bridge.host, DEVICE_TYPE, websession=session)
        except LinkButtonNotPressed:
            errors["base"] = "register_failed"
        except aiohttp.ClientError:
            errors["base"] = "linking"
        except Exception:
            _LOGGER.exception("Unknown error connecting to the Hue bridge at %s", self.bridge.host)
            errors["base"] = "linking"

        if errors:
            return self.async_show_form(
                step_id="link",
                errors=errors,
                description_placeholders={CONF_HOST: self.bridge.host},
            )

        data = {CONF_HOST: self.bridge.host, CONF_APP_KEY: app_key}
        if self.source == "reauth":
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)

        await self.async_set_unique_id(self.bridge.id, raise_on_progress=False)
        self._abort_if_unique_id_configured(updates={CONF_HOST: self.bridge.host})
        return self.async_create_entry(title=f"HueExtend ({self.bridge.host})", data=data)

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Handle a bridge found by zeroconf."""
        bridge_id = discovery_info.properties.get("bridgeid")
        if not bridge_id:
            return self.async_abort(reason="not_hue_bridge")
        bridge = await self._get_bridge(discovery_info.host, bridge_id)
        if bridge is None:
            return self.async_abort(reason="cannot_connect")
        await self.async_set_unique_id(bridge.id)
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: bridge.host}, reload_on_update=True
        )
        self.bridge = bridge
        self.context["title_placeholders"] = {"name": bridge.host}
        return await self.async_step_link()

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Re-link when the bridge no longer accepts our key."""
        entry = self._get_reauth_entry()
        self.bridge = DiscoveredHueBridge(
            host=entry_data[CONF_HOST], id=entry.unique_id or "", supports_v2=True
        )
        return await self.async_step_link()

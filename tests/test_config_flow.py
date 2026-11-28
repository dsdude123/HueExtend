"""Tests for the HueExtend config flow."""

from __future__ import annotations

from unittest.mock import patch

from aiohue import LinkButtonNotPressed
from aiohue.discovery import DiscoveredHueBridge

from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hueextend.const import CONF_APP_KEY, DOMAIN

BRIDGE = DiscoveredHueBridge(host="1.2.3.4", id="001788fffe000000", supports_v2=True)
CF = "custom_components.hueextend.config_flow"


async def test_discovered_bridge_link(hass: HomeAssistant) -> None:
    """Pick a discovered bridge, fail once without the button, then link."""
    with (
        patch(f"{CF}.discover_nupnp", return_value=[BRIDGE]),
        patch("custom_components.hueextend.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "user"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"id": BRIDGE.id}
        )
        assert result["step_id"] == "link"

        with patch(f"{CF}.create_app_key", side_effect=LinkButtonNotPressed):
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "register_failed"}

        with patch(f"{CF}.create_app_key", return_value="new-key"):
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: "1.2.3.4", CONF_APP_KEY: "new-key"}
    assert result["result"].unique_id == BRIDGE.id


async def test_manual_when_nothing_discovered(hass: HomeAssistant) -> None:
    """With no bridges found the user enters a host."""
    with (
        patch(f"{CF}.discover_nupnp", return_value=[]),
        patch(f"{CF}.discover_bridge", return_value=BRIDGE),
        patch(f"{CF}.create_app_key", return_value="k"),
        patch("custom_components.hueextend.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["step_id"] == "manual"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "1.2.3.4"}
        )
        assert result["step_id"] == "link"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_zeroconf(hass: HomeAssistant) -> None:
    """A zeroconf discovery goes straight to the link step."""
    info = ZeroconfServiceInfo(
        ip_address="1.2.3.4",
        ip_addresses=["1.2.3.4"],
        port=443,
        hostname="Philips-hue.local.",
        type="_hue._tcp.local.",
        name="Philips Hue - ABCDEF._hue._tcp.local.",
        properties={"bridgeid": "001788fffe000000", "modelid": "BSB002"},
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "link"


async def test_already_configured(hass: HomeAssistant) -> None:
    """A configured bridge isn't offered twice."""
    MockConfigEntry(
        domain=DOMAIN, unique_id=BRIDGE.id, data={CONF_HOST: "1.2.3.4", CONF_APP_KEY: "k"}
    ).add_to_hass(hass)
    with (
        patch(f"{CF}.discover_nupnp", return_value=[]),
        patch(f"{CF}.discover_bridge", return_value=BRIDGE),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "5.6.7.8"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"

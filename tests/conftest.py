"""Fixtures for HueExtend tests."""

from __future__ import annotations

import asyncio
import copy
from collections.abc import AsyncIterator, Generator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

LIGHT_ID = "light-1"
DEVICE_ID = "device-1"
ZIGBEE_ID = "zigbee-1"
ROOM_ID = "room-1"

LIGHT = {
    "id": LIGHT_ID,
    "type": "light",
    "owner": {"rid": DEVICE_ID, "rtype": "device"},
    "on": {"on": True},
    "dimming": {"brightness": 50.0, "min_dim_level": 0.2},
    "color": {"xy": {"x": 0.3, "y": 0.3}},
    "gradient": {
        "points": [
            {"color": {"xy": {"x": 0.675, "y": 0.322}}},
            {"color": {"xy": {"x": 0.409, "y": 0.518}}},
            {"color": {"xy": {"x": 0.167, "y": 0.04}}},
            {"color": {"xy": {"x": 0.45, "y": 0.41}}},
            {"color": {"xy": {"x": 0.3, "y": 0.3}}},
        ],
        "points_capable": 5,
        "mode": "interpolated_palette",
        "mode_values": [
            "interpolated_palette",
            "interpolated_palette_mirrored",
            "random_pixelated",
            "segmented_palette",
        ],
    },
    "effects_v2": {
        "action": {"effect_values": ["no_effect", "sparkle", "candle", "prism"]},
        "status": {"effect": "no_effect", "effect_values": ["no_effect", "sparkle"]},
    },
}

DEVICE = {
    "id": DEVICE_ID,
    "type": "device",
    "metadata": {"name": "Porch string"},
    "product_data": {
        "model_id": "LCX016",
        "manufacturer_name": "Signify Netherlands B.V.",
        "product_name": "Hue Festavia string lights",
        "software_version": "1.122.2",
    },
    "services": [{"rid": LIGHT_ID, "rtype": "light"}],
}

OTHER_DEVICE = {
    "id": "device-2",
    "type": "device",
    "metadata": {"name": "Lamp"},
    "product_data": {"model_id": "LCA001", "product_name": "Hue color lamp"},
}
OTHER_LIGHT = {
    "id": "light-2",
    "type": "light",
    "owner": {"rid": "device-2", "rtype": "device"},
    "on": {"on": False},
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable custom integrations in every test."""


class FakeBridge:
    """Stands in for HueBridgeClient."""

    def __init__(self) -> None:
        self.resources: dict[str, list[dict[str, Any]]] = {
            "bridge": [{"id": "b", "bridge_id": "001788fffe000000"}],
            "device": [copy.deepcopy(DEVICE), copy.deepcopy(OTHER_DEVICE)],
            "light": [copy.deepcopy(LIGHT), copy.deepcopy(OTHER_LIGHT)],
            "zigbee_connectivity": [
                {"id": ZIGBEE_ID, "owner": {"rid": DEVICE_ID}, "status": "connected"}
            ],
            "room": [
                {
                    "id": ROOM_ID,
                    "type": "room",
                    "children": [{"rid": DEVICE_ID, "rtype": "device"}],
                }
            ],
            "zone": [],
            "scene": [],
        }
        self.put_light = AsyncMock()
        self.create_scene = AsyncMock(return_value="scene-1")
        self.put_scene = AsyncMock()
        self.events: asyncio.Queue[list[dict[str, Any]]] = asyncio.Queue()

    async def get_resources(self, resource_type: str) -> list[dict[str, Any]]:
        return self.resources[resource_type]

    async def get_bridge(self) -> dict[str, Any]:
        return self.resources["bridge"][0]

    async def event_stream(self) -> AsyncIterator[list[dict[str, Any]]]:
        while True:
            yield await self.events.get()


@pytest.fixture
def fake_bridge() -> Generator[FakeBridge]:
    """Patch the client used by the integration."""
    bridge = FakeBridge()
    with patch(
        "custom_components.hueextend.HueBridgeClient", MagicMock(return_value=bridge)
    ):
        yield bridge

"""Base entity for Festavia entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .festavia import FestaviaLight


class FestaviaEntity(Entity):
    """Entity backed by a shared FestaviaLight."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, festavia: FestaviaLight) -> None:
        """Initialize the entity."""
        self.festavia = festavia
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, festavia.device_id)},
            name=festavia.name,
            manufacturer=festavia.manufacturer,
            model=festavia.product_name,
            model_id=festavia.model_id,
            sw_version=festavia.sw_version,
        )

    @property
    def available(self) -> bool:
        """Return True if the string is reachable."""
        return self.festavia.reachable

    async def async_added_to_hass(self) -> None:
        """Subscribe to shared state updates."""
        self.async_on_remove(self.festavia.add_listener(self.async_write_ha_state))

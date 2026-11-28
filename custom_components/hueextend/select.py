"""Select entity for the Festavia gradient style (how the colors are laid out)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HueExtendConfigEntry
from .const import GRADIENT_MODES
from .entity import FestaviaEntity
from .festavia import FestaviaLight


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HueExtendConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a gradient style select for every Festavia that reports modes."""
    async_add_entities(
        FestaviaGradientModeSelect(festavia)
        for festavia in entry.runtime_data.lights.values()
        if festavia.gradient_modes
    )


def _label(mode: str) -> str:
    return GRADIENT_MODES.get(mode, mode.replace("_", " ").capitalize())


class FestaviaGradientModeSelect(FestaviaEntity, SelectEntity):
    """How the five colors are spread along the string."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "gradient_mode"

    def __init__(self, festavia: FestaviaLight) -> None:
        """Initialize the select."""
        super().__init__(festavia)
        self._attr_unique_id = f"{festavia.light_id}_gradient_mode"

    @property
    def options(self) -> list[str]:
        """Return the modes the string supports."""
        return [_label(m) for m in self.festavia.gradient_modes]

    @property
    def current_option(self) -> str | None:
        """Return the active mode."""
        mode = self.festavia.gradient_mode
        return _label(mode) if mode else None

    async def async_select_option(self, option: str) -> None:
        """Change the mode and send the combined payload."""
        for mode in self.festavia.gradient_modes:
            if _label(mode) == option:
                self.festavia.gradient_mode = mode
                await self.festavia.async_commit()
                return
        raise ValueError(f"Unsupported gradient mode: {option}")

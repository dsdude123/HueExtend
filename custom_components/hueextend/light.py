"""Light entities: one per Festavia color point."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_TRANSITION,
    ATTR_XY_COLOR,
    EFFECT_OFF,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HueExtendConfigEntry
from .const import FESTAVIA_POINTS, NO_EFFECT
from .entity import FestaviaEntity
from .festavia import FestaviaLight


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HueExtendConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one light entity per color point of every Festavia."""
    async_add_entities(
        FestaviaPointLight(festavia, index)
        for festavia in entry.runtime_data.lights.values()
        for index in range(FESTAVIA_POINTS)
    )


def _effect_label(effect: str) -> str:
    return effect.replace("_", " ").capitalize()


class FestaviaPointLight(FestaviaEntity, LightEntity):
    """One color of the Festavia's five color palette.

    Color is per entity. On/off, brightness and effect belong to the whole
    string, so changing them on any of the five entities changes all five.
    """

    _attr_color_mode = ColorMode.XY
    _attr_supported_color_modes = {ColorMode.XY}

    def __init__(self, festavia: FestaviaLight, index: int) -> None:
        """Initialize the entity for a gradient point."""
        super().__init__(festavia)
        self._index = index
        self._attr_unique_id = f"{festavia.light_id}_point_{index + 1}"
        self._attr_translation_key = "color_point"
        self._attr_translation_placeholders = {"index": str(index + 1)}

    @property
    def supported_features(self) -> LightEntityFeature:
        """Flag supported features."""
        features = LightEntityFeature.TRANSITION
        if self.festavia.effects:
            features |= LightEntityFeature.EFFECT
        return features

    @property
    def is_on(self) -> bool:
        """Return True if the string is on."""
        return self.festavia.is_on

    @property
    def brightness(self) -> int:
        """Return the shared brightness on HA's 1-255 scale."""
        return max(1, round(self.festavia.brightness / 100 * 255))

    @property
    def xy_color(self) -> tuple[float, float]:
        """Return this point's color."""
        return self.festavia.points[self._index]

    @property
    def effect_list(self) -> list[str] | None:
        """Return the effects the string supports."""
        if not self.festavia.effects:
            return None
        return [EFFECT_OFF, *(_effect_label(e) for e in self.festavia.effects)]

    @property
    def effect(self) -> str | None:
        """Return the shared effect."""
        if not self.festavia.effects:
            return None
        if self.festavia.effect in (NO_EFFECT, None):
            return EFFECT_OFF
        return _effect_label(self.festavia.effect)

    def _effect_from_label(self, label: str) -> str:
        if label == EFFECT_OFF:
            return NO_EFFECT
        for effect in self.festavia.effects:
            if label in (effect, _effect_label(effect)):
                return effect
        raise ValueError(f"Unsupported effect: {label}")

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the string on, updating this point's color and shared state."""
        festavia = self.festavia
        festavia.is_on = True
        if ATTR_XY_COLOR in kwargs:
            x, y = kwargs[ATTR_XY_COLOR]
            points = list(festavia.points)
            points[self._index] = (float(x), float(y))
            festavia.points = points
        if ATTR_BRIGHTNESS in kwargs:
            festavia.brightness = kwargs[ATTR_BRIGHTNESS] / 255 * 100
        if ATTR_EFFECT in kwargs:
            festavia.effect = self._effect_from_label(kwargs[ATTR_EFFECT])
        # Hue effects run in a single color. Use the color of the entity the
        # effect was started from, or the one just changed while it runs.
        if festavia.hue_effect_active and (
            ATTR_EFFECT in kwargs or ATTR_XY_COLOR in kwargs
        ):
            festavia.effect_color = festavia.points[self._index]
        await festavia.async_commit(_transition_ms(kwargs))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the whole string off."""
        self.festavia.is_on = False
        await self.festavia.async_commit(_transition_ms(kwargs))


def _transition_ms(kwargs: dict[str, Any]) -> int | None:
    if ATTR_TRANSITION in kwargs:
        return int(kwargs[ATTR_TRANSITION] * 1000)
    return None

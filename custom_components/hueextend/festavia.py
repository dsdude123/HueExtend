"""Shared state for one Festavia string light.

The bridge sees the Festavia as a single light with a five point gradient. Home
Assistant sees five light entities, one per gradient point. This object holds
the one copy of the state that all five entities read from, and turns any
change into one combined PUT containing all five colors plus the shared
on/off, brightness, gradient style and effect.

Hue effects take one color, not a palette. While an effect runs, the PUT
carries the effect with that color as a parameter and leaves the gradient
out. The five colors are kept locally and sent again when the effect is
turned off, so the string goes back to the palette the user set.

Dynamic palette is an effect HueExtend adds so that all five colors take
part. Hue can animate several colors only as a dynamic scene, so HueExtend
keeps one scene for the Festavia in its room (or zone), writes the five
colors into the scene's palette and recalls it with the dynamic_palette
action. Any other change to the light ends the dynamic scene.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .api import HueApiError, HueBridgeClient
from .const import (
    COMMIT_DEBOUNCE,
    CUSTOM_EFFECTS,
    DYNAMIC_PALETTE,
    DYNAMIC_SPEED,
    FESTAVIA_POINTS,
    NO_EFFECT,
    SCENE_NAME_MAX,
    SCENE_PREFIX,
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_XY = (0.3227, 0.329)  # roughly white


def _xy(point: tuple[float, float]) -> dict[str, Any]:
    return {"color": {"xy": {"x": round(point[0], 4), "y": round(point[1], 4)}}}


def _parse_xy(point: dict[str, Any]) -> tuple[float, float] | None:
    xy = (point.get("color") or {}).get("xy") or {}
    if "x" in xy and "y" in xy:
        return (float(xy["x"]), float(xy["y"]))
    return None


class FestaviaLight:
    """State and command handling for one Festavia light resource."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: HueBridgeClient,
        light: dict[str, Any],
        device: dict[str, Any],
        group: dict[str, str] | None = None,
        scene_id: str | None = None,
    ) -> None:
        """Initialize from the light and device resources.

        group is the room or zone the Festavia is in, which a scene must
        belong to. scene_id is HueExtend's palette scene, if one exists.
        """
        self.hass = hass
        self.client = client
        self.light_id: str = light["id"]
        self.device_id: str = device["id"]
        product = device.get("product_data") or {}
        self.name: str = (device.get("metadata") or {}).get("name") or "Festavia"
        self.model_id: str | None = product.get("model_id")
        self.product_name: str | None = product.get("product_name")
        self.sw_version: str | None = product.get("software_version")
        self.manufacturer: str = product.get("manufacturer_name") or "Signify Netherlands B.V."

        self.is_on = False
        self.brightness = 100.0  # Hue scale, 0-100
        self.min_brightness = 1.0
        self.points: list[tuple[float, float]] = [DEFAULT_XY] * FESTAVIA_POINTS
        self.gradient_mode: str | None = None
        self.gradient_modes: list[str] = []
        self.effect = NO_EFFECT
        self.effects: list[str] = []
        self._custom_effects = list(CUSTOM_EFFECTS) if group else []
        # The color the active effect runs in. None means use the first point.
        self.effect_color: tuple[float, float] | None = None
        self._effects_v2 = False
        self.reachable = True

        self._listeners: list[Callable[[], None]] = []
        self._commit_future: asyncio.Future[None] | None = None
        self._commit_handle: asyncio.TimerHandle | None = None
        self._transition_ms: int | None = None
        # The room or zone, and HueExtend's scene in it, for Dynamic palette.
        self.group = group
        self.scene_id = scene_id

        self.apply_light_update(light, initial=True)

    # ---- listeners -------------------------------------------------------

    @callback
    def add_listener(self, update_callback: Callable[[], None]) -> Callable[[], None]:
        """Register a callback for state changes. Returns an unsubscribe."""
        self._listeners.append(update_callback)

        def _remove() -> None:
            self._listeners.remove(update_callback)

        return _remove

    @callback
    def _notify(self) -> None:
        for update_callback in list(self._listeners):
            update_callback()

    # ---- incoming state --------------------------------------------------

    @property
    def commit_pending(self) -> bool:
        """Return True while local changes are waiting to be sent."""
        return self._commit_future is not None and not self._commit_future.done()

    @callback
    def apply_light_update(self, data: dict[str, Any], initial: bool = False) -> None:
        """Merge a full or partial light resource into the local state."""
        # Local edits that have not been sent yet win over what the bridge
        # reports, otherwise an echo of an older change would undo them.
        if self.commit_pending and not initial:
            return

        if (on := data.get("on")) is not None and "on" in on:
            self.is_on = bool(on["on"])

        if (dimming := data.get("dimming")) is not None:
            if "brightness" in dimming:
                self.brightness = float(dimming["brightness"])
            if "min_dim_level" in dimming:
                self.min_brightness = max(float(dimming["min_dim_level"]), 0.0) or 1.0

        if (effects_v2 := data.get("effects_v2")) is not None:
            self._effects_v2 = True
            action_values = (effects_v2.get("action") or {}).get("effect_values")
            if action_values:
                self.effects = self._with_custom(action_values)
            status = effects_v2.get("status") or {}
            if status.get("effect"):
                self._apply_reported_effect(status["effect"])
            if xy := _parse_xy(status.get("parameters") or {}):
                self.effect_color = xy
        elif (effects := data.get("effects")) is not None:
            values = effects.get("effect_values") or effects.get("status_values")
            if values:
                self.effects = self._with_custom(values)
            if effects.get("status"):
                self._apply_reported_effect(effects["status"])

        if (gradient := data.get("gradient")) is not None:
            # While an effect runs the bridge reports the effect's colors,
            # not the palette. Keep the user's palette so it can be restored
            # when the effect stops.
            raw_points = [p for p in map(_parse_xy, gradient.get("points") or []) if p]
            if raw_points and not self.effect_active:
                # The app can store fewer than five colors. Repeat them so
                # each entity still has a color, the same way the string
                # repeats the palette along its length.
                self.points = [raw_points[i % len(raw_points)] for i in range(FESTAVIA_POINTS)]
            if gradient.get("mode"):
                self.gradient_mode = gradient["mode"]
            if gradient.get("mode_values"):
                self.gradient_modes = list(gradient["mode_values"])

        if not initial:
            self._notify()

    def _with_custom(self, values: list[str]) -> list[str]:
        """Return the bridge's effects plus the ones HueExtend adds."""
        effects = [e for e in values if e != NO_EFFECT]
        return effects + [e for e in self._custom_effects if e not in effects]

    @callback
    def _apply_reported_effect(self, effect: str) -> None:
        # The bridge knows nothing about our own effects and reports
        # no_effect while one runs. Only a real Hue effect replaces it.
        if self.effect in CUSTOM_EFFECTS and effect == NO_EFFECT:
            return
        self.effect = effect

    @callback
    def set_reachable(self, reachable: bool) -> None:
        """Update reachability from the zigbee_connectivity resource."""
        if reachable != self.reachable:
            self.reachable = reachable
            self._notify()

    @property
    def effect_active(self) -> bool:
        """Return True when an effect is selected."""
        return bool(self.effects) and self.effect not in (NO_EFFECT, None)

    @property
    def hue_effect_active(self) -> bool:
        """Return True when one of the bridge's own effects is selected."""
        return self.effect_active and self.effect not in CUSTOM_EFFECTS

    # ---- outgoing changes ------------------------------------------------

    def build_payload(self) -> dict[str, Any]:
        """Build the combined payload from the current local state."""
        payload: dict[str, Any] = {"on": {"on": self.is_on}}
        if self.is_on:
            payload["dimming"] = {
                "brightness": round(max(self.brightness, self.min_brightness), 2)
            }
        if self.hue_effect_active and self._effects_v2:
            # The effect replaces the gradient on the string, so send the
            # effect in the user's color and leave the palette out.
            x, y = self.effect_color or self.points[0]
            payload["effects_v2"] = {
                "action": {
                    "effect": self.effect,
                    "parameters": {"color": {"xy": {"x": round(x, 4), "y": round(y, 4)}}},
                }
            }
            return self._with_transition(payload)

        payload["gradient"] = self._gradient()
        if self.effects:
            # The bridge's own effect is off while one of ours runs.
            effect = NO_EFFECT if self.effect in CUSTOM_EFFECTS else self.effect
            if self._effects_v2:
                payload["effects_v2"] = {"action": {"effect": effect}}
            else:
                # Legacy effects have no color parameter.
                payload["effects"] = {"effect": effect}
        return self._with_transition(payload)

    def _gradient(self) -> dict[str, Any]:
        gradient: dict[str, Any] = {"points": [_xy(p) for p in self.points]}
        if self.gradient_mode:
            gradient["mode"] = self.gradient_mode
        return gradient

    def build_scene_payload(self) -> dict[str, Any]:
        """Build the palette scene from the current local state."""
        brightness = round(max(self.brightness, self.min_brightness), 2)
        assert self.group is not None
        return {
            "type": "scene",
            "metadata": {"name": (SCENE_PREFIX + self.name)[:SCENE_NAME_MAX]},
            "group": self.group,
            "actions": [
                {
                    "target": {"rid": self.light_id, "rtype": "light"},
                    "action": {
                        "on": {"on": True},
                        "dimming": {"brightness": brightness},
                        "gradient": self._gradient(),
                    },
                }
            ],
            "palette": {
                "color": [
                    {**_xy(p), "dimming": {"brightness": brightness}}
                    for p in self.points
                ],
                "dimming": [],
                "color_temperature": [],
                "effects": [],
            },
            "speed": DYNAMIC_SPEED,
        }

    async def _async_play_palette(self) -> None:
        """Write the colors into the palette scene and play it."""
        scene = self.build_scene_payload()
        if self.scene_id is not None:
            update = {k: scene[k] for k in ("actions", "palette", "speed")}
            try:
                await self.client.put_scene(self.scene_id, update)
            except HueApiError as err:
                # Most likely the scene was deleted in the Hue app.
                _LOGGER.debug("Updating palette scene failed, recreating: %s", err)
                self.scene_id = None
        if self.scene_id is None:
            self.scene_id = await self.client.create_scene(scene)
        await self.client.put_scene(
            self.scene_id, {"recall": {"action": "dynamic_palette"}}
        )

    def _with_transition(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self._transition_ms is not None:
            payload["dynamics"] = {"duration": self._transition_ms}
        return payload

    async def async_commit(self, transition_ms: int | None = None) -> None:
        """Send the current state to the bridge.

        Calls made within COMMIT_DEBOUNCE seconds of each other share one
        request, so changing all five colors at once still sends one PUT.
        Listeners are notified right away so the UI updates optimistically.
        """
        if transition_ms is not None:
            self._transition_ms = transition_ms
        self._notify()

        if not self.commit_pending:
            self._commit_future = self.hass.loop.create_future()
            self._commit_handle = self.hass.loop.call_later(
                COMMIT_DEBOUNCE,
                lambda: self.hass.async_create_task(self._async_send()),
            )
        assert self._commit_future is not None
        await asyncio.shield(self._commit_future)

    async def _async_send(self) -> None:
        future = self._commit_future
        play_palette = self.is_on and self.effect == DYNAMIC_PALETTE
        payload = self.build_payload()
        self._transition_ms = None
        try:
            if play_palette:
                await self._async_play_palette()
            else:
                await self.client.put_light(self.light_id, payload)
        except Exception as err:  # noqa: BLE001 - surfaced to every waiting caller
            if future and not future.done():
                future.set_exception(err)
        else:
            if future and not future.done():
                future.set_result(None)
        finally:
            self._commit_handle = None

    @callback
    def async_cancel(self) -> None:
        """Cancel any pending commit (used on unload)."""
        if self._commit_handle:
            self._commit_handle.cancel()
            self._commit_handle = None
        if self._commit_future and not self._commit_future.done():
            self._commit_future.cancel()

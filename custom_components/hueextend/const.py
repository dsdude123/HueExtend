"""Constants for the HueExtend integration."""

from __future__ import annotations

DOMAIN = "hueextend"

CONF_APP_KEY = "app_key"
DEVICE_TYPE = "home-assistant#HueExtend"

# Festavia String Lights - 500 (retail model 585364). The bridge reports the
# Zigbee model id (LCX0xx) rather than the retail number, and that id differs
# between hardware revisions, so we match on the product name plus the number
# of gradient points the light exposes instead.
FESTAVIA_PRODUCT_NAME = "festavia"
FESTAVIA_POINTS = 5

# Coalesce changes made to several color points (for example by a scene that
# sets all five entities at once) into a single request to the bridge.
COMMIT_DEBOUNCE = 0.15

NO_EFFECT = "no_effect"

# Effects that HueExtend adds, because Hue's own effects only take one color.
# "dynamic_palette" plays the five colors as a Hue dynamic scene: HueExtend
# keeps one scene per Festavia on the bridge, writes the colors into its
# palette and recalls it with the dynamic_palette action.
DYNAMIC_PALETTE = "dynamic_palette"
CUSTOM_EFFECTS = (DYNAMIC_PALETTE,)
# Name prefix of HueExtend's palette scenes. The bridge limits scene names
# to 32 characters, so the Festavia's name is cut to fit after it.
SCENE_PREFIX = "HueExtend "
SCENE_NAME_MAX = 32
# Speed of the dynamic scene, 0 to 1 (the Hue app's default is about 0.5).
DYNAMIC_SPEED = 0.5

# Gradient mode values reported by the bridge, with friendlier labels.
GRADIENT_MODES = {
    "interpolated_palette": "Blended",
    "interpolated_palette_mirrored": "Blended (mirrored)",
    "random_pixelated": "Scattered",
    "segmented_palette": "Segmented",
}

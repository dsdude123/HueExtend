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

# Gradient mode values reported by the bridge, with friendlier labels.
GRADIENT_MODES = {
    "interpolated_palette": "Blended",
    "interpolated_palette_mirrored": "Blended (mirrored)",
    "random_pixelated": "Scattered",
    "segmented_palette": "Segmented",
}

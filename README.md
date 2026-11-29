# HueExtend

Extensions for Hue lights in Home Assistant.

The core Hue integration shows a gradient light as one light with one color. HueExtend talks to the bridge's v2 API directly so you can control each color of the gradient.

## Supported devices

| Device | Model | What you get |
| --- | --- | --- |
| Festavia String Lights - 500 | 585364 | 5 lights (one per color), a color style select |

### Festavia String Lights

In the Hue app the Festavia has five colors that repeat along the string. HueExtend creates one light entity per color: `Color 1` through `Color 5`.

- **Color** is set per entity.
- **On/off, brightness and effect** belong to the whole string. Changing them on any of the five entities changes all five.
- **Every change sends one combined update** to the bridge with all five colors plus the shared on/off, brightness, color style and effect. Changes made within 150 ms of each other (for example a scene that sets all five colors) are merged into a single request.
- **Effects** are read from the light, so the list matches what your bridge offers (Sparkle, Candle, Prism and so on). Pick `off` to stop the effect.
- **Effects run in your color.** Hue's own effects take one color, not a palette, so an effect like Sparkle uses the color of the entity you start it from (or the color you pass in the same call). Changing any entity's color while an effect runs recolors the effect. Your five colors are kept and come back when you set the effect to `off`.
- **Dynamic palette** animates all five colors. Hue can only animate several colors as a dynamic scene, so HueExtend keeps one scene per Festavia (named `HueExtend <name>`, in the Festavia's room or zone), writes your five colors into it and plays it. Changing a color or brightness while it plays updates the scene and plays it again. Set the effect to `off`, or pick another effect, to stop it. The effect is only offered when the Festavia is in a room or zone. Deleting the scene in the Hue app is fine: it is created again the next time.
- **Color style** (`select.<name>_color_style`) picks how the colors are laid out: Blended, Blended (mirrored), Scattered or Segmented, depending on what the light reports.
- Changes made in the Hue app show up right away through the bridge's event stream.

Festavias are found by product name and by having a five point gradient, because the bridge reports a Zigbee model id (LCX0xx) instead of the retail number.

## Installation

### HACS

1. In HACS, open the menu and choose **Custom repositories**.
2. Add `https://github.com/dsdude123/HueExtend` as an **Integration**.
3. Install **HueExtend** and restart Home Assistant.

### Manual

Copy `custom_components/hueextend` into your Home Assistant `config/custom_components/` folder and restart.

## Setup

Setup works like the built-in Hue integration:

1. Go to **Settings > Devices & services > Add integration** and pick **HueExtend**, or accept the discovered bridge.
2. Pick your bridge from the list, or enter its IP address.
3. Press the link button on the bridge, then select **Submit**.

HueExtend registers its own key on the bridge, so it can run alongside the core Hue integration. You may want to hide or disable the core integration's single Festavia light to avoid two entities fighting over the same string.

## Development

```bash
python -m venv .venv
.venv/bin/pip install pytest-homeassistant-custom-component aiohue
.venv/bin/pytest
```

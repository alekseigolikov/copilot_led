"""Tray icon image: a ring of 12 dots, like the LED ring."""
from __future__ import annotations

import math

from PIL import Image, ImageDraw

GRAY = (150, 150, 150)
_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


def ring_icon(color: tuple[int, int, int] | None, connected: bool, size: int = 64) -> Image.Image:
    """Filled dots when the LED device is connected, hollow dots when it is not; gray when idle."""
    scale = 4
    big = size * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    rgba = (color or GRAY) + (255,)
    center, radius, dot = big / 2, big * 0.36, big * 0.095
    for i in range(12):
        angle = 2 * math.pi * i / 12 - math.pi / 2
        x, y = center + radius * math.cos(angle), center + radius * math.sin(angle)
        box = [x - dot, y - dot, x + dot, y + dot]
        if connected:
            draw.ellipse(box, fill=rgba)
        else:
            draw.ellipse(box, outline=rgba, width=max(2, int(dot * 0.4)))
    return image.resize((size, size), _LANCZOS)

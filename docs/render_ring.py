#!/usr/bin/env python3
"""Draws the ring's states with the firmware's own effect code (Device/Common/src/effects.c).

Writes docs/ring-states.gif (README) and docs/social-preview.png (the repository's social preview).
Needs a C compiler (cc) and Pillow:  python3 docs/render_ring.py
"""
from __future__ import annotations

import ctypes
import math
import pathlib
import subprocess
import sys
import tempfile

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "App"))
from copilot_led.looks import LABELS, wled_state  # noqa: E402
from copilot_led.wled import hid_report  # noqa: E402

CAPTIONS = {
    "working": "Copilot is working",
    "attention": "Copilot is waiting for you",
    "error": "Stopped with an error",
    "done": "Turn complete",
}
NUM_LEDS = 12
LOOP_MS = 3200  # one GIF loop; each animated effect is fitted to a whole number of its periods
FRAME_MS = 40
S = 3  # supersampling
BG = (13, 17, 23)
RING = (30, 33, 40)
OFF_LED = (52, 56, 64)
MUTED = (139, 148, 158)


class Look(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint8) for name in ("effect", "r", "g", "b", "bri", "speed")]


def load_effects(build_dir: str) -> ctypes.CDLL:
    lib_path = pathlib.Path(build_dir) / "libeffects.so"
    subprocess.run(["cc", "-std=c11", "-O2", "-shared", "-fPIC", "-o", str(lib_path),
                    str(ROOT / "Device" / "Common" / "src" / "effects.c")], check=True)
    lib = ctypes.CDLL(str(lib_path))
    lib.fx_look_from_report.argtypes = [ctypes.POINTER(Look), ctypes.c_char_p, ctypes.c_uint8]
    lib.fx_period_ms.argtypes = [ctypes.c_uint8, ctypes.c_uint8]
    lib.fx_period_ms.restype = ctypes.c_uint16
    lib.fx_render.argtypes = [ctypes.POINTER(Look), ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint8), ctypes.c_uint8]
    return lib


def board_look(lib: ctypes.CDLL, state: str) -> Look:
    """What the app sends a USB HID board for the state, at full brightness."""
    look = Look()
    if not lib.fx_look_from_report(ctypes.byref(look), hid_report(wled_state(state, {"brightness": 255})), 255):
        raise RuntimeError(f"no look for {state}")
    return look


def lerp(a: tuple, b: tuple, x: float) -> tuple:
    return tuple(round(p + (q - p) * x) for p, q in zip(a, b))


def leds_at(lib: ctypes.CDLL, look: Look, t_ms: int) -> list[tuple[float, tuple]]:
    """Each LED's apparent brightness (0..1) and screen color at t_ms."""
    grb = (ctypes.c_uint8 * (3 * NUM_LEDS))()
    lib.fx_render(ctypes.byref(look), t_ms, grb, NUM_LEDS)
    color = (look.r, look.g, look.b)
    peak = max(color) or 1
    leds = []
    for i in range(NUM_LEDS):
        light = max(grb[3 * i:3 * i + 3]) / peak  # linear, relative to full brightness
        shade = light ** (1 / 2.2)  # how bright it looks
        leds.append((shade, lerp(OFF_LED, color, shade)))
    return leds


def draw_ring(base: Image.Image, glow: Image.Image, cx: float, cy: float, radius: float, led_r: float,
              leds: list[tuple[float, tuple]], color: tuple) -> None:
    d, g = ImageDraw.Draw(base), ImageDraw.Draw(glow)
    outer, inner = radius + led_r * 1.6, radius - led_r * 1.6
    d.ellipse((cx - outer, cy - outer, cx + outer, cy + outer), fill=RING)
    d.ellipse((cx - inner, cy - inner, cx + inner, cy + inner), fill=BG)
    for i, (shade, fill) in enumerate(leds):
        a = math.radians(-90 + 360 * i / NUM_LEDS)
        x, y = cx + radius * math.cos(a), cy + radius * math.sin(a)
        if shade > 0:
            gr = led_r * 2.2
            g.ellipse((x - gr, y - gr, x + gr, y + gr), fill=lerp((0, 0, 0), color, 0.7 * shade))
        d.ellipse((x - led_r, y - led_r, x + led_r, y + led_r), fill=fill)
        if shade > 0.5:
            hr = led_r * 0.55
            d.ellipse((x - hr, y - hr, x + hr, y + hr), fill=lerp(fill, (255, 255, 255), 0.45 * shade * shade))


def with_glow(base: Image.Image, glow: Image.Image, blur: float) -> Image.Image:
    return ImageChops.screen(base, glow.filter(ImageFilter.GaussianBlur(blur)))


def phase_scales(lib: ctypes.CDLL, looks: dict[str, Look]) -> dict[str, float]:
    """Time scale per state so that its animation loops with the GIF (a change of at most a few %)."""
    scales = {}
    for state, look in looks.items():
        period = lib.fx_period_ms(look.effect, look.speed)
        cycles = max(1, round(LOOP_MS / period)) if period else 0
        scales[state] = cycles * period / LOOP_MS if period else 0.0
    return scales


def render_gif(lib: ctypes.CDLL, looks: dict[str, Look], path: pathlib.Path) -> None:
    panel_w, h = 200, 245
    w = panel_w * len(looks)
    label_font, caption_font = ImageFont.load_default(size=20), ImageFont.load_default(size=13)
    scales = phase_scales(lib, looks)
    frames = []
    for n in range(LOOP_MS // FRAME_MS):
        base = Image.new("RGB", (w * S, h * S), BG)
        glow = Image.new("RGB", base.size, (0, 0, 0))
        for i, (state, look) in enumerate(looks.items()):
            leds = leds_at(lib, look, int(n * FRAME_MS * scales[state]))
            draw_ring(base, glow, (i + 0.5) * panel_w * S, 100 * S, 58 * S, 10.5 * S, leds, (look.r, look.g, look.b))
        img = with_glow(base, glow, 11 * S).resize((w, h), Image.Resampling.LANCZOS)
        d = ImageDraw.Draw(img)
        for i, (state, look) in enumerate(looks.items()):
            cx = (i + 0.5) * panel_w
            d.text((cx, 198), LABELS[state], font=label_font, anchor="mm",
                   fill=lerp((look.r, look.g, look.b), (255, 255, 255), 0.25))
            d.text((cx, 224), CAPTIONS[state], font=caption_font, anchor="mm", fill=MUTED)
        frames.append(img)
    frames = [f.quantize(palette=shared_palette(frames, list(looks), panel_w, h), dither=Image.Dither.NONE)
              for f in frames]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=FRAME_MS, loop=0, disposal=1)


def shared_palette(frames: list[Image.Image], states: list[str], panel_w: int, h: int) -> Image.Image:
    """One palette for all frames, used without dithering (no flicker or noise). Each panel gets its own share of
    the 256 colors: a few for the panels with one or two different frames, the rest for the glows that change."""
    crops = {state: [f.crop((i * panel_w, 0, (i + 1) * panel_w, h)) for f in frames] for i, state in enumerate(states)}
    distinct = {state: list({c.tobytes(): c for c in cs}.values()) for state, cs in crops.items()}
    few = [state for state in states if len(distinct[state]) <= 2]
    budget = {state: 40 if state in few else (256 - 40 * len(few)) // (len(states) - len(few)) for state in states}
    colors: list[int] = []
    for state in states:
        sample = Image.new("RGB", (panel_w, h * len(distinct[state])))
        for k, crop in enumerate(distinct[state]):
            sample.paste(crop, (0, k * h))
        quantized = sample.quantize(colors=budget[state], method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        colors += quantized.getpalette()[:3 * budget[state]]
    palette = Image.new("P", (1, 1))
    palette.putpalette(colors + colors[:3] * (256 - len(colors) // 3))
    return palette


def render_social(lib: ctypes.CDLL, looks: dict[str, Look], path: pathlib.Path) -> None:
    w, h = 1280, 640
    base = Image.new("RGB", (w * S, h * S), BG)
    glow = Image.new("RGB", base.size, (0, 0, 0))
    moment = {"working": 0.2, "attention": 0.5, "error": 0.0, "done": 0.0}  # phase shown, as a part of the period
    for i, (state, look) in enumerate(looks.items()):
        t = int(lib.fx_period_ms(look.effect, look.speed) * moment[state])
        draw_ring(base, glow, (160 + 320 * i) * S, 330 * S, 88 * S, 15 * S, leds_at(lib, look, t),
                  (look.r, look.g, look.b))
    img = with_glow(base, glow, 19 * S).resize((w, h), Image.Resampling.LANCZOS)
    d = ImageDraw.Draw(img)
    d.text((w / 2, 72), "Copilot Status LED", font=ImageFont.load_default(size=64), anchor="mm", fill=(240, 246, 252))
    d.text((w / 2, 132), "A physical status light for GitHub Copilot", font=ImageFont.load_default(size=30),
           anchor="mm", fill=MUTED)
    label_font, caption_font = ImageFont.load_default(size=30), ImageFont.load_default(size=20)
    for i, (state, look) in enumerate(looks.items()):
        cx = 160 + 320 * i
        d.text((cx, 484), LABELS[state], font=label_font, anchor="mm",
               fill=lerp((look.r, look.g, look.b), (255, 255, 255), 0.25))
        d.text((cx, 520), CAPTIONS[state], font=caption_font, anchor="mm", fill=MUTED)
    d.text((w / 2, 594), "Copilot CLI hooks  ·  tray app for Windows, macOS and Linux  ·  WLED or a USB HID board",
           font=ImageFont.load_default(size=22), anchor="mm", fill=MUTED)
    img.save(path, optimize=True)


def main() -> None:
    out = ROOT / "docs"
    with tempfile.TemporaryDirectory() as build_dir:
        lib = load_effects(build_dir)
        looks = {state: board_look(lib, state) for state in CAPTIONS}
        render_gif(lib, looks, out / "ring-states.gif")
        render_social(lib, looks, out / "social-preview.png")
    for name in ("ring-states.gif", "social-preview.png"):
        print(f"{name}: {(out / name).stat().st_size // 1024} KiB")


if __name__ == "__main__":
    main()

"""
AI ASR UI Assets & Procedural Liquid-Glass / Anodized-Silver Textures.
Generates supersampled vector icons and metallic/frosted textures matching
the anodized silver Liquid Glass design.
"""

import os
import sys
from typing import Tuple

import numpy as np
from PIL import Image, ImageDraw

if getattr(sys, "frozen", False):
    APP_DIR = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ICON_ICO_PATH = os.path.join(APP_DIR, "assets", "images", "deepnoise.ico")


# CONVERTS AN RGBA PIL IMAGE INTO A FLAT NORMALIZED FLOAT32 DEARPYGUI BUFFER.
def image_to_dpg_texture(img: Image.Image) -> np.ndarray:
    rgba = img.convert("RGBA")
    return (np.asarray(rgba, dtype=np.float32) / 255.0).ravel()


# RENDERS A 4X-SUPERSAMPLED ANTI-ALIASED RGBA ICON FOR THE AI ASR WINDOW.
def render_asr_icon(
    kind: str,
    size: int = 16,
    color: Tuple[int, int, int, int] = (90, 99, 114, 255),
) -> Image.Image:
    ss = 4
    dim = max(16, int(size) * ss)
    img = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = dim / 24.0
    sw = max(2, int(round(1.9 * u)))
    c = color

    def pt(x: float, y: float) -> Tuple[float, float]:
        return (x * u, y * u)

    def box(x1: float, y1: float, x2: float, y2: float) -> Tuple[float, float, float, float]:
        return (x1 * u, y1 * u, x2 * u, y2 * u)

    if kind == "win_min":
        d.line([pt(6, 12), pt(18, 12)], fill=c, width=sw)

    elif kind == "win_max":
        d.rounded_rectangle(
            box(6.2, 6.2, 17.8, 17.8),
            radius=1.5 * u,
            outline=c,
            width=max(2, int(round(1.7 * u))),
        )

    elif kind == "win_close":
        d.line([pt(6.5, 6.5), pt(17.5, 17.5)], fill=c, width=sw)
        d.line([pt(17.5, 6.5), pt(6.5, 17.5)], fill=c, width=sw)

    elif kind == "swap_horiz":
        lw = max(2, int(round(1.9 * u)))
        d.line([pt(5.5, 8.8), pt(18.0, 8.8)], fill=c, width=lw)
        d.line([pt(14.5, 5.4), pt(18.2, 8.8), pt(14.5, 12.2)], fill=c, width=lw, joint="curve")
        d.line([pt(6.0, 15.2), pt(18.5, 15.2)], fill=c, width=lw)
        d.line([pt(9.5, 11.8), pt(5.8, 15.2), pt(9.5, 18.6)], fill=c, width=lw, joint="curve")

    elif kind == "mic":
        d.rounded_rectangle(box(9, 3.5, 15, 13.5), radius=3.0 * u, outline=c, width=sw)
        d.arc(box(6.2, 6.8, 17.8, 17.2), start=0, end=180, fill=c, width=sw)
        d.line([pt(12, 17.2), pt(12, 20.5)], fill=c, width=sw)
        d.line([pt(8.5, 20.5), pt(15.5, 20.5)], fill=c, width=sw)

    elif kind == "history":
        d.ellipse(box(3.2, 3.2, 20.8, 20.8), outline=c, width=sw)
        d.line([pt(12.0, 7.2), pt(12.0, 12.2), pt(15.6, 14.4)], fill=c, width=sw, joint="curve")

    return img.resize((int(size), int(size)), Image.Resampling.LANCZOS)


# RENDERS THE ANODIZED SILVER OUTER BEZEL BACKGROUND.
def render_silver_bezel_texture(width: int, height: int) -> Image.Image:
    w = max(8, int(width))
    h = max(8, int(height))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = 0.58 * (xx / max(1, w - 1)) + 0.42 * (yy / max(1, h - 1))

    stops = np.array([0.0, 0.22, 0.54, 0.78, 1.0], dtype=np.float32)
    r_vals = np.array([255, 213, 151, 186, 244], dtype=np.float32)
    g_vals = np.array([255, 220, 164, 196, 247], dtype=np.float32)
    b_vals = np.array([255, 230, 183, 210, 250], dtype=np.float32)

    r = np.interp(t, stops, r_vals)
    g = np.interp(t, stops, g_vals)
    b = np.interp(t, stops, b_vals)
    a = np.full_like(r, 255.0)

    arr = np.stack([r, g, b, a], axis=-1).clip(0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


# RENDERS THE FROSTED PEARLESCENT LIQUID-GLASS PANE GRADIENT.
def render_liquid_glass_texture(width: int, height: int) -> Image.Image:
    w = max(8, int(width))
    h = max(8, int(height))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = xx / max(1, w - 1)
    ny = yy / max(1, h - 1)

    t = 0.65 * nx + 0.35 * ny
    stops = np.array([0.0, 0.48, 1.0], dtype=np.float32)
    r = np.interp(t, stops, np.array([251, 242, 230], dtype=np.float32))
    g = np.interp(t, stops, np.array([252, 245, 236], dtype=np.float32))
    b = np.interp(t, stops, np.array([254, 250, 244], dtype=np.float32))

    d1 = ((nx - 0.15) / 0.65) ** 2 + ((ny - 0.10) / 0.50) ** 2
    glow1 = np.exp(-2.6 * d1) * 10.0
    r = np.clip(r + glow1, 0, 255)
    g = np.clip(g + glow1, 0, 255)
    b = np.clip(b + glow1, 0, 255)

    d2 = ((nx - 0.85) / 0.60) ** 2 + ((ny - 0.90) / 0.50) ** 2
    cool = np.exp(-2.4 * d2) * 7.0
    r = np.clip(r - cool, 0, 255)
    g = np.clip(g - cool * 0.5, 0, 255)

    a = np.full_like(r, 255.0)
    arr = np.stack([r, g, b, a], axis=-1).clip(0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


# RENDERS A CRISP VERTICAL SILVER-CHROME BAR GRADIENT.
def render_chrome_bar_texture(
    width: int,
    height: int,
    top_rgb: Tuple[int, int, int] = (255, 255, 255),
    mid_rgb: Tuple[int, int, int] = (244, 247, 251),
    bot_rgb: Tuple[int, int, int] = (234, 239, 246),
) -> Image.Image:
    w = max(8, int(width))
    h = max(8, int(height))
    ny = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    stops = np.array([0.0, 0.52, 1.0], dtype=np.float32)

    r = np.interp(ny, stops, np.array([top_rgb[0], mid_rgb[0], bot_rgb[0]], dtype=np.float32))
    g = np.interp(ny, stops, np.array([top_rgb[1], mid_rgb[1], bot_rgb[1]], dtype=np.float32))
    b = np.interp(ny, stops, np.array([top_rgb[2], mid_rgb[2], bot_rgb[2]], dtype=np.float32))

    rgb = np.broadcast_to(np.stack([r, g, b], axis=-1), (h, w, 3)).clip(0, 255).astype(np.uint8)
    alpha = np.full((h, w, 1), 255, dtype=np.uint8)
    return Image.fromarray(np.concatenate([rgb, alpha], axis=-1), mode="RGBA")
"""
DeepNoise UI Assets and Graphic Utilities.
Handles application icon resolution, .ico generation, system tray image generation,
social icon processing, and texture conversion.
"""
import os
import sys
import re
import numpy as np
from typing import Dict, Tuple
from PIL import Image, ImageDraw

if getattr(sys, 'frozen', False):
    APP_DIR = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
else:
    # Project root is two levels up from src/UI/
    APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

ICON_PNG_PATH = os.path.join(APP_DIR, "assets", "images", "deepnoise-icon.png")
ICON_ICO_PATH = os.path.join(APP_DIR, "assets", "images", "deepnoise.ico")


def clean_device_label(name: str) -> str:
    """Format raw audio device name into a clean, human-friendly label."""
    cleaned = name
    for tag in ["(Windows WASAPI)", "(Windows DirectSound)", "(MME)", "(Windows WDM-KS)"]:
        cleaned = cleaned.replace(tag, "")
    # Clean up prefixes like '2- ' or '1- '
    cleaned = re.sub(r'\(\s*\d+-\s*', '(', cleaned)
    cleaned = cleaned.strip()
    if len(cleaned) > 52:
        cleaned = cleaned[:49] + "..."
    return cleaned


def ensure_app_icon_ico():
    """Ensure application .ico exists with multi-resolution sizes from PNG icon."""
    if os.path.exists(ICON_PNG_PATH):
        try:
            if not os.path.exists(ICON_ICO_PATH) or os.path.getmtime(ICON_PNG_PATH) > os.path.getmtime(ICON_ICO_PATH):
                img = Image.open(ICON_PNG_PATH)
                img.save(
                    ICON_ICO_PATH,
                    format='ICO',
                    sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
                )
        except Exception as e:
            print(f"[WARN] Failed to convert icon to ICO: {e}")


def create_tray_icon_image(is_active: bool = False) -> Image.Image:
    """Generate 64x64 icon for Windows notification area / system tray."""
    size = (64, 64)
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))

    if os.path.exists(ICON_PNG_PATH):
        try:
            base_icon = Image.open(ICON_PNG_PATH).convert("RGBA")
            base_icon = base_icon.resize((50, 50), Image.Resampling.LANCZOS)
            canvas.paste(base_icon, (4, 4), mask=base_icon)
        except Exception:
            draw = ImageDraw.Draw(canvas)
            draw.ellipse((6, 6, 58, 58), fill=(245, 247, 250, 240), outline=(215, 222, 232), width=2)
    else:
        draw = ImageDraw.Draw(canvas)
        draw.ellipse((6, 6, 58, 58), fill=(245, 247, 250, 240), outline=(215, 222, 232), width=2)

    # Status indicator dot in bottom-right corner
    draw = ImageDraw.Draw(canvas)
    dot_color = (40, 215, 120, 255) if is_active else (225, 75, 75, 255)
    draw.ellipse((42, 42, 60, 60), fill=dot_color, outline=(255, 255, 255, 255), width=2)
    return canvas


def _image_to_dpg_texture(img: Image.Image) -> list:
    """Convert a PIL RGBA image to a Dear PyGui static texture data list (floats 0-1)."""
    img = img.convert("RGBA")
    raw = img.tobytes()
    data = [b / 255.0 for b in raw]
    return data


def _tight_content_bbox(mask: np.ndarray, min_px: int = 2) -> Tuple[int, int, int, int]:
    """Tight bounding box of dense content, ignoring isolated noise pixels via row/column projections."""
    row_counts = mask.sum(axis=1)
    col_counts = mask.sum(axis=0)
    rows = np.where(row_counts >= min_px)[0]
    cols = np.where(col_counts >= min_px)[0]
    if len(rows) == 0 or len(cols) == 0:
        rows = np.where(row_counts > 0)[0]
        cols = np.where(col_counts > 0)[0]
        if len(rows) == 0 or len(cols) == 0:
            return None
    return int(cols.min()), int(rows.min()), int(cols.max()) + 1, int(rows.max()) + 1


def prepare_social_icon(path: str, kind: str, target_size: int = 24) -> Image.Image:
    """Processes social media icons to remove background artifacts, strip borders, and scale cleanly."""
    im = Image.open(path).convert("RGBA")
    arr = np.array(im)
    if kind == "github":
        # Remove fake checkerboard background and make Octocat clean light silhouette for dark footer
        gray = np.array(im.convert("L"))
        alpha = np.clip((220 - gray.astype(float)) / 70.0 * 255.0, 0, 255).astype(np.uint8)
        arr[:, :, 3] = alpha
        arr[:, :, 0] = 215
        arr[:, :, 1] = 220
        arr[:, :, 2] = 230
        im = Image.fromarray(arr)
        bbox = _tight_content_bbox(alpha > 10)
        if bbox:
            im = im.crop(bbox)
    elif kind == "telegram":
        # Circular Telegram badge: find non-neutral pixels and mask corners to alpha 0
        color_diff = (np.abs(arr[:, :, 0].astype(int) - arr[:, :, 1].astype(int)) > 20) | (
            np.abs(arr[:, :, 1].astype(int) - arr[:, :, 2].astype(int)) > 20
        )
        y_idx, x_idx = np.where(color_diff)
        if len(y_idx) > 0 and len(x_idx) > 0:
            cy = (y_idx.min() + y_idx.max()) / 2.0
            cx = (x_idx.min() + x_idx.max()) / 2.0
            r = max((y_idx.max() - y_idx.min()) / 2.0, (x_idx.max() - x_idx.min()) / 2.0)
            y_grid, x_grid = np.ogrid[:arr.shape[0], :arr.shape[1]]
            dist = np.sqrt((x_grid - cx) ** 2 + (y_grid - cy) ** 2)
            alpha = np.clip((r - dist + 1.0) * 255.0, 0, 255).astype(np.uint8)
            arr[:, :, 3] = alpha
            im = Image.fromarray(arr)
            bbox = (
                max(0, int(cx - r)),
                max(0, int(cy - r)),
                min(arr.shape[1], int(cx + r)),
                min(arr.shape[0], int(cy + r)),
            )
            im = im.crop(bbox)
    elif kind == "tiktok":
        # TikTok note is black-on-white; convert to clean light silhouette for the dark footer
        gray = np.array(im.convert("L"))
        alpha = np.clip((220 - gray.astype(float)) / 70.0 * 255.0, 0, 255).astype(np.uint8)
        arr[:, :, 3] = alpha
        arr[:, :, 0] = 215
        arr[:, :, 1] = 220
        arr[:, :, 2] = 230
        im = Image.fromarray(arr)
        bbox = _tight_content_bbox(alpha > 30)
        if bbox:
            im = im.crop(bbox)
    elif kind == "instagram":
        # Crop transparent margins
        bbox = _tight_content_bbox(arr[:, :, 3] > 0)
        if bbox:
            im = im.crop(bbox)

    # Normalize: scale content so every icon fills the same inner box (uniform size + centered alignment)
    inner = max(1, target_size - 2)
    scale = min(inner / float(im.width), inner / float(im.height))
    new_w = max(1, int(round(im.width * scale)))
    new_h = max(1, int(round(im.height * scale)))
    if (new_w, new_h) != im.size:
        im = im.resize((new_w, new_h), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
    offset = ((target_size - new_w) // 2, (target_size - new_h) // 2)
    canvas.paste(im, offset, mask=im)
    return canvas


def render_ui_icon(
    kind: str,
    size: int = 18,
    color: Tuple[int, int, int, int] = (184, 186, 194, 255),
) -> Image.Image:
    """
    Renders a crisp 4x-supersampled anti-aliased RGBA icon matching the dark UI design.
    """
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

    if kind == "settings":
        import math
        cx, cy = 12.0 * u, 12.0 * u
        outer_r = 7.2 * u
        tooth_r = 9.3 * u
        for i in range(8):
            ang = i * math.pi / 4.0
            x1 = cx + math.cos(ang) * (outer_r - 0.8 * u)
            y1 = cy + math.sin(ang) * (outer_r - 0.8 * u)
            x2 = cx + math.cos(ang) * tooth_r
            y2 = cy + math.sin(ang) * tooth_r
            d.line([(x1, y1), (x2, y2)], fill=c, width=max(2, int(round(2.7 * u))))
        d.ellipse([cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r], outline=c, width=sw)
        inner_r = 3.0 * u
        d.ellipse([cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r], outline=c, width=sw)

    elif kind == "arrow_back":
        d.line([pt(19, 12), pt(5, 12)], fill=c, width=sw)
        d.line([pt(11, 6), pt(5, 12), pt(11, 18)], fill=c, width=sw, joint="curve")

    elif kind == "chevron_right":
        d.line([pt(9, 6), pt(15, 12), pt(9, 18)], fill=c, width=sw, joint="curve")

    elif kind == "win_min":
        d.line([pt(6, 12), pt(18, 12)], fill=c, width=sw)

    elif kind == "win_max":
        d.rounded_rectangle(box(6, 6, 18, 18), radius=1.5 * u, outline=c, width=max(2, int(round(1.7 * u))))

    elif kind == "win_close":
        d.line([pt(6.5, 6.5), pt(17.5, 17.5)], fill=c, width=sw)
        d.line([pt(17.5, 6.5), pt(6.5, 17.5)], fill=c, width=sw)

    elif kind == "tune_badge":
        d.rounded_rectangle(box(1, 1, 23, 23), radius=5.0 * u, fill=(0, 112, 224, 255))
        wc = (255, 255, 255, 255)
        lw = max(2, int(round(1.7 * u)))
        for y_pos, knob_x in [(7.5, 15.0), (12.0, 9.0), (16.5, 14.0)]:
            d.line([pt(5.5, y_pos), pt(18.5, y_pos)], fill=wc, width=lw)
            d.line([pt(knob_x, y_pos - 2.0), pt(knob_x, y_pos + 2.0)], fill=wc, width=max(2, int(round(2.1 * u))))

    elif kind == "check_circle":
        d.ellipse(box(3, 3, 21, 21), outline=c, width=sw)
        d.line([pt(7.8, 12.2), pt(10.8, 15.2), pt(16.4, 9.2)], fill=c, width=sw, joint="curve")

    elif kind == "warn_triangle":
        d.polygon([pt(12, 3.5), pt(21, 19.5), pt(3, 19.5)], outline=c, width=sw)
        d.line([pt(12, 9.5), pt(12, 14.0)], fill=c, width=sw)
        d.ellipse(box(11.1, 16.0, 12.9, 17.8), fill=c)

    elif kind == "mic":
        d.rounded_rectangle(box(9, 3.5, 15, 13.5), radius=3.0 * u, outline=c, width=sw)
        d.arc(box(6.2, 6.8, 17.8, 17.2), start=0, end=180, fill=c, width=sw)
        d.line([pt(12, 17.2), pt(12, 20.5)], fill=c, width=sw)
        d.line([pt(8.5, 20.5), pt(15.5, 20.5)], fill=c, width=sw)

    elif kind == "sliders":
        lw = max(2, int(round(1.8 * u)))
        klw = max(2, int(round(2.1 * u)))
        for x_pos, ky in [(6.5, 14.5), (12.0, 8.5), (17.5, 13.5)]:
            d.line([pt(x_pos, 4.5), pt(x_pos, ky - 2.3)], fill=c, width=lw)
            d.line([pt(x_pos, ky + 2.3), pt(x_pos, 19.5)], fill=c, width=lw)
            d.line([pt(x_pos - 2.3, ky), pt(x_pos + 2.3, ky)], fill=c, width=klw)

    elif kind == "music_note":
        d.line([pt(11, 17), pt(11, 5.5)], fill=c, width=sw)
        d.line([pt(11, 5.5), pt(17.5, 7.2)], fill=c, width=max(2, int(round(2.6 * u))))
        d.ellipse(box(6.8, 14.2, 12.0, 19.2), fill=c)

    elif kind == "power":
        d.arc(box(4.5, 4.5, 19.5, 19.5), start=308, end=232, fill=c, width=sw)
        d.line([pt(12, 3.8), pt(12, 11.8)], fill=c, width=sw)

    elif kind == "headphones":
        d.arc(box(4.2, 4.5, 19.8, 19.5), start=180, end=360, fill=c, width=sw)
        d.rounded_rectangle(box(4.0, 12.2, 7.8, 18.8), radius=1.5 * u, outline=c, width=sw)
        d.rounded_rectangle(box(16.2, 12.2, 20.0, 18.8), radius=1.5 * u, outline=c, width=sw)

    elif kind == "mic_boost":
        d.rounded_rectangle(box(7.5, 3.8, 12.5, 12.8), radius=2.5 * u, outline=c, width=sw)
        d.arc(box(5.0, 6.5, 15.0, 15.5), start=0, end=180, fill=c, width=sw)
        d.line([pt(10, 15.5), pt(10, 19.5)], fill=c, width=sw)
        d.line([pt(7.2, 19.5), pt(12.8, 19.5)], fill=c, width=sw)
        # Boost indicator waves on right
        d.arc(box(14.5, 6.5, 18.5, 11.5), start=300, end=60, fill=c, width=max(2, int(round(1.6 * u))))
        d.arc(box(15.5, 4.5, 21.5, 13.5), start=300, end=60, fill=c, width=max(2, int(round(1.6 * u))))

    elif kind == "equalizer":
        bw = max(2, int(round(2.4 * u)))
        d.line([pt(6.5, 19.0), pt(6.5, 11.5)], fill=c, width=bw)
        d.line([pt(12.0, 19.0), pt(12.0, 5.0)], fill=c, width=bw)
        d.line([pt(17.5, 19.0), pt(17.5, 9.0)], fill=c, width=bw)

    elif kind == "help_circle":
        d.ellipse(box(3.2, 3.2, 20.8, 20.8), outline=c, width=sw)
        d.arc(box(9.0, 6.8, 15.0, 11.8), start=190, end=40, fill=c, width=sw)
        d.line([pt(13.8, 11.2), pt(12.0, 13.5)], fill=c, width=sw)
        d.ellipse(box(11.0, 15.8, 13.0, 17.8), fill=c)

    elif kind == "noise_off":
        d.ellipse(box(3.2, 3.2, 20.8, 20.8), outline=c, width=sw)
        d.line([pt(8.5, 9.5), pt(8.5, 14.5)], fill=c, width=max(2, int(round(1.8 * u))))
        d.line([pt(12.0, 7.2), pt(12.0, 16.8)], fill=c, width=max(2, int(round(1.8 * u))))
        d.line([pt(15.5, 9.5), pt(15.5, 14.5)], fill=c, width=max(2, int(round(1.8 * u))))

    elif kind == "unfold_more":
        d.line([pt(7.5, 9.2), pt(12.0, 4.8), pt(16.5, 9.2)], fill=c, width=sw, joint="curve")
        d.line([pt(7.5, 14.8), pt(12.0, 19.2), pt(16.5, 14.8)], fill=c, width=sw, joint="curve")

    elif kind == "gift":
        # Gift box: lid, body, vertical ribbon, and bow loops above the lid
        d.rounded_rectangle(box(3.4, 8.6, 20.6, 12.2), radius=1.1 * u, outline=c, width=sw)
        d.line([pt(5.4, 12.2), pt(5.4, 20.4)], fill=c, width=sw)
        d.line([pt(18.6, 12.2), pt(18.6, 20.4)], fill=c, width=sw)
        d.line([pt(5.4, 20.4), pt(18.6, 20.4)], fill=c, width=sw)
        d.line([pt(12.0, 8.6), pt(12.0, 20.4)], fill=c, width=sw)
        # Bow: two loops meeting at the knot above the lid
        d.arc(box(5.9, 3.0, 12.0, 9.0), start=65, end=15, fill=c, width=sw)
        d.arc(box(12.0, 3.0, 18.1, 9.0), start=165, end=115, fill=c, width=sw)

    elif kind == "graphic_eq":
        # 5 symmetric vertical waveform bars matching Material's graphic_eq
        bar_r = 0.9 * u
        bars = [
            (4.5, 10.0, 14.0),
            (8.25, 6.5, 17.5),
            (12.0, 3.5, 20.5),
            (15.75, 6.5, 17.5),
            (19.5, 10.0, 14.0),
        ]
        for bx, y1, y2 in bars:
            d.rounded_rectangle(
                box(bx - 0.9, y1, bx + 0.9, y2),
                radius=bar_r,
                fill=c,
            )

    return img.resize((int(size), int(size)), Image.Resampling.LANCZOS)

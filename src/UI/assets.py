"""
DeepNoise UI Assets and Graphic Utilities.
Handles application icon resolution, .ico generation, system tray image generation,
social icon processing, and texture conversion.
"""
import os
import sys
import re
import numpy as np
from PIL import Image, ImageDraw

if getattr(sys, 'frozen', False):
    APP_DIR = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
else:
    # Project root is two levels up from src/UI/
    APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

ICON_PNG_PATH = os.path.join(APP_DIR, "deepnoise-icon.png")
ICON_ICO_PATH = os.path.join(APP_DIR, "deepnoise.ico")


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


def prepare_social_icon(path: str, kind: str, target_size: int = 24) -> Image.Image:
    """Processes social media icons to remove background artifacts, strip borders, and scale cleanly."""
    im = Image.open(path).convert("RGBA")
    arr = np.array(im)
    if kind == "github":
        # Remove fake checkerboard background and make Octocat clean dark silhouette
        gray = np.array(im.convert("L"))
        alpha = np.clip((220 - gray.astype(float)) / 70.0 * 255.0, 0, 255).astype(np.uint8)
        arr[:, :, 3] = alpha
        arr[:, :, 0] = 35
        arr[:, :, 1] = 45
        arr[:, :, 2] = 65
        im = Image.fromarray(arr)
        mask = alpha > 10
        if mask.any():
            y, x = np.where(mask)
            im = im.crop((x.min(), y.min(), x.max(), y.max()))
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
        # Remove white outer corners around the circular badge
        is_bg = (arr[:, :, 0] > 220) & (arr[:, :, 1] > 220) & (arr[:, :, 2] > 220)
        arr[is_bg, 3] = 0
        im = Image.fromarray(arr)
        mask = arr[:, :, 3] > 10
        if mask.any():
            y, x = np.where(mask)
            im = im.crop((x.min(), y.min(), x.max(), y.max()))
    elif kind == "instagram":
        # Crop transparent margins
        mask = arr[:, :, 3] > 0
        if mask.any():
            y, x = np.where(mask)
            im = im.crop((x.min(), y.min(), x.max(), y.max()))

    im.thumbnail((target_size, target_size), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
    offset = ((target_size - im.width) // 2, (target_size - im.height) // 2)
    canvas.paste(im, offset, mask=im)
    return canvas

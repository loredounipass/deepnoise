"""
DeepNoise UI Layout Textures Mixin.
Loads static textures (app icon, social icons, vector UI icons) and builds
the shared card icon well used by card subheaders.
"""

import os

import dearpygui.dearpygui as dpg

from .assets import (
    APP_DIR,
    ICON_PNG_PATH,
    _image_to_dpg_texture,
    prepare_social_icon,
    render_ui_icon,
)

class LayoutTexturesMixin:
    """Mixin for layout texture loading and shared icon-well construction."""

    def _load_textures(self):
        """Loads static textures for app icon, social footer icons, and dark UI vector icons."""
        self.has_icon_texture = False
        if os.path.exists(ICON_PNG_PATH):
            try:
                iw, ih, ic, idata = dpg.load_image(ICON_PNG_PATH)
                with dpg.texture_registry(show=False):
                    dpg.add_static_texture(width=iw, height=ih, default_value=idata, tag="app_icon_texture")
                self.has_icon_texture = True
            except Exception as e:
                print(f"[WARN] Failed to load icon texture: {e}")

        # USDT donation logo texture (Donations view)
        self.has_usdt_texture = False
        usdt_path = os.path.join(APP_DIR, "assets", "images", "usdt.png")
        if os.path.exists(usdt_path):
            try:
                iw, ih, ic, idata = dpg.load_image(usdt_path)
                with dpg.texture_registry(show=False):
                    dpg.add_static_texture(width=iw, height=ih, default_value=idata, tag="usdt_logo_texture")
                self.has_usdt_texture = True
            except Exception as e:
                print(f"[WARN] Failed to load USDT logo texture: {e}")

        # Donation QR code texture (Donations view) — pre-generated static asset,
        # encodes the USDT wallet address. No runtime QR library required.
        self.has_donations_qr_texture = False
        qr_path = os.path.join(APP_DIR, "assets", "images", "donations-qr.png")
        if os.path.exists(qr_path):
            try:
                iw, ih, ic, idata = dpg.load_image(qr_path)
                with dpg.texture_registry(show=False):
                    dpg.add_static_texture(width=iw, height=ih, default_value=idata, tag="donations_qr_texture")
                self.has_donations_qr_texture = True
            except Exception as e:
                print(f"[WARN] Failed to load donation QR texture: {e}")

        # Social icon textures (preserved from root assets)
        self.social_textures = {}
        icon_dim = self.s(22)
        social_assets = {
            "github": ("icon_github", os.path.join(APP_DIR, "assets", "images", "github.jfif")),
            "telegram": ("icon_telegram", os.path.join(APP_DIR, "assets", "images", "telegram.jpg")),
            "tiktok": ("icon_tiktok", os.path.join(APP_DIR, "assets", "images", "tiktok.avif")),
            "instagram": ("icon_instagram", os.path.join(APP_DIR, "assets", "images", "instagram.webp")),
        }
        for kind, (tag, path) in social_assets.items():
            try:
                if not os.path.exists(path):
                    print(f"[WARN] Social icon not found: {path}")
                    continue
                icon_img = prepare_social_icon(path, kind, icon_dim)
                data = _image_to_dpg_texture(icon_img)
                w, h = icon_img.size
                with dpg.texture_registry(show=False):
                    dpg.add_static_texture(width=w, height=h, default_value=data, tag=tag)
                self.social_textures[kind] = tag
            except Exception as e:
                print(f"[WARN] Failed to load {kind} icon texture: {e}")

        # Supersampled dark-theme UI icons
        # Note: toggle row icons (sliders, music, power) use white base so draw_image can tint ON/OFF cleanly
        ui_icon_specs = [
            ("ui_icon_settings", "settings", self.s(14), (184, 186, 194, 255)),
            ("ui_icon_back", "arrow_back", self.s(16), (210, 214, 222, 255)),
            ("ui_icon_tune_badge", "tune_badge", self.s(26), (255, 255, 255, 255)),
            ("ui_icon_win_min", "win_min", self.s(13), (184, 186, 194, 255)),
            ("ui_icon_win_max", "win_max", self.s(13), (184, 186, 194, 255)),
            ("ui_icon_win_close", "win_close", self.s(13), (196, 198, 206, 255)),
            ("ui_icon_check_green", "check_circle", self.s(16), (126, 226, 168, 255)),
            ("ui_icon_warn_amber", "warn_triangle", self.s(16), (255, 196, 107, 255)),
            ("ui_icon_mic", "mic", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_mic_white", "mic", self.s(17), (255, 255, 255, 255)),
            ("ui_icon_sliders", "sliders", self.s(15), (255, 255, 255, 255)),
            ("ui_icon_music", "music_note", self.s(15), (255, 255, 255, 255)),
            ("ui_icon_power", "power", self.s(15), (255, 255, 255, 255)),
            ("ui_icon_headphones", "headphones", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_headphones_white", "headphones", self.s(17), (255, 255, 255, 255)),
            ("ui_icon_boost", "mic_boost", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_eq", "equalizer", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_help", "help_circle", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_noise_off", "noise_off", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_chevron_right", "chevron_right", self.s(13), (255, 255, 255, 255)),
            ("ui_icon_unfold_more", "unfold_more", self.s(16), (184, 186, 194, 255)),
            ("ui_icon_gift", "gift", self.s(14), (184, 186, 194, 255)),
            ("ui_icon_ai_asr", "graphic_eq", self.s(14), (170, 199, 255, 255)),
        ]
        with dpg.texture_registry(show=False):
            for tex_tag, kind, sz, col in ui_icon_specs:
                try:
                    img = render_ui_icon(kind, sz, col)
                    data = _image_to_dpg_texture(img)
                    dpg.add_static_texture(width=img.width, height=img.height, default_value=data, tag=tex_tag)
                except Exception as e:
                    print(f"[WARN] Failed to generate UI icon {tex_tag}: {e}")

    def _add_card_icon_well(self, icon_tex_tag: str, tag_prefix: str):
        """Adds a crisp 24x24 dark rounded icon well for card subheader titles."""
        box_dim = self.s(24)
        with dpg.drawlist(width=box_dim, height=box_dim, tag=f"{tag_prefix}_well_dl"):
            dpg.draw_rectangle(
                (0, 0),
                (box_dim, box_dim),
                rounding=self.s(5),
                fill=(42, 45, 53, 245),
                color=(68, 72, 84, 215),
            )
            if dpg.does_item_exist(icon_tex_tag):
                pad = self.s(4.5)
                dpg.draw_image(icon_tex_tag, (pad, pad), (box_dim - pad, box_dim - pad))

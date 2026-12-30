"""
AI ASR UI Layout - static texture generation.

Generates the vector icons and scalable gradient / liquid-glass surfaces used by
the anodized-silver chassis. Split verbatim out of the original ``layout`` module.
"""

import dearpygui.dearpygui as dpg

from PIL import Image

from .assets import (
    image_to_dpg_texture,
    render_asr_icon,
    render_chrome_bar_texture,
    render_liquid_glass_texture,
    render_silver_bezel_texture,
)


class LayoutTexturesMixin:
    """Loads and registers the static icon & gradient textures."""

    def _load_textures(self):
        """Generates static vector icons and scalable gradient textures for any window size."""
        icon_specs = [
            ("asr_icon_win_min", "win_min", self.s(13), (90, 99, 114, 255)),
            ("asr_icon_win_max", "win_max", self.s(13), (90, 99, 114, 255)),
            ("asr_icon_win_close", "win_close", self.s(13), (90, 99, 114, 255)),
            ("asr_icon_swap", "swap_horiz", self.s(17), (20, 24, 32, 255)),
            ("asr_icon_mic_blue", "mic", self.s(16), (0, 102, 204, 255)),
            ("asr_icon_history", "history", self.s(15), (90, 99, 114, 255)),
            ("asr_icon_history_ink", "history", self.s(15), (20, 24, 32, 255)),
        ]
        surface_specs = [
            ("asr_tex_bezel", render_silver_bezel_texture(1280, 900)),
            ("asr_tex_title_chrome", render_chrome_bar_texture(1280, 64)),
            ("asr_tex_lang_chrome", render_chrome_bar_texture(1280, 80)),
            (
                "asr_tex_footer_chrome",
                render_chrome_bar_texture(
                    1280,
                    48,
                    top_rgb=(238, 241, 245),
                    mid_rgb=(231, 235, 241),
                    bot_rgb=(221, 226, 232),
                ),
            ),
            ("asr_tex_left_glass", render_liquid_glass_texture(800, 700)),
            ("asr_tex_right_glass", render_liquid_glass_texture(800, 700)),
            ("asr_tex_divider", Image.new("RGBA", (4, 4), (195, 202, 212, 255))),
            ("asr_tex_divider_soft", Image.new("RGBA", (4, 4), (195, 202, 212, 165))),
        ]

        with dpg.texture_registry(show=False):
            for tag, kind, sz, col in icon_specs:
                img = render_asr_icon(kind, sz, col)
                dpg.add_static_texture(
                    width=img.width,
                    height=img.height,
                    default_value=image_to_dpg_texture(img),
                    tag=tag,
                )
            for tag, img in surface_specs:
                dpg.add_static_texture(
                    width=img.width,
                    height=img.height,
                    default_value=image_to_dpg_texture(img),
                    tag=tag,
                )

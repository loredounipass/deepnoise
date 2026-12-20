"""
DeepNoise UI Layout Chrome Mixin.
Builds the shared window chrome: telemetry status bar, attribution footer
with social links, and the window controls capsule.
"""

import os
import webbrowser

import dearpygui.dearpygui as dpg

from .assets import APP_DIR

def _open_social_link(url: str):
    """Builds a DPG-safe callback that opens the given URL.

    DPG invokes callbacks with (sender, app_data, user_data), so a lambda
    parameter named like the captured URL would be shadowed by user_data=None.
    """
    def _callback(sender, app_data, user_data=None):
        webbrowser.open(url)
    return _callback

class LayoutChromeMixin:
    """Mixin for shared layout chrome: status bar, footer, and window controls."""

    def _build_status_bar(self, suffix: str):
        """Builds the recessed telemetry status bar shared by Main and Settings views."""
        pill_tag = f"status_pill{suffix}"
        with dpg.child_window(
            tag=pill_tag,
            width=-1,
            height=self.s(36),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            with dpg.table(
                tag=f"status_table{suffix}",
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerV=False,
                borders_innerH=False,
                borders_outerH=False,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(44))
                with dpg.table_row():
                    with dpg.group(horizontal=True, tag=f"status_pill{suffix}_row"):
                        with dpg.drawlist(width=self.s(16), height=self.s(20)):
                            dpg.draw_circle((self.s(8), self.s(11)), self.s(6.5), fill=(142, 145, 155, 65), color=(142, 145, 155, 65), tag=f"status_dot{suffix}_halo")
                            dpg.draw_circle((self.s(8), self.s(11)), self.s(4), fill=(142, 145, 155, 255), color=(142, 145, 155, 255), tag=f"status_dot{suffix}_inner")
                        with dpg.group(tag=f"status_txt_wrap{suffix}"):
                            dpg.add_spacer(height=self.s(2))
                            dpg.add_text("Ready • Default Mic Routing ON", tag=f"status_text{suffix}", color=[184, 186, 194])
                        dpg.bind_item_theme(f"status_txt_wrap{suffix}", self.theme_status_text_group)
                    dpg.bind_item_theme(f"status_pill{suffix}_row", self.theme_footer_row)

                    # Right 3-dash telemetry capsule badge
                    pw, ph = self.s(42), self.s(22)
                    with dpg.drawlist(width=pw, height=ph, tag=f"telemetry_pill{suffix}"):
                        dpg.draw_rectangle(
                            (0, 1),
                            (pw, ph - 1),
                            rounding=self.s(5),
                            fill=(26, 28, 34, 245),
                            color=(62, 66, 77, 200),
                        )
                        cy = ph / 2.0
                        bh = self.s(1.6)
                        dpg.draw_rectangle((self.s(6), cy - bh), (self.s(17), cy + bh), rounding=bh, fill=(116, 120, 132, 235), color=(116, 120, 132, 235))
                        dpg.draw_rectangle((self.s(20), cy - bh), (self.s(28), cy + bh), rounding=bh, fill=(134, 138, 150, 245), color=(134, 138, 150, 245))
                        dpg.draw_rectangle((self.s(31), cy - bh), (self.s(36), cy + bh), rounding=bh, fill=(150, 154, 166, 255), color=(150, 154, 166, 255))
        dpg.bind_item_theme(f"status_table{suffix}", self.theme_table_vflush)
        dpg.bind_item_theme(pill_tag, self.theme_status_pill)

    def _build_footer_bar(self, parent_suffix: str = ""):
        """Builds the attribution and social links footer matching existing logos."""
        row_tag = f"footer_sponsor_row{parent_suffix}"
        creator_tag = f"footer_creator_text{parent_suffix}"
        follow_tag = f"footer_follow_text{parent_suffix}"
        footer_bar_tag = f"footer_bar{parent_suffix}"

        with dpg.child_window(
            tag=footer_bar_tag,
            width=-1,
            height=self.s(44),
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            with dpg.table(
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerV=False,
                borders_innerH=False,
                borders_outerH=False,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(214))
                with dpg.table_row():
                    with dpg.group(tag=f"footer_left_grp{parent_suffix}"):
                        dpg.add_spacer(height=self.s(4))
                        dpg.add_text("Created by loredounipass", color=[164, 168, 178], tag=creator_tag)
                    dpg.bind_item_theme(f"footer_left_grp{parent_suffix}", self.theme_status_text_group)

                    with dpg.group(horizontal=True, tag=row_tag):
                        with dpg.group(tag=f"footer_follow_wrap{parent_suffix}"):
                            dpg.add_spacer(height=self.s(4))
                            dpg.add_text("Follow Me", color=[164, 168, 178], tag=follow_tag)
                        dpg.bind_item_theme(f"footer_follow_wrap{parent_suffix}", self.theme_status_text_group)
                        btn_dim = self.s(22)

                        social_links = [
                            ("github", "icon_github", "https://github.com/loredounipass", "GitHub — click here"),
                            ("telegram", "icon_telegram", "https://t.me/deepnoisesupport", "Telegram Support — click here"),
                            ("tiktok", "icon_tiktok", "https://www.tiktok.com/@erickcedeno00", "TikTok — click here"),
                            ("instagram", "icon_instagram", "https://www.instagram.com/crypto_society00/?hl=en", "Instagram — click here"),
                        ]
                        for kind, tex, url, tip in social_links:
                            btag = f"footer_{kind}_btn{parent_suffix}"
                            if kind in self.social_textures:
                                dpg.add_image_button(
                                    tex,
                                    callback=_open_social_link(url),
                                    tag=btag,
                                    width=btn_dim,
                                    height=btn_dim,
                                )
                                dpg.bind_item_theme(btag, self.theme_icon_btn)
                                with dpg.tooltip(parent=btag):
                                    dpg.add_text(tip)
                            else:
                                dpg.add_button(
                                    label=kind.capitalize(),
                                    callback=_open_social_link(url),
                                    tag=btag,
                                    width=self.s(46),
                                    height=self.s(22),
                                )
                                dpg.bind_item_theme(btag, self.theme_icon_btn)

                    dpg.bind_item_theme(row_tag, self.theme_footer_row)

        dpg.bind_item_theme(footer_bar_tag, self.theme_footer_bar)
        if self.font_small:
            dpg.bind_item_font(creator_tag, self.font_small)
            dpg.bind_item_font(follow_tag, self.font_small)

    def _build_window_controls(self, suffix: str):
        """Builds the recessed window controls capsule [- □ ×] matching the header design."""
        pill_tag = f"win_ctrl_pill{suffix}"
        btn_dim = self.s(13)
        with dpg.child_window(
            tag=pill_tag,
            width=self.s(86),
            height=self.s(29),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            with dpg.group(horizontal=True, tag=f"win_ctrl_grp{suffix}"):
                b_min = dpg.add_image_button(
                    "ui_icon_win_min",
                    callback=lambda: self.minimize_to_tray(),
                    tag=f"btn_win_min{suffix}",
                    width=btn_dim,
                    height=btn_dim,
                )
                dpg.bind_item_theme(b_min, self.theme_win_ctrl_btn)

                b_max = dpg.add_image_button(
                    "ui_icon_win_max",
                    callback=lambda: None,
                    tag=f"btn_win_max{suffix}",
                    width=btn_dim,
                    height=btn_dim,
                )
                dpg.bind_item_theme(b_max, self.theme_win_ctrl_btn)

                b_cls = dpg.add_image_button(
                    "ui_icon_win_close",
                    callback=lambda: self.minimize_to_tray(),
                    tag=f"btn_win_close{suffix}",
                    width=btn_dim,
                    height=btn_dim,
                )
                dpg.bind_item_theme(b_cls, self.theme_win_close_btn)
        dpg.bind_item_theme(pill_tag, self.theme_win_ctrl_pill)

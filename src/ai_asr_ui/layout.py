"""
AI ASR UI Layout Mixin.
Constructs and dynamically relayouts the resizable anodized-silver
iPhone-5 liquid-glass dual-pane window UI.

Background gradients use `dpg.add_image` (which never blocks mouse clicks)
inside opaque silver/glass `window`/`child_window` containers, while small
isolated `drawlist` widgets (capsule toggle+mic, ASR Ready pill, dividers)
live in dedicated non-overlapping containers so every button works cleanly.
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


class AIAsrLayoutMixin:
    """Mixin for AI ASR UI texture loading, initial layout, and live resize reflow."""

    def _compute_layout_metrics(self, vp_w: int, vp_h: int) -> dict:
        """Computes exact pixel geometry for the bezel, chrome bars, panes, and footer."""
        bezel_pad = self.s(4)
        shell_w = max(self.s(300), vp_w - 2 * bezel_pad)
        shell_h = max(self.s(260), vp_h - 2 * bezel_pad)
        inner_w = shell_w - 2

        title_h = self.s(44)
        lang_h = self.s(54)
        footer_h = self.s(30)
        pane_h = max(self.s(140), shell_h - 2 - title_h - lang_h - footer_h - 3)

        left_w = inner_w // 2
        right_w = inner_w - left_w - 1

        y_title = 1
        y_div1 = y_title + title_h
        y_lang = y_div1 + 1
        y_div2 = y_lang + lang_h
        y_panes = y_div2 + 1
        y_div3 = y_panes + pane_h
        y_footer = y_div3 + 1

        return {
            "vp_w": vp_w,
            "vp_h": vp_h,
            "bezel_pad": bezel_pad,
            "shell_w": shell_w,
            "shell_h": shell_h,
            "inner_w": inner_w,
            "title_h": title_h,
            "lang_h": lang_h,
            "footer_h": footer_h,
            "pane_h": pane_h,
            "left_w": left_w,
            "right_w": right_w,
            "y_title": y_title,
            "y_div1": y_div1,
            "y_lang": y_lang,
            "y_div2": y_div2,
            "y_panes": y_panes,
            "y_div3": y_div3,
            "y_footer": y_footer,
        }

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

    def _build_layout(self, m: dict):
        """Constructs the complete silver anodized AI ASR UI hierarchy."""
        self._metrics = m
        self._last_vp_size = (m["vp_w"], m["vp_h"])
        self._alignment_settled = False

        with dpg.window(
            tag="asr_main_window",
            no_title_bar=True,
            no_resize=True,
            no_move=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            # 1. Outer anodized silver bezel background (non-blocking image)
            dpg.add_image(
                "asr_tex_bezel",
                pos=[0, 0],
                width=m["vp_w"],
                height=m["vp_h"],
                tag="asr_bezel_img",
            )

            # 2. Liquid-glass inner chassis shell
            pad = m["bezel_pad"]
            with dpg.child_window(
                tag="asr_inner_shell",
                pos=[pad, pad],
                width=m["shell_w"],
                height=m["shell_h"],
                border=True,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
            ):
                self._build_title_bar(m)
                self._add_h_divider("asr_div_1", 1, m["y_div1"], m["inner_w"])
                self._build_language_bar(m)
                self._add_h_divider("asr_div_2", 1, m["y_div2"], m["inner_w"])
                self._build_dual_panes(m)
                self._add_h_divider("asr_div_3", 1, m["y_div3"], m["inner_w"])
                self._build_footer_bar(m)
                self._build_history_overlay(m)

            dpg.bind_item_theme("asr_inner_shell", self.theme_asr_shell)

        dpg.bind_item_theme("asr_main_window", self.theme_asr_root)

        # Front overlay drawlist for the left-pane editor selection & blinking caret
        with dpg.viewport_drawlist(front=True, tag="asr_caret_overlay"):
            with dpg.draw_layer(tag="asr_sel_layer"):
                pass
            dpg.draw_line(
                (0, 0),
                (0, 1),
                color=(20, 24, 32, 255),
                thickness=max(1.5, float(self.s(1.4))),
                tag="asr_caret_line",
                show=False,
            )

    def _add_h_divider(self, tag: str, x_pos: int, y_pos: int, width: int, soft: bool = False):
        """Draws a razor-sharp 1px horizontal divider image (avoids ImGui child min-height)."""
        tex = "asr_tex_divider_soft" if soft else "asr_tex_divider"
        dpg.add_image(tex, pos=[x_pos, y_pos], width=max(1, width), height=1, tag=tag)

    def _compute_title_positions(self, m: dict) -> dict:
        w = m["inner_w"]
        h = m["title_h"]
        right_pad = self.s(14)
        btn_sz = self.s(26)
        btn_gap = self.s(5)
        btn_y = (h - btn_sz) // 2

        x_close = w - right_pad - btn_sz
        x_max = x_close - btn_gap - btn_sz
        x_min = x_max - btn_gap - btn_sz
        x_history = x_min - self.s(8) - btn_sz

        pill_w = self.s(80)
        pill_h = self.s(22)
        pill_x = x_history - self.s(8) - pill_w
        pill_y = (h - pill_h) // 2
        return {
            "x_close": x_close,
            "x_max": x_max,
            "x_min": x_min,
            "x_history": x_history,
            "btn_y": btn_y,
            "pill_x": pill_x,
            "pill_y": pill_y,
            "pill_w": pill_w,
            "pill_h": pill_h,
        }

    def _build_title_bar(self, m: dict):
        """Builds the anodized silver enterprise title bar with ASR Ready pill and window controls."""
        w = m["inner_w"]
        h = m["title_h"]
        tp = self._compute_title_positions(m)

        with dpg.child_window(
            tag="asr_title_bar",
            pos=[1, m["y_title"]],
            width=w,
            height=h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            dpg.add_image("asr_tex_title_chrome", pos=[0, 0], width=w, height=h, tag="asr_title_bg")

            dpg.add_text(
                "deepnoise asr",
                tag="asr_title_text",
                pos=[self.s(16), (h - self.s(16)) // 2],
                color=(20, 24, 32, 255),
            )
            if self.font_title:
                dpg.bind_item_font("asr_title_text", self.font_title)

            # Isolated ASR Ready pill container (does not overlap buttons)
            px, py, pw, ph = tp["pill_x"], tp["pill_y"], tp["pill_w"], tp["pill_h"]
            with dpg.child_window(
                tag="asr_ready_pill_wrap",
                pos=[px, py],
                width=pw,
                height=ph,
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
            ):
                with dpg.drawlist(width=pw, height=ph, tag="asr_ready_pill_dl"):
                    dpg.draw_rectangle(
                        (0, 0),
                        (pw, ph),
                        rounding=ph / 2.0,
                        fill=(246, 248, 252, 255),
                        color=(195, 202, 212, 255),
                        tag="asr_ready_pill_rect",
                    )
                    dpg.draw_circle(
                        (self.s(11), ph / 2.0),
                        self.s(3.0),
                        fill=(0, 102, 204, 255),
                        color=(0, 102, 204, 255),
                        tag="asr_ready_pill_dot",
                    )
                dpg.add_text(
                    "ASR Ready",
                    tag="asr_ready_text",
                    pos=[self.s(18), (ph - self.s(14)) // 2],
                    color=(20, 24, 32, 255),
                )
                if self.font_label_bold:
                    dpg.bind_item_font("asr_ready_text", self.font_label_bold)
            dpg.bind_item_theme("asr_ready_pill_wrap", self.theme_asr_chrome_bar)

            icon_sz = self.s(14)
            b_min = dpg.add_image_button(
                "asr_icon_win_min",
                pos=[tp["x_min"], tp["btn_y"]],
                width=icon_sz,
                height=icon_sz,
                callback=self.minimize_window,
                tag="btn_asr_min",
            )
            dpg.bind_item_theme(b_min, self.theme_asr_pill_btn)

            b_max = dpg.add_image_button(
                "asr_icon_win_max",
                pos=[tp["x_max"], tp["btn_y"]],
                width=icon_sz,
                height=icon_sz,
                callback=self.toggle_maximize_window,
                tag="btn_asr_max",
            )
            dpg.bind_item_theme(b_max, self.theme_asr_pill_btn)

            b_cls = dpg.add_image_button(
                "asr_icon_win_close",
                pos=[tp["x_close"], tp["btn_y"]],
                width=icon_sz,
                height=icon_sz,
                callback=self.close_window,
                tag="btn_asr_close",
            )
            dpg.bind_item_theme(b_cls, self.theme_asr_close_btn)

            hist_icon_sz = self.s(15)
            b_hist = dpg.add_image_button(
                "asr_icon_history",
                pos=[tp["x_history"], tp["btn_y"]],
                width=hist_icon_sz,
                height=hist_icon_sz,
                callback=self.toggle_history,
                tag="btn_asr_history",
            )
            dpg.bind_item_theme(b_hist, self.theme_asr_history_btn)
            with dpg.tooltip(parent="btn_asr_history", tag="asr_history_tooltip"):
                dpg.add_text("History", tag="asr_history_tooltip_txt")
                if self.font_label_bold:
                    dpg.bind_item_font("asr_history_tooltip_txt", self.font_label_bold)
            dpg.bind_item_theme("asr_history_tooltip", self.theme_asr_tooltip)

        dpg.bind_item_theme("asr_title_bar", self.theme_asr_chrome_bar)

    def _compute_lang_positions(self, m: dict) -> dict:
        w = m["inner_w"]
        h = m["lang_h"]
        pad_x = self.s(22)
        gap = self.s(12)

        swap_sz = self.s(34)
        swap_x = (w - swap_sz) // 2
        swap_y = (h - swap_sz) // 2

        sel_h = self.s(32)
        sel_y = (h - sel_h) // 2
        left_sel_w = max(self.s(80), swap_x - pad_x - gap)
        right_sel_x = swap_x + swap_sz + gap
        right_sel_w = max(self.s(80), w - pad_x - right_sel_x)
        return {
            "pad_x": pad_x,
            "swap_x": swap_x,
            "swap_y": swap_y,
            "sel_y": sel_y,
            "sel_h": sel_h,
            "left_sel_w": left_sel_w,
            "right_sel_x": right_sel_x,
            "right_sel_w": right_sel_w,
        }

    def _build_language_bar(self, m: dict):
        """Builds the language selector bar with Source, Swap button, and Target."""
        w = m["inner_w"]
        h = m["lang_h"]
        lp = self._compute_lang_positions(m)

        with dpg.child_window(
            tag="asr_lang_bar",
            pos=[1, m["y_lang"]],
            width=w,
            height=h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            dpg.add_image("asr_tex_lang_chrome", pos=[0, 0], width=w, height=h, tag="asr_lang_bg")

            dpg.add_button(
                label="English",
                pos=[lp["pad_x"], lp["sel_y"]],
                width=lp["left_sel_w"],
                height=lp["sel_h"],
                callback=self.on_asr_lang_source_clicked,
                tag="btn_asr_source_lang",
            )
            dpg.bind_item_theme("btn_asr_source_lang", self.theme_asr_lang_btn)
            if self.font_semibold_md:
                dpg.bind_item_font("btn_asr_source_lang", self.font_semibold_md)

            swap_icon_sz = self.s(18)
            b_swap = dpg.add_image_button(
                "asr_icon_swap",
                pos=[lp["swap_x"], lp["swap_y"]],
                width=swap_icon_sz,
                height=swap_icon_sz,
                callback=self.on_asr_lang_swap_clicked,
                tag="btn_asr_swap_lang",
            )
            dpg.bind_item_theme(b_swap, self.theme_asr_swap_btn)

            dpg.add_button(
                label="Spanish",
                pos=[lp["right_sel_x"], lp["sel_y"]],
                width=lp["right_sel_w"],
                height=lp["sel_h"],
                callback=self.on_asr_lang_target_clicked,
                tag="btn_asr_target_lang",
            )
            dpg.bind_item_theme("btn_asr_target_lang", self.theme_asr_lang_btn)
            if self.font_semibold_md:
                dpg.bind_item_font("btn_asr_target_lang", self.font_semibold_md)

        dpg.bind_item_theme("asr_lang_bar", self.theme_asr_chrome_bar)

    def _compute_left_controls_geom(self, left_w: int, pane_h: int) -> dict:
        ctrl_h = self.s(54)
        div_y = pane_h - ctrl_h
        cap_w = self.s(88)
        cap_h = self.s(36)
        cap_x = self.s(16)
        cap_y = div_y + (ctrl_h - cap_h) // 2

        sw_w = self.s(44)
        sw_h = self.s(26)
        sw_x = cap_x + self.s(4)
        sw_y = cap_y + (cap_h - sw_h) // 2

        thumb_r = self.s(10.5)
        thumb_cx_on = sw_x + sw_w - sw_h / 2.0
        thumb_cx_off = sw_x + sw_h / 2.0
        thumb_cy = sw_y + sw_h / 2.0

        mic_cx = sw_x + sw_w + self.s(19)
        mic_cy = cap_y + cap_h / 2.0
        mic_sz = self.s(16)
        return {
            "ctrl_h": ctrl_h,
            "div_y": div_y,
            "cap_w": cap_w,
            "cap_h": cap_h,
            "cap_x": cap_x,
            "cap_y": cap_y,
            "sw_w": sw_w,
            "sw_h": sw_h,
            "sw_x": sw_x,
            "sw_y": sw_y,
            "thumb_r": thumb_r,
            "thumb_cx": thumb_cx_on,
            "thumb_cx_on": thumb_cx_on,
            "thumb_cx_off": thumb_cx_off,
            "thumb_cy": thumb_cy,
            "mic_cx": mic_cx,
            "mic_cy": mic_cy,
            "mic_sz": mic_sz,
            # Non-overlapping split X inside the capsule (between switch and mic)
            "cap_split_x": (sw_x - cap_x) + sw_w + self.s(2),
            "sw_hit_x": sw_x - self.s(2),
            "sw_hit_w": sw_w + self.s(4),
            "mic_hit_x": mic_cx - self.s(16),
            "mic_hit_w": self.s(32),
        }

    def _on_capsule_clicked(self, sender=None, app_data=None):
        """Routes clicks on the bottom-left capsule to the toggle switch or mic button."""
        if not dpg.does_item_exist("asr_left_ctrl_dl"):
            return
        try:
            mx = dpg.get_mouse_pos(local=False)[0]
            rmin_x = dpg.get_item_rect_min("asr_left_ctrl_dl")[0]
            local_x = mx - rmin_x
            m = self._metrics
            cg = self._compute_left_controls_geom(m["left_w"], m["pane_h"])
            if local_x <= cg["cap_split_x"]:
                self.on_asr_switch_clicked(sender, app_data)
            else:
                self.on_asr_mic_clicked(sender, app_data)
        except Exception:
            pass

    def _build_dual_panes(self, m: dict):
        """Builds the dual frosted liquid-glass panes with interactive capsule & divider."""
        left_w = m["left_w"]
        right_w = m["right_w"]
        pane_h = m["pane_h"]
        div_x = 1 + left_w
        right_x = div_x + 1
        cg = self._compute_left_controls_geom(left_w, pane_h)

        # Left Pane: Frosted glass image + crisp 1px divider + interactive capsule + editable input + Clear ×
        with dpg.child_window(
            tag="asr_left_pane",
            pos=[1, m["y_panes"]],
            width=left_w,
            height=pane_h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            dpg.add_image("asr_tex_left_glass", pos=[0, 0], width=left_w, height=pane_h, tag="asr_left_bg")

            self._add_h_divider(
                "asr_left_ctrl_div",
                self.s(16),
                cg["div_y"],
                max(10, left_w - self.s(32)),
                soft=True,
            )

            # Isolated capsule container hosting the interactive toggle + mic drawlist
            with dpg.child_window(
                tag="asr_cap_wrap",
                pos=[cg["cap_x"], cg["cap_y"]],
                width=cg["cap_w"],
                height=cg["cap_h"],
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
            ):
                sw_lx = cg["sw_x"] - cg["cap_x"]
                sw_ly = cg["sw_y"] - cg["cap_y"]
                thumb_lcx = cg["thumb_cx_off"] - cg["cap_x"]
                thumb_lcy = cg["thumb_cy"] - cg["cap_y"]
                mic_lcx = cg["mic_cx"] - cg["cap_x"]
                mic_lcy = cg["mic_cy"] - cg["cap_y"]
                ms = cg["mic_sz"] / 2.0

                with dpg.drawlist(width=cg["cap_w"], height=cg["cap_h"], tag="asr_left_ctrl_dl"):
                    dpg.draw_rectangle(
                        (0, 0),
                        (cg["cap_w"], cg["cap_h"]),
                        rounding=cg["cap_h"] / 2.0,
                        fill=(243, 246, 250, 255),
                        color=(195, 202, 212, 255),
                        tag="asr_cap_pill",
                    )
                    dpg.draw_rectangle(
                        (sw_lx, sw_ly),
                        (sw_lx + cg["sw_w"], sw_ly + cg["sw_h"]),
                        rounding=cg["sw_h"] / 2.0,
                        fill=(195, 202, 212, 255),
                        color=(170, 178, 190, 255),
                        tag="asr_sw_track",
                    )
                    dpg.draw_circle(
                        (thumb_lcx, thumb_lcy + self.s(0.6)),
                        cg["thumb_r"] + self.s(0.8),
                        fill=(15, 23, 42, 40),
                        color=(15, 23, 42, 40),
                        tag="asr_sw_thumb_shadow",
                    )
                    dpg.draw_circle(
                        (thumb_lcx, thumb_lcy),
                        cg["thumb_r"],
                        fill=(252, 253, 255, 255),
                        color=(215, 222, 232, 255),
                        tag="asr_sw_thumb",
                    )
                    dpg.draw_circle(
                        (mic_lcx, mic_lcy),
                        self.s(15.5),
                        fill=(140, 148, 160, 40),
                        color=(140, 148, 160, 40),
                        tag="asr_mic_halo",
                    )
                    dpg.draw_circle(
                        (mic_lcx, mic_lcy),
                        self.s(13.5),
                        fill=(248, 250, 253, 255),
                        color=(195, 202, 212, 255),
                        tag="asr_mic_circle",
                    )
                    dpg.draw_image(
                        "asr_icon_mic_blue",
                        (mic_lcx - ms, mic_lcy - ms),
                        (mic_lcx + ms, mic_lcy + ms),
                        tag="asr_mic_icon",
                    )

                with dpg.item_handler_registry(tag="asr_cap_click_reg"):
                    dpg.add_item_clicked_handler(
                        button=dpg.mvMouseButton_Left,
                        callback=self._on_capsule_clicked,
                    )
                dpg.bind_item_handler_registry("asr_left_ctrl_dl", "asr_cap_click_reg")
            dpg.bind_item_theme("asr_cap_wrap", self.theme_asr_pane)

            dpg.add_text(
                "Or use voice mode",
                tag="asr_left_placeholder",
                pos=[left_w // 2 - self.s(60), cg["div_y"] // 2 - self.s(8)],
                wrap=max(self.s(80), left_w - self.s(32)),
                color=(90, 99, 114, 255),
            )
            if self.font_body_lg:
                dpg.bind_item_font("asr_left_placeholder", self.font_body_lg)

            dpg.add_text(
                "0 / 8000",
                tag="asr_char_counter",
                pos=[left_w - self.s(68), cg["div_y"] + (cg["ctrl_h"] - self.s(14)) // 2],
                color=(20, 24, 32, 255),
            )
            if self.font_label:
                dpg.bind_item_font("asr_char_counter", self.font_label)

            # Scrollable, native word-wrapped editable transcript surface:
            # avoids Dear ImGui InputTextMultiline's lack of word wrap and stale
            # active edit buffer by rendering wrapped text directly with dpg.add_text.
            left_box_w = max(self.s(80), left_w - self.s(54))
            left_box_h = max(self.s(40), cg["div_y"] - self.s(28))
            left_wrap_w = max(self.s(40), left_box_w - self.s(16))
            with dpg.child_window(
                tag="asr_left_scroll",
                pos=[self.s(16), self.s(14)],
                width=left_box_w,
                height=left_box_h,
                border=False,
                no_scrollbar=False,
                horizontal_scrollbar=False,
                no_scroll_with_mouse=False,
            ):
                dpg.add_text(
                    "",
                    tag="asr_transcript_view",
                    wrap=left_wrap_w,
                    color=(20, 24, 32, 255),
                )
                if self.font_transcript:
                    dpg.bind_item_font("asr_transcript_view", self.font_transcript)
            dpg.bind_item_theme("asr_left_scroll", self.theme_asr_right_scroll)

            # Top-right flat Clear (×) button: bare glyph, no box around it
            clear_icon_sz = self.s(12)
            clear_btn_x = left_w - self.s(38)
            clear_btn_y = self.s(12)
            b_clr = dpg.add_image_button(
                "asr_icon_win_close",
                pos=[clear_btn_x, clear_btn_y],
                width=clear_icon_sz,
                height=clear_icon_sz,
                callback=self.on_asr_clear_clicked,
                tag="btn_asr_clear",
                show=False,
            )
            dpg.bind_item_theme(b_clr, self.theme_asr_clear_btn)
            with dpg.tooltip(parent="btn_asr_clear", tag="asr_clear_tooltip"):
                dpg.add_text("Clear", tag="asr_clear_tooltip_txt")
                if self.font_label_bold:
                    dpg.bind_item_font("asr_clear_tooltip_txt", self.font_label_bold)
            dpg.bind_item_theme("asr_clear_tooltip", self.theme_asr_tooltip)

        dpg.bind_item_theme("asr_left_pane", self.theme_asr_pane)

        # Center 1px vertical divider
        dpg.add_image(
            "asr_tex_divider",
            pos=[div_x, m["y_panes"]],
            width=1,
            height=pane_h,
            tag="asr_div_v",
        )

        # Right Pane: Interpreter AI agent output
        right_box_w = max(self.s(80), right_w - self.s(32))
        right_box_h = max(self.s(40), pane_h - self.s(28))
        right_wrap_w = max(self.s(40), right_box_w - self.s(12))
        with dpg.child_window(
            tag="asr_right_pane",
            pos=[right_x, m["y_panes"]],
            width=right_w,
            height=pane_h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            dpg.add_image("asr_tex_right_glass", pos=[0, 0], width=right_w, height=pane_h, tag="asr_right_bg")

            dpg.add_text(
                "Interpreter AI agent alwa",
                tag="asr_right_placeholder",
                pos=[right_w // 2 - self.s(85), pane_h // 2 - self.s(8)],
                wrap=right_box_w,
                color=(90, 99, 114, 255),
            )
            if self.font_body_lg:
                dpg.bind_item_font("asr_right_placeholder", self.font_body_lg)

            dot_box = self.s(12)
            with dpg.child_window(
                tag="asr_right_dot_wrap",
                pos=[right_w // 2 + self.s(74), pane_h // 2 - dot_box // 2],
                width=dot_box,
                height=dot_box,
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
            ):
                with dpg.drawlist(width=dot_box, height=dot_box, tag="asr_right_dot_dl"):
                    dpg.draw_circle(
                        (dot_box / 2.0, dot_box / 2.0),
                        self.s(3.5),
                        fill=(90, 99, 114, 255),
                        color=(90, 99, 114, 255),
                        tag="asr_right_dot",
                    )
            dpg.bind_item_theme("asr_right_dot_wrap", self.theme_asr_pane)

            # Scrollable, word-wrapped translation output surface (shown when translation text is set)
            with dpg.child_window(
                tag="asr_right_scroll",
                pos=[self.s(16), self.s(14)],
                width=right_box_w,
                height=right_box_h,
                border=False,
                no_scrollbar=False,
                horizontal_scrollbar=False,
                no_scroll_with_mouse=False,
                show=False,
            ):
                dpg.add_text(
                    "",
                    tag="asr_translation_view",
                    wrap=right_wrap_w,
                    color=(20, 24, 32, 255),
                )
                if self.font_transcript:
                    dpg.bind_item_font("asr_translation_view", self.font_transcript)
            dpg.bind_item_theme("asr_right_scroll", self.theme_asr_right_scroll)

        dpg.bind_item_theme("asr_right_pane", self.theme_asr_pane)

    def _build_footer_bar(self, m: dict):
        """Builds the enterprise footer bar with ASR metadata and latency readout."""
        w = m["inner_w"]
        h = m["footer_h"]

        with dpg.child_window(
            tag="asr_footer_bar",
            pos=[1, m["y_footer"]],
            width=w,
            height=h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            dpg.add_image("asr_tex_footer_chrome", pos=[0, 0], width=w, height=h, tag="asr_footer_bg")

            dpg.add_image(
                "asr_tex_divider",
                pos=[self.s(200), self.s(8)],
                width=1,
                height=max(2, h - self.s(16)),
                tag="asr_footer_sep",
            )

            txt_y = (h - self.s(13)) // 2
            dpg.add_text(
                "DeepNoise ASR Core • 16kHz PCM",
                tag="asr_footer_core",
                pos=[self.s(16), txt_y],
                color=(90, 99, 114, 255),
            )
            dpg.add_text(
                "Stream: Encrypted",
                tag="asr_footer_stream",
                pos=[self.s(212), txt_y],
                color=(90, 99, 114, 255),
            )
            dpg.add_text(
                "Latency: 42 ms",
                tag="asr_footer_latency",
                pos=[w - self.s(102), txt_y],
                color=(90, 99, 114, 255),
            )
            if self.font_label:
                dpg.bind_item_font("asr_footer_core", self.font_label)
                dpg.bind_item_font("asr_footer_stream", self.font_label)
                dpg.bind_item_font("asr_footer_latency", self.font_label)

        dpg.bind_item_theme("asr_footer_bar", self.theme_asr_footer_bar)

    def _compute_history_geom(self, m: dict) -> dict:
        drawer_w = max(self.s(220), min(self.s(265), int(m["inner_w"] * 0.40)))
        drawer_h = m["shell_h"] - 2
        hdr_h = self.s(46)
        return {
            "inner_w": m["inner_w"],
            "drawer_w": drawer_w,
            "drawer_h": drawer_h,
            "hdr_h": hdr_h,
        }

    def _build_history_overlay(self, m: dict):
        """Builds the frosted backdrop and left-docked History drawer adapted for DeepNoise ASR."""
        hg = self._compute_history_geom(m)
        dw = hg["drawer_w"]
        dh = hg["drawer_h"]
        hh = hg["hdr_h"]

        with dpg.child_window(
            tag="asr_history_backdrop",
            pos=[1, 1],
            width=hg["inner_w"],
            height=dh,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            show=False,
        ):
            with dpg.drawlist(width=hg["inner_w"], height=dh, tag="asr_history_backdrop_dl"):
                dpg.draw_rectangle(
                    (0, 0),
                    (hg["inner_w"], dh),
                    fill=(214, 222, 234, 175),
                    color=(214, 222, 234, 175),
                    tag="asr_history_backdrop_rect",
                )
            with dpg.item_handler_registry(tag="asr_backdrop_click_reg"):
                dpg.add_item_clicked_handler(callback=self.close_history)
            dpg.bind_item_handler_registry("asr_history_backdrop_dl", "asr_backdrop_click_reg")

        with dpg.child_window(
            tag="asr_history_panel",
            pos=[1, 1],
            width=dw,
            height=dh,
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            show=False,
        ):
            dpg.add_image("asr_tex_left_glass", pos=[0, 0], width=dw, height=dh, tag="asr_history_bg")

            icon_sz = self.s(15)
            dpg.add_image(
                "asr_icon_history_ink",
                pos=[self.s(16), (hh - icon_sz) // 2],
                width=icon_sz,
                height=icon_sz,
                tag="asr_history_hdr_icon",
            )
            dpg.add_text(
                "History",
                tag="asr_history_title",
                pos=[self.s(38), (hh - self.s(14)) // 2],
                color=(20, 24, 32, 255),
            )
            if self.font_title:
                dpg.bind_item_font("asr_history_title", self.font_title)

            close_sz = self.s(24)
            close_x = dw - self.s(12) - close_sz
            close_y = (hh - close_sz) // 2
            b_cls = dpg.add_image_button(
                "asr_icon_win_close",
                pos=[close_x, close_y],
                width=self.s(14),
                height=self.s(14),
                callback=self.close_history,
                tag="btn_asr_history_close",
            )
            dpg.bind_item_theme(b_cls, self.theme_asr_drawer_close_btn)

            self._add_h_divider("asr_history_hdr_div", 0, hh, dw, soft=True)

            dpg.add_text(
                "No transcription history yet",
                tag="asr_history_empty",
                pos=[self.s(24), dh // 2],
                color=(90, 99, 114, 255),
            )
            if self.font_body_md:
                dpg.bind_item_font("asr_history_empty", self.font_body_md)

        dpg.bind_item_theme("asr_history_panel", self.theme_asr_history_drawer)

    def _relayout(self, vp_w: int, vp_h: int):
        """Reflows all containers, gradient surfaces, controls, and alignments on viewport resize."""
        m = self._compute_layout_metrics(vp_w, vp_h)
        self._metrics = m
        self._last_vp_size = (vp_w, vp_h)

        inner_w = m["inner_w"]

        # Bezel & outer shell
        dpg.configure_item("asr_bezel_img", width=vp_w, height=vp_h)
        dpg.configure_item("asr_inner_shell", pos=[m["bezel_pad"], m["bezel_pad"]], width=m["shell_w"], height=m["shell_h"])

        # Title bar
        th = m["title_h"]
        tp = self._compute_title_positions(m)
        dpg.configure_item("asr_title_bar", pos=[1, m["y_title"]], width=inner_w, height=th)
        dpg.configure_item("asr_title_bg", width=inner_w, height=th)
        dpg.set_item_pos("btn_asr_min", [tp["x_min"], tp["btn_y"]])
        dpg.set_item_pos("btn_asr_max", [tp["x_max"], tp["btn_y"]])
        dpg.set_item_pos("btn_asr_close", [tp["x_close"], tp["btn_y"]])
        dpg.set_item_pos("btn_asr_history", [tp["x_history"], tp["btn_y"]])
        dpg.set_item_pos("asr_ready_pill_wrap", [tp["pill_x"], tp["pill_y"]])

        # Horizontal dividers
        for div_tag, y_div in (("asr_div_1", m["y_div1"]), ("asr_div_2", m["y_div2"]), ("asr_div_3", m["y_div3"])):
            dpg.configure_item(div_tag, pos=[1, y_div], width=inner_w, height=1)

        # Language bar
        lh = m["lang_h"]
        lp = self._compute_lang_positions(m)
        dpg.configure_item("asr_lang_bar", pos=[1, m["y_lang"]], width=inner_w, height=lh)
        dpg.configure_item("asr_lang_bg", width=inner_w, height=lh)
        dpg.configure_item("btn_asr_source_lang", pos=[lp["pad_x"], lp["sel_y"]], width=lp["left_sel_w"], height=lp["sel_h"])
        dpg.set_item_pos("btn_asr_swap_lang", [lp["swap_x"], lp["swap_y"]])
        dpg.configure_item("btn_asr_target_lang", pos=[lp["right_sel_x"], lp["sel_y"]], width=lp["right_sel_w"], height=lp["sel_h"])

        # Dual panes
        left_w = m["left_w"]
        right_w = m["right_w"]
        pane_h = m["pane_h"]
        div_x = 1 + left_w
        right_x = div_x + 1
        cg = self._compute_left_controls_geom(left_w, pane_h)

        dpg.configure_item("asr_left_pane", pos=[1, m["y_panes"]], width=left_w, height=pane_h)
        dpg.configure_item("asr_left_bg", width=left_w, height=pane_h)
        div_len = max(10, left_w - self.s(32))
        dpg.configure_item("asr_left_ctrl_div", pos=[self.s(16), cg["div_y"]], width=div_len, height=1)
        dpg.set_item_pos("asr_cap_wrap", [cg["cap_x"], cg["cap_y"]])

        left_box_w = max(self.s(80), left_w - self.s(54))
        left_box_h = max(self.s(40), cg["div_y"] - self.s(28))
        left_wrap_w = max(self.s(40), left_box_w - self.s(16))
        dpg.configure_item(
            "asr_left_scroll",
            pos=[self.s(16), self.s(14)],
            width=left_box_w,
            height=left_box_h,
        )
        dpg.configure_item("asr_transcript_view", wrap=left_wrap_w)
        dpg.configure_item("asr_left_placeholder", wrap=max(self.s(80), left_w - self.s(32)))
        dpg.set_item_pos("btn_asr_clear", [left_w - self.s(38), self.s(12)])

        dpg.configure_item("asr_div_v", pos=[div_x, m["y_panes"]], width=1, height=pane_h)

        right_box_w = max(self.s(80), right_w - self.s(32))
        right_box_h = max(self.s(40), pane_h - self.s(28))
        right_wrap_w = max(self.s(40), right_box_w - self.s(12))
        dpg.configure_item("asr_right_pane", pos=[right_x, m["y_panes"]], width=right_w, height=pane_h)
        dpg.configure_item("asr_right_bg", width=right_w, height=pane_h)
        dpg.configure_item("asr_right_placeholder", wrap=right_box_w)
        dpg.configure_item("asr_right_scroll", pos=[self.s(16), self.s(14)], width=right_box_w, height=right_box_h)
        dpg.configure_item("asr_translation_view", wrap=right_wrap_w)

        # Footer
        fh = m["footer_h"]
        dpg.configure_item("asr_footer_bar", pos=[1, m["y_footer"]], width=inner_w, height=fh)
        dpg.configure_item("asr_footer_bg", width=inner_w, height=fh)

        # History overlay & drawer
        hg = self._compute_history_geom(m)
        dw, dh, hh = hg["drawer_w"], hg["drawer_h"], hg["hdr_h"]
        dpg.configure_item("asr_history_backdrop", width=inner_w, height=dh)
        dpg.configure_item("asr_history_backdrop_dl", width=inner_w, height=dh)
        dpg.configure_item("asr_history_backdrop_rect", pmin=(0, 0), pmax=(inner_w, dh))
        dpg.configure_item("asr_history_panel", width=dw, height=dh)
        dpg.configure_item("asr_history_bg", width=dw, height=dh)
        dpg.configure_item("asr_history_hdr_div", pos=[0, hh], width=dw, height=1)
        close_sz = self.s(24)
        dpg.set_item_pos("btn_asr_history_close", [dw - self.s(12) - close_sz, (hh - close_sz) // 2])

        if hasattr(self, "_asr_service"):
            self._render_switch()
            self._render_mic_state()
            if hasattr(self, "_rewrap_transcript_for_current_width"):
                self._rewrap_transcript_for_current_width()

        self._alignment_settled = False
        self._sync_exact_text_alignments()

    def _sync_exact_text_alignments(self):
        """Uses measured DearPyGui font sizes to center/align text elements precisely."""
        if self._alignment_settled:
            return
        m = self._metrics
        ts_left = dpg.get_text_size("Or use voice mode", font=self.font_body_lg) if self.font_body_lg else None
        if not ts_left or ts_left[0] <= 1:
            return

        ctrl_h = self.s(54)
        pane_h = m["pane_h"]
        left_w = m["left_w"]
        right_w = m["right_w"]

        # 1. Center "Or use voice mode" in upper left pane
        dpg.set_item_pos(
            "asr_left_placeholder",
            [
                int(round((left_w - ts_left[0]) * 0.5)),
                int(round(((pane_h - ctrl_h) - ts_left[1]) * 0.5)),
            ],
        )

        # 2. Right-align "0 / 8000"
        ts_cnt = dpg.get_text_size("0 / 8000", font=self.font_label) if self.font_label else [50, 12]
        dpg.set_item_pos(
            "asr_char_counter",
            [
                int(round(left_w - self.s(18) - ts_cnt[0])),
                int(round(pane_h - ctrl_h + (ctrl_h - ts_cnt[1]) * 0.5)),
            ],
        )

        # 3. Center "Interpreter AI agent alwa" + dot in right pane
        ts_right = (
            dpg.get_text_size("Interpreter AI agent alwa", font=self.font_body_lg)
            if self.font_body_lg
            else dpg.get_text_size("Interpreter AI agent alwa")
        )
        dot_gap = self.s(5)
        dot_box = self.s(12)
        dot_d = self.s(7)
        total_w = ts_right[0] + dot_gap + dot_d
        start_x = int(round((right_w - total_w) * 0.5))
        text_y = int(round((pane_h - ts_right[1]) * 0.5))
        dpg.set_item_pos("asr_right_placeholder", [start_x, text_y])
        dot_cx = start_x + ts_right[0] + dot_gap + dot_d * 0.5
        dot_cy = text_y + ts_right[1] * 0.56
        dpg.set_item_pos("asr_right_dot_wrap", [int(round(dot_cx - dot_box * 0.5)), int(round(dot_cy - dot_box * 0.5))])

        # 4. Align title bar "deepnoise asr" and "ASR Ready" pill text
        tp = self._compute_title_positions(m)
        ts_title = dpg.get_text_size("deepnoise asr", font=self.font_title) if self.font_title else [95, 14]
        dpg.set_item_pos(
            "asr_title_text",
            [self.s(16), int(round((m["title_h"] - ts_title[1]) * 0.5))],
        )
        ts_ready = dpg.get_text_size("ASR Ready", font=self.font_label_bold) if self.font_label_bold else [60, 12]
        dpg.set_item_pos(
            "asr_ready_text",
            [self.s(18), int(round((tp["pill_h"] - ts_ready[1]) * 0.5))],
        )

        # 5. Align footer divider, Stream: Encrypted, and Latency: 42 ms
        fh = m["footer_h"]
        ts_core = dpg.get_text_size("DeepNoise ASR Core • 16kHz PCM", font=self.font_label) if self.font_label else [180, 12]
        ts_lat = dpg.get_text_size("Latency: 42 ms", font=self.font_label) if self.font_label else [85, 12]
        txt_y = int(round((fh - ts_core[1]) * 0.5))
        core_x = self.s(16)
        sep_x = int(round(core_x + ts_core[0] + self.s(12)))

        dpg.set_item_pos("asr_footer_core", [core_x, txt_y])
        dpg.set_item_pos("asr_footer_sep", [sep_x, self.s(8)])
        dpg.set_item_pos("asr_footer_stream", [sep_x + self.s(12), txt_y])
        dpg.set_item_pos("asr_footer_latency", [int(round(m["inner_w"] - self.s(16) - ts_lat[0])), txt_y])

        # 6. Align History drawer header title & empty-state text
        hg = self._compute_history_geom(m)
        ts_ht = dpg.get_text_size("History", font=self.font_title) if self.font_title else [50, 14]
        dpg.set_item_pos("asr_history_title", [self.s(38), int(round((hg["hdr_h"] - ts_ht[1]) * 0.5))])
        ts_he = dpg.get_text_size("No transcription history yet", font=self.font_body_md) if self.font_body_md else [170, 13]
        dpg.set_item_pos(
            "asr_history_empty",
            [
                int(round((hg["drawer_w"] - ts_he[0]) * 0.5)),
                int(round(hg["hdr_h"] + (hg["drawer_h"] - hg["hdr_h"] - ts_he[1]) * 0.5)),
            ],
        )

        self._alignment_settled = True

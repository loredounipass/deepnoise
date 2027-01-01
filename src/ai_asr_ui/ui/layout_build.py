"""
AI ASR UI Layout - window hierarchy construction.

Builds the complete silver anodized AI ASR UI: the root window, title bar,
language bar, footer bar, and history overlay, plus the shared divider helper.
Split verbatim out of the original ``layout`` module.
"""

import dearpygui.dearpygui as dpg

from ..asr_constants import _WS_DOT_OK


class LayoutBuildMixin:
    """Constructs the root window, chrome bars, and history overlay."""

    # CONSTRUCTS THE COMPLETE SILVER ANODIZED AI ASR UI HIERARCHY.
    def _build_layout(self, m: dict):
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
            dpg.add_image(
                "asr_tex_bezel",
                pos=[0, 0],
                width=m["vp_w"],
                height=m["vp_h"],
                tag="asr_bezel_img",
            )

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


    # DRAWS A RAZOR-SHARP 1PX HORIZONTAL DIVIDER IMAGE.
    def _add_h_divider(self, tag: str, x_pos: int, y_pos: int, width: int, soft: bool = False):
        tex = "asr_tex_divider_soft" if soft else "asr_tex_divider"
        dpg.add_image(tex, pos=[x_pos, y_pos], width=max(1, width), height=1, tag=tag)


    # BUILDS THE ANODIZED SILVER ENTERPRISE TITLE BAR WITH ASR READY PILL AND WINDOW CONTROLS.
    def _build_title_bar(self, m: dict):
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

            # Compact WS health badge: green dot = WebSocket link up,
            # red dot = down (streaming via the HTTP backup). The controller
            # recolors the dot and the ASR badge dot from transport status.
            wx = tp["ws_pill_x"]
            ww = tp["ws_pill_w"]
            with dpg.child_window(
                tag="asr_ws_pill_wrap",
                pos=[wx, py],
                width=ww,
                height=ph,
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
            ):
                with dpg.drawlist(width=ww, height=ph, tag="asr_ws_pill_dl"):
                    dpg.draw_rectangle(
                        (0, 0),
                        (ww, ph),
                        rounding=ph / 2.0,
                        fill=(246, 248, 252, 255),
                        color=(195, 202, 212, 255),
                        tag="asr_ws_pill_rect",
                    )
                    dpg.draw_circle(
                        (self.s(11), ph / 2.0),
                        self.s(3.0),
                        fill=_WS_DOT_OK,
                        color=_WS_DOT_OK,
                        tag="asr_ws_pill_dot",
                    )
                dpg.add_text(
                    "WS",
                    tag="asr_ws_pill_text",
                    pos=[self.s(18), (ph - self.s(14)) // 2],
                    color=(20, 24, 32, 255),
                )
                if self.font_label_bold:
                    dpg.bind_item_font("asr_ws_pill_text", self.font_label_bold)
            dpg.bind_item_theme("asr_ws_pill_wrap", self.theme_asr_chrome_bar)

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


    # BUILDS THE LANGUAGE SELECTOR BAR WITH SOURCE, SWAP BUTTON, AND TARGET.
    def _build_language_bar(self, m: dict):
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


    # BUILDS THE ENTERPRISE FOOTER BAR WITH ASR METADATA AND LATENCY READOUT.
    def _build_footer_bar(self, m: dict):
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


    # BUILDS THE FROSTED BACKDROP AND LEFT-DOCKED HISTORY DRAWER.
    def _build_history_overlay(self, m: dict):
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
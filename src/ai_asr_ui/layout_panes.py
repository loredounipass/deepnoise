"""
AI ASR UI Layout - dual frosted-glass panes & capsule interaction.

Builds the left transcript pane (with its interactive toggle+mic capsule) and the
right interpreter/translation pane, and routes capsule clicks. Split verbatim out
of the original ``layout`` module.
"""

import dearpygui.dearpygui as dpg


class LayoutPanesMixin:
    """Builds the dual panes and handles capsule click routing."""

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

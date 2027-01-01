"""
AI ASR UI Layout - resize reflow & exact text alignment.

Reflows every container, gradient surface, control, and alignment when the
viewport is resized, then snaps text elements to measured font sizes. Split
verbatim out of the original ``layout`` module.
"""

import dearpygui.dearpygui as dpg


class LayoutRelayoutMixin:
    """Live resize reflow and measured text alignment."""

    def _relayout(self, vp_w: int, vp_h: int, finalize: bool = True):
        """Reflows all containers, gradient surfaces, controls, and alignments on viewport resize.

        ``finalize=False`` runs only the cheap container reflow (so an active
        resize drag grows the window smoothly without per-frame lag) and skips
        the expensive transcript re-wrap / control re-render; the caller runs a
        ``finalize=True`` pass once the drag settles to snap text back into
        place. Defaults to a full relayout for every other caller.
        """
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

        if finalize and hasattr(self, "_asr_service"):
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

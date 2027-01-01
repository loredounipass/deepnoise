"""
AI ASR UI Layout - pure geometry & metrics computation.

Computes exact pixel geometry for the bezel, chrome bars, panes, controls, and
history drawer. Pure functions of the viewport size / pane dimensions: no
DearPyGui calls, so this module is trivially unit-testable. Split verbatim out
of the original ``layout`` module.
"""


class LayoutGeometryMixin:
    """Pure layout metrics, positions, and geometry computation."""

    # COMPUTES EXACT PIXEL GEOMETRY FOR THE BEZEL, CHROME BARS, PANES, AND FOOTER.
    def _compute_layout_metrics(self, vp_w: int, vp_h: int) -> dict:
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


    # COMPUTES TITLE BAR BUTTON AND PILL POSITIONS.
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
        # Compact WS health badge sits to the left of the ASR pill.
        ws_pill_w = self.s(56)
        ws_pill_x = pill_x - self.s(6) - ws_pill_w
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
            "ws_pill_x": ws_pill_x,
            "ws_pill_w": ws_pill_w,
        }


    # COMPUTES LANGUAGE BAR BUTTON AND SWAP POSITIONS.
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


    # COMPUTES LEFT-PANE CONTROL (SWITCH + MIC) GEOMETRY.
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
            "cap_split_x": (sw_x - cap_x) + sw_w + self.s(2),
            "sw_hit_x": sw_x - self.s(2),
            "sw_hit_w": sw_w + self.s(4),
            "mic_hit_x": mic_cx - self.s(16),
            "mic_hit_w": self.s(32),
        }


    # COMPUTES HISTORY DRAWER GEOMETRY.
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
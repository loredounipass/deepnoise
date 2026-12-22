"""
DeepNoise UI Settings View Mixin.
Constructs the Settings view: view panel, header, scrollable body, and the
microphone boost, voice sensitivity threshold, and how-to-use cards.
"""

import dearpygui.dearpygui as dpg

HOW_TO_USE_STEPS = [
    (
        "ui_icon_mic",
        "Select your physical microphone under Microphone Input on the main window.",
    ),
    (
        "ui_icon_noise_off",
        "Click CANCEL NOISE to start real-time AI noise suppression.",
    ),
    (
        "ui_icon_headphones",
        "Select DeepNoise Virtual Mic in Discord, Zoom, Teams, or your game audio settings.",
    ),
]

class LayoutSettingsViewMixin:
    """Mixin for Settings view panel construction."""

    def _build_settings_view_panel(self, header_h, body_h, panel_w, panel_h, needs_scroll):
        """Constructs the Settings view panel: header bar, scrollable body with cards, and footer."""
        with dpg.child_window(
            tag="settings_view_panel",
            pos=[panel_w + 1, 1],
            width=panel_w,
            height=panel_h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            show=False,
        ):
            # --- SETTINGS HEADER ---
            self._build_settings_header(header_h)

            dpg.add_separator()

            # --- SETTINGS BODY ---
            self._build_settings_body(body_h, needs_scroll, panel_w)

            dpg.add_separator()

            # --- SETTINGS FOOTER ---
            self._build_footer_bar("_settings")

        dpg.bind_item_theme("settings_view_panel", self.theme_view_panel)

    def _build_settings_header(self, header_h):
        """Constructs the Settings view header bar with back button, tune badge, title, and window controls."""
        with dpg.child_window(
            tag="settings_header_bar",
            width=-1,
            height=header_h,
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
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(192))
                with dpg.table_row():
                    with dpg.group(horizontal=True, tag="settings_hdr_left"):
                        b_back = dpg.add_image_button(
                            "ui_icon_back",
                            callback=self.close_settings,
                            tag="btn_back_main",
                            width=self.s(16),
                            height=self.s(16),
                        )
                        dpg.bind_item_theme(b_back, self.theme_back_btn)
                        if dpg.does_item_exist("ui_icon_tune_badge"):
                            dpg.add_image("ui_icon_tune_badge", width=self.s(26), height=self.s(26))
                        with dpg.group(tag="settings_hdr_title_wrap"):
                            dpg.add_spacer(height=self.s(3))
                            dpg.add_text("DeepNoise — Settings", tag="settings_hdr_title", color=[245, 245, 247])
                        dpg.bind_item_theme("settings_hdr_title_wrap", self.theme_status_text_group)
                    dpg.bind_item_theme("settings_hdr_left", self.theme_footer_row)

                    with dpg.group(horizontal=True, tag="settings_hdr_right"):
                        dpg.add_button(
                            label="Donations",
                            tag="btn_open_donations",
                            callback=self.open_donations,
                            width=self.s(96),
                            height=self.s(29),
                        )
                        dpg.bind_item_theme("btn_open_donations", self.theme_header_settings_btn)
                        if self.font_small:
                            dpg.bind_item_font("btn_open_donations", self.font_small)
                        self._build_window_controls("_settings")
                    dpg.bind_item_theme("settings_hdr_right", self.theme_footer_row)
        dpg.bind_item_theme("settings_header_bar", self.theme_header_bar)
        if self.font_header:
            dpg.bind_item_font("settings_hdr_title", self.font_header)

    def _build_settings_body(self, body_h, needs_scroll, panel_w):
        """Constructs the Settings view scrollable body hosting boost, threshold, how-to-use cards, and status bar."""
        with dpg.child_window(
            tag="settings_body",
            width=-1,
            height=body_h,
            border=False,
            no_scrollbar=not needs_scroll,
            no_scroll_with_mouse=not needs_scroll,
            always_use_window_padding=True,
        ):
            # 1. Microphone Boost Split Card
            self._build_boost_card()

            dpg.add_spacer(height=self.s(14))

            # 2. Voice Sensitivity Threshold Split Card
            self._build_threshold_card(panel_w)

            dpg.add_spacer(height=self.s(14))

            # 3. How to Use Split Card (Option 1: 1 step at a time + Next button)
            self._build_how_to_use_card()

            dpg.add_spacer(height=self.s(14))

            # 4. Settings Status Line (parity with Main)
            self._build_status_bar("_settings")

        dpg.bind_item_theme("settings_body", self.theme_body_area)

    def _build_boost_card(self):
        """Constructs the Microphone Boost split card with segmented gain tray and readout."""
        with dpg.child_window(
            tag="boost_card",
            width=-1,
            height=self.s(108),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            with dpg.child_window(
                tag="boost_head",
                width=-1,
                height=self.s(36),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                with dpg.table(
                    tag="boost_hdr_table",
                    header_row=False,
                    policy=dpg.mvTable_SizingStretchProp,
                    borders_innerV=False,
                    borders_outerV=False,
                    borders_innerH=False,
                    borders_outerH=False,
                ):
                    dpg.add_table_column(init_width_or_weight=1.0)
                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(60))
                    with dpg.table_row():
                        with dpg.group(horizontal=True, tag="boost_hdr_left"):
                            self._add_card_icon_well("ui_icon_boost", "boost_hdr")
                            with dpg.group(tag="boost_lbl_wrap"):
                                dpg.add_spacer(height=self.s(2))
                                dpg.add_text("Microphone Boost:", tag="boost_title_lbl", color=[245, 245, 247])
                            dpg.bind_item_theme("boost_lbl_wrap", self.theme_status_text_group)
                        dpg.bind_item_theme("boost_hdr_left", self.theme_footer_row)

                        boost_lbl = "0 dB" if self.mic_boost_db == 0 else f"+{self.mic_boost_db} dB"
                        dpg.add_button(
                            label=boost_lbl,
                            tag="boost_readout",
                            width=-1,
                            height=self.s(23),
                        )
                        dpg.bind_item_theme("boost_readout", self.theme_badge_pill)
                dpg.bind_item_theme("boost_hdr_table", self.theme_table_vflush)
            dpg.bind_item_theme("boost_head", self.theme_card_subhead)

            dpg.add_separator()

            with dpg.child_window(
                tag="boost_body",
                width=-1,
                height=self.s(68),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                with dpg.child_window(
                    tag="boost_tray",
                    width=-1,
                    height=self.s(42),
                    border=True,
                    no_scrollbar=True,
                    no_scroll_with_mouse=True,
                    always_use_window_padding=True,
                ):
                    with dpg.table(
                        header_row=False,
                        policy=dpg.mvTable_SizingStretchSame,
                        borders_innerV=False,
                        borders_outerV=False,
                        borders_innerH=False,
                        borders_outerH=False,
                    ):
                        for _ in range(4):
                            dpg.add_table_column(init_width_or_weight=1.0)
                        with dpg.table_row():
                            dpg.add_button(label="0 dB", width=-1, height=self.s(32), tag="btn_boost_0", callback=lambda: self.set_mic_boost(0))
                            dpg.add_button(label="+5 dB", width=-1, height=self.s(32), tag="btn_boost_5", callback=lambda: self.set_mic_boost(5))
                            dpg.add_button(label="+10 dB", width=-1, height=self.s(32), tag="btn_boost_10", callback=lambda: self.set_mic_boost(10))
                            dpg.add_button(label="+15 dB", width=-1, height=self.s(32), tag="btn_boost_15", callback=lambda: self.set_mic_boost(15))
                dpg.bind_item_theme("boost_tray", self.theme_boost_tray)
            dpg.bind_item_theme("boost_body", self.theme_card_subbody)
        dpg.bind_item_theme("boost_card", self.theme_card_split)
        if self.font_header:
            dpg.bind_item_font("boost_title_lbl", self.font_header)
        if self.font_mono:
            dpg.bind_item_font("boost_readout", self.font_mono)
            for b in (0, 5, 10, 15):
                dpg.bind_item_font(f"btn_boost_{b}", self.font_mono)

    def _build_threshold_card(self, panel_w):
        """Constructs the Voice Sensitivity Threshold split card with custom VAD slider and scale."""
        with dpg.child_window(
            tag="threshold_card",
            width=-1,
            height=self.s(112),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            with dpg.child_window(
                tag="threshold_head",
                width=-1,
                height=self.s(36),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                with dpg.table(
                    tag="thresh_hdr_table",
                    header_row=False,
                    policy=dpg.mvTable_SizingStretchProp,
                    borders_innerV=False,
                    borders_outerV=False,
                    borders_innerH=False,
                    borders_outerH=False,
                ):
                    dpg.add_table_column(init_width_or_weight=1.0)
                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(54))
                    with dpg.table_row():
                        with dpg.group(horizontal=True, tag="thresh_hdr_left"):
                            self._add_card_icon_well("ui_icon_eq", "thresh_hdr")
                            with dpg.group(tag="thresh_lbl_wrap"):
                                dpg.add_spacer(height=self.s(2))
                                dpg.add_text("Voice Sensitivity Threshold:", tag="thresh_title_lbl", color=[245, 245, 247])
                            dpg.bind_item_theme("thresh_lbl_wrap", self.theme_status_text_group)
                        dpg.bind_item_theme("thresh_hdr_left", self.theme_footer_row)

                        dpg.add_button(
                            label=f"{self._vad_value:.2f}",
                            tag="threshold_readout",
                            width=-1,
                            height=self.s(23),
                        )
                        dpg.bind_item_theme("threshold_readout", self.theme_badge_pill)
                dpg.bind_item_theme("thresh_hdr_table", self.theme_table_vflush)
            dpg.bind_item_theme("threshold_head", self.theme_card_subhead)

            dpg.add_separator()

            with dpg.child_window(
                tag="threshold_body",
                width=-1,
                height=self.s(74),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                slider_w = panel_w - self.s(64)
                slider_h = self.s(24)
                self._vad_slider_w = slider_w
                self._vad_slider_h = slider_h
                with dpg.drawlist(width=slider_w, height=slider_h, tag="slider_vad_dl"):
                    pass
                self._draw_vad_slider()

                with dpg.item_handler_registry(tag="slider_vad_handler"):
                    dpg.add_item_clicked_handler(
                        button=dpg.mvMouseButton_Left,
                        callback=self._on_vad_drawlist_clicked,
                    )
                dpg.bind_item_handler_registry("slider_vad_dl", "slider_vad_handler")

                with dpg.drawlist(width=slider_w, height=self.s(18), tag="vad_scale_dl"):
                    pad_x = self.s(8)
                    x0 = pad_x
                    x1 = slider_w - pad_x
                    mid_x = (x0 + x1) / 2.0
                    fs = self.s(13)
                    dpg.draw_text((x0, 0), "0.40", color=(168, 172, 182, 255), size=fs)
                    dpg.draw_text((mid_x - self.s(13), 0), "0.65", color=(168, 172, 182, 255), size=fs)
                    dpg.draw_text((x1 - self.s(26), 0), "0.90", color=(168, 172, 182, 255), size=fs)
            dpg.bind_item_theme("threshold_body", self.theme_card_subbody)
        dpg.bind_item_theme("threshold_card", self.theme_card_split)
        if self.font_header:
            dpg.bind_item_font("thresh_title_lbl", self.font_header)
        if self.font_mono:
            dpg.bind_item_font("threshold_readout", self.font_mono)

    def _build_how_to_use_card(self):
        """Constructs the How to Use split card with step icon/text body and pagination footer."""
        with dpg.child_window(
            tag="how_to_use_card",
            width=-1,
            height=self.s(164),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            with dpg.child_window(
                tag="how_to_use_head",
                width=-1,
                height=self.s(36),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                with dpg.table(
                    tag="htu_hdr_table",
                    header_row=False,
                    policy=dpg.mvTable_SizingStretchProp,
                    borders_innerV=False,
                    borders_outerV=False,
                    borders_innerH=False,
                    borders_outerH=False,
                ):
                    dpg.add_table_column(init_width_or_weight=1.0)
                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(36))
                    with dpg.table_row():
                        with dpg.group(horizontal=True, tag="htu_hdr_left"):
                            self._add_card_icon_well("ui_icon_help", "htu_hdr")
                            with dpg.group(tag="htu_lbl_wrap"):
                                dpg.add_spacer(height=self.s(2))
                                dpg.add_text("How to Use", tag="htu_title_lbl", color=[245, 245, 247])
                            dpg.bind_item_theme("htu_lbl_wrap", self.theme_status_text_group)
                        dpg.bind_item_theme("htu_hdr_left", self.theme_footer_row)

                        with dpg.group(tag="htu_cnt_wrap"):
                            dpg.add_spacer(height=self.s(3))
                            dpg.add_text("1 / 3", tag="how_to_use_counter", color=[142, 145, 155])
                        dpg.bind_item_theme("htu_cnt_wrap", self.theme_status_text_group)
                dpg.bind_item_theme("htu_hdr_table", self.theme_table_vflush)
            dpg.bind_item_theme("how_to_use_head", self.theme_card_subhead)
            if self.font_header:
                dpg.bind_item_font("htu_title_lbl", self.font_header)
            if self.font_small:
                dpg.bind_item_font("how_to_use_counter", self.font_small)

            dpg.add_separator()

            with dpg.child_window(
                tag="how_to_use_step_body",
                width=-1,
                height=self.s(80),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                first_icon, first_text = HOW_TO_USE_STEPS[0]
                with dpg.table(
                    header_row=False,
                    policy=dpg.mvTable_SizingStretchProp,
                    borders_innerV=False,
                    borders_outerV=False,
                    borders_innerH=False,
                    borders_outerH=False,
                ):
                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(38))
                    dpg.add_table_column(init_width_or_weight=1.0)
                    with dpg.table_row():
                        box_dim = self.s(28)
                        with dpg.drawlist(width=box_dim, height=box_dim, tag="htu_step_icon_well"):
                            dpg.draw_rectangle(
                                (0, 0),
                                (box_dim, box_dim),
                                rounding=self.s(6),
                                fill=(42, 45, 53, 245),
                                color=(68, 72, 84, 215),
                            )
                            if dpg.does_item_exist(first_icon):
                                pad = self.s(6)
                                dpg.draw_image(
                                    first_icon,
                                    (pad, pad),
                                    (box_dim - pad, box_dim - pad),
                                    tag="how_to_use_step_icon_img",
                                )

                        dpg.add_text(
                            first_text,
                            tag="how_to_use_step_text",
                            color=[196, 200, 210],
                            wrap=self.s(388),
                        )
            dpg.bind_item_theme("how_to_use_step_body", self.theme_card_subbody)
            if self.font_notice:
                dpg.bind_item_font("how_to_use_step_text", self.font_notice)

            dpg.add_separator()

            with dpg.child_window(
                tag="how_to_use_step_footer",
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
                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(84))
                    with dpg.table_row():
                        with dpg.group(tag="htu_dots_wrap"):
                            dpg.add_spacer(height=self.s(8))
                            with dpg.drawlist(width=self.s(80), height=self.s(12), tag="how_to_use_dots_dl"):
                                pass
                        dpg.bind_item_theme("htu_dots_wrap", self.theme_status_text_group)

                        dpg.add_button(
                            label="Next",
                            tag="btn_how_to_use_next",
                            callback=self._next_how_to_use_step,
                            width=-1,
                            height=self.s(26),
                        )
                        dpg.bind_item_theme("btn_how_to_use_next", self.theme_next_btn)
                        if self.font_small:
                            dpg.bind_item_font("btn_how_to_use_next", self.font_small)
            dpg.bind_item_theme("how_to_use_step_footer", self.theme_step_body)
            self._draw_how_to_use_dots()

        dpg.bind_item_theme("how_to_use_card", self.theme_card_split)

    def _next_how_to_use_step(self, sender=None, app_data=None):
        """Advances How to Use card to the next step (Option 1 -> 2 -> 3 -> 1)."""
        self._how_to_use_step = (getattr(self, "_how_to_use_step", 0) + 1) % len(HOW_TO_USE_STEPS)
        icon_tex, step_text = HOW_TO_USE_STEPS[self._how_to_use_step]
        if dpg.does_item_exist("how_to_use_counter"):
            dpg.set_value("how_to_use_counter", f"{self._how_to_use_step + 1} / {len(HOW_TO_USE_STEPS)}")
        if dpg.does_item_exist("how_to_use_step_text"):
            dpg.set_value("how_to_use_step_text", step_text)
        if dpg.does_item_exist("how_to_use_step_icon_img") and dpg.does_item_exist(icon_tex):
            dpg.configure_item("how_to_use_step_icon_img", texture_tag=icon_tex)
        self._draw_how_to_use_dots()

    def _draw_how_to_use_dots(self):
        """Draws the 3 step progress indicators inside How to Use."""
        if not dpg.does_item_exist("how_to_use_dots_dl"):
            return
        dpg.delete_item("how_to_use_dots_dl", children_only=True)
        active_idx = getattr(self, "_how_to_use_step", 0)
        x = self.s(2)
        cy = self.s(6)
        for idx in range(len(HOW_TO_USE_STEPS)):
            if idx == active_idx:
                pw = self.s(18)
                dpg.draw_rectangle(
                    (x, cy - self.s(3)),
                    (x + pw, cy + self.s(3)),
                    rounding=self.s(3),
                    fill=(0, 112, 224, 255),
                    color=(0, 112, 224, 255),
                    parent="how_to_use_dots_dl",
                )
                x += pw + self.s(6)
            else:
                r = self.s(3)
                dpg.draw_circle(
                    (x + r, cy),
                    r,
                    fill=(67, 71, 82, 255),
                    color=(67, 71, 82, 255),
                    parent="how_to_use_dots_dl",
                )
                x += r * 2 + self.s(6)

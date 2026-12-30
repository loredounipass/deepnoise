"""
DeepNoise UI Main View Mixin.
Constructs the Main view: hidden state widgets, view panel, header, scrollable
body, and the VBCable banner, microphone input, toggles, and actions cards.
"""

import dearpygui.dearpygui as dpg

class LayoutMainViewMixin:
    """Mixin for Main view panel construction."""

    def _build_hidden_state_widgets(self):
        """Creates hidden state widgets (active notice, checkboxes, VAD slider) referenced by controllers and tests."""
        # Hidden state widgets referenced by audio_controller / tests
        dpg.add_text(
            self._get_idle_status(),
            tag="active_notice",
            color=self._get_idle_color(),
            show=False,
        )
        dpg.add_checkbox(
            label="Set as Default Microphone while active",
            default_value=self.config.get("auto_route", True),
            callback=self.on_auto_route_toggled,
            tag="chk_auto_route",
            show=False,
        )
        dpg.add_checkbox(
            label="Music & Singing Mode (Bypasses AI filter, 800ms sustain)",
            default_value=self.config.get("music_mode", False),
            callback=self.on_music_mode_toggled,
            tag="chk_music_mode",
            show=False,
        )
        dpg.add_checkbox(
            label="Launch automatically on Windows startup",
            default_value=self.is_autostart_active,
            callback=self.on_autostart_toggled,
            tag="chk_autostart",
            show=False,
        )
        dpg.add_slider_float(
            default_value=self._vad_value,
            min_value=self._vad_min,
            max_value=self._vad_max,
            format="%.2f",
            callback=self.on_vad_slider_changed,
            tag="slider_vad",
            show=False,
        )

    def _build_main_view_panel(self, header_h, body_h, panel_w, panel_h):
        """Constructs the Main view panel: header bar, scrollable body with cards, and footer."""
        with dpg.child_window(
            tag="main_view_panel",
            pos=[1, 1],
            width=panel_w,
            height=panel_h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            show=True,
        ):
            # --- MAIN HEADER ---
            self._build_main_header(header_h)

            dpg.add_separator()

            # --- MAIN BODY ---
            self._build_main_body(body_h)

            dpg.add_separator()

            # --- MAIN FOOTER ---
            self._build_footer_bar("")

        dpg.bind_item_theme("main_view_panel", self.theme_view_panel)

    def _build_main_header(self, header_h):
        """Constructs the Main view header bar with app icon, title, Settings button, and window controls."""
        with dpg.child_window(
            tag="main_header_bar",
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
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(350))
                with dpg.table_row():
                    with dpg.group(horizontal=True, tag="main_hdr_left"):
                        if self.has_icon_texture:
                            dpg.add_image("app_icon_texture", width=self.s(26), height=self.s(26))
                        with dpg.group(tag="main_hdr_title_wrap"):
                            dpg.add_spacer(height=self.s(3))
                            dpg.add_text("DeepNoise", tag="main_hdr_title", color=[245, 245, 247])
                        dpg.bind_item_theme("main_hdr_title_wrap", self.theme_status_text_group)
                    dpg.bind_item_theme("main_hdr_left", self.theme_footer_row)

                    with dpg.group(horizontal=True, tag="main_hdr_right"):
                        dpg.add_button(
                            label="Settings",
                            tag="btn_open_settings",
                            callback=self.open_settings,
                            width=self.s(78),
                            height=self.s(29),
                        )
                        dpg.bind_item_theme("btn_open_settings", self.theme_header_settings_btn)
                        if self.font_small:
                            dpg.bind_item_font("btn_open_settings", self.font_small)

                        dpg.add_button(
                            label="AI asr",
                            tag="btn_ai_asr",
                            callback=self.open_ai_asr,
                            width=self.s(68),
                            height=self.s(29),
                        )
                        dpg.bind_item_theme("btn_ai_asr", self.theme_header_settings_btn)
                        if self.font_small:
                            dpg.bind_item_font("btn_ai_asr", self.font_small)

                        dpg.add_button(
                            label="Donations",
                            tag="btn_open_donations_main",
                            callback=self.open_donations,
                            width=self.s(96),
                            height=self.s(29),
                        )
                        dpg.bind_item_theme("btn_open_donations_main", self.theme_header_settings_btn)
                        if self.font_small:
                            dpg.bind_item_font("btn_open_donations_main", self.font_small)

                        self._build_window_controls("_main")
                    dpg.bind_item_theme("main_hdr_right", self.theme_footer_row)
        dpg.bind_item_theme("main_header_bar", self.theme_header_bar)
        if self.font_header:
            dpg.bind_item_font("main_hdr_title", self.font_header)

    def _build_main_body(self, body_h):
        """Constructs the Main view scrollable body hosting the VBCable banner, input/toggles/actions cards, and status bar."""
        with dpg.child_window(
            tag="main_body",
            width=-1,
            height=body_h,
            border=False,
            no_scrollbar=False,
            no_scroll_with_mouse=False,
            always_use_window_padding=True,
        ):
            # 1. Virtual Mic Readiness Banner
            self._build_vbcable_banner()

            dpg.add_spacer(height=self.s(10))

            # 2. Microphone Input Selection Card
            self._build_mic_input_card()

            dpg.add_spacer(height=self.s(10))

            # 3. Core Configuration Toggles Card
            self._build_toggles_card()

            dpg.add_spacer(height=self.s(10))

            # 4. Recessed Primary & Secondary Actions Dock
            self._build_actions_dock()

            dpg.add_spacer(height=self.s(10))

            # 5. Live Telemetry Status Line
            self._build_status_bar("_main")

        dpg.bind_item_theme("main_body", self.theme_body_area)

    def _build_vbcable_banner(self):
        """Constructs the Virtual Mic readiness banner with status badge, EQ animation, and action buttons."""
        with dpg.child_window(
            tag="status_card",
            width=-1,
            height=self.s(48),
            border=True,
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
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(8))
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(28))
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(62 if self.is_vbcable_installed else 96))
                with dpg.table_row():
                    # Left glowing vertical accent bar
                    with dpg.drawlist(width=self.s(6), height=self.s(28), tag="banner_accent_bar"):
                        dpg.draw_rectangle(
                            (0, self.s(2)),
                            (self.s(3.5), self.s(26)),
                            rounding=self.s(2),
                            fill=(126, 226, 168, 220),
                            color=(126, 226, 168, 220),
                            tag="banner_accent_bar_rect",
                        )

                    badge_dim = self.s(26)
                    with dpg.group(tag="banner_icon_wrap"):
                        with dpg.drawlist(width=badge_dim, height=badge_dim, tag="banner_check_badge"):
                            dpg.draw_circle((badge_dim / 2, badge_dim / 2), badge_dim / 2 - 1, fill=(21, 72, 46, 255), color=(54, 114, 80, 230))
                            if dpg.does_item_exist("ui_icon_check_green"):
                                pad = self.s(5)
                                dpg.draw_image("ui_icon_check_green", (pad, pad), (badge_dim - pad, badge_dim - pad))
                        with dpg.drawlist(width=badge_dim, height=badge_dim, tag="banner_warn_badge", show=False):
                            dpg.draw_circle((badge_dim / 2, badge_dim / 2), badge_dim / 2 - 1, fill=(78, 52, 22, 255), color=(165, 108, 42, 230))
                            if dpg.does_item_exist("ui_icon_warn_amber"):
                                pad = self.s(5)
                                dpg.draw_image("ui_icon_warn_amber", (pad, pad), (badge_dim - pad, badge_dim - pad))
                    dpg.bind_item_theme("banner_icon_wrap", self.theme_status_text_group)

                    with dpg.group(tag="status_text_group"):
                        dpg.add_spacer(height=self.s(4))
                        dpg.add_text("Virtual Mic: Ready for All Voice Apps & Games", tag="banner_text", color=[126, 226, 168])
                    dpg.bind_item_theme("status_text_group", self.theme_status_text_group)

                    with dpg.group(tag="status_btn_group"):
                        with dpg.group(horizontal=True, tag="banner_eq_pill"):
                            dpg.add_spacer(width=self.s(4))
                            eq_w, eq_h = self.s(56), self.s(26)
                            with dpg.drawlist(width=eq_w, height=eq_h, tag="banner_eq_dl"):
                                dpg.draw_rectangle(
                                    (0, 0),
                                    (eq_w, eq_h),
                                    rounding=self.s(6),
                                    fill=(14, 21, 18, 225),
                                    color=(54, 114, 80, 215),
                                )
                                base_heights = [self.s(6), self.s(12), self.s(8), self.s(14), self.s(10), self.s(6)]
                                bar_w = self.s(3.2)
                                gap = self.s(6.5)
                                sx = self.s(10)
                                by = eq_h - self.s(6)
                                for idx, bh in enumerate(base_heights):
                                    bx = sx + idx * gap
                                    dpg.draw_rectangle(
                                        (bx, by - bh),
                                        (bx + bar_w, by),
                                        rounding=self.s(1.6),
                                        fill=(126, 226, 168, 235),
                                        color=(126, 226, 168, 235),
                                        tag=f"banner_eq_bar_{idx}",
                                    )
                        dpg.add_button(
                            label="Install Driver",
                            callback=self.show_install_modal,
                            tag="banner_install_btn",
                            width=-1,
                            height=self.s(26),
                            show=False,
                        )
                        dpg.add_button(
                            label="How to Use",
                            callback=self.show_how_to_use_modal,
                            tag="banner_how_to_use_btn",
                            width=-1,
                            height=self.s(26),
                            show=False,
                        )
                    dpg.bind_item_theme("status_btn_group", self.theme_status_text_group)
        dpg.bind_item_theme("status_card", self.theme_status_card_ok)
        dpg.bind_item_theme("banner_install_btn", self.theme_banner_btn)
        dpg.bind_item_theme("banner_how_to_use_btn", self.theme_banner_btn)

    def _build_mic_input_card(self):
        """Constructs the Microphone Input selection card with device combo and selection hint."""
        with dpg.child_window(
            tag="mic_input_card",
            width=-1,
            height=self.s(94),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            with dpg.child_window(
                tag="mic_input_head",
                width=-1,
                height=self.s(36),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                with dpg.table(
                    tag="mic_hdr_table",
                    header_row=False,
                    policy=dpg.mvTable_SizingStretchProp,
                    borders_innerV=False,
                    borders_outerV=False,
                    borders_innerH=False,
                    borders_outerH=False,
                ):
                    dpg.add_table_column(init_width_or_weight=1.0)
                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(16))
                    with dpg.table_row():
                        with dpg.group(horizontal=True, tag="mic_hdr_row"):
                            self._add_card_icon_well("ui_icon_mic", "mic_hdr")
                            with dpg.group(tag="mic_hdr_lbl_wrap"):
                                dpg.add_spacer(height=self.s(2))
                                dpg.add_text("Microphone Input:", tag="mic_input_lbl", color=[245, 245, 247])
                            dpg.bind_item_theme("mic_hdr_lbl_wrap", self.theme_status_text_group)
                        dpg.bind_item_theme("mic_hdr_row", self.theme_footer_row)

                        with dpg.drawlist(width=self.s(14), height=self.s(20)):
                            dpg.draw_circle((self.s(7), self.s(11)), self.s(5.5), fill=(0, 112, 224, 70), color=(0, 112, 224, 70))
                            dpg.draw_circle((self.s(7), self.s(11)), self.s(3.0), fill=(0, 112, 224, 255), color=(10, 132, 255, 255))
                dpg.bind_item_theme("mic_hdr_table", self.theme_table_vflush)
            dpg.bind_item_theme("mic_input_head", self.theme_card_subhead)
            if self.font_header:
                dpg.bind_item_font("mic_input_lbl", self.font_header)

            dpg.add_separator()

            with dpg.child_window(
                tag="mic_input_body",
                width=-1,
                height=self.s(56),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                combo_items = list(self.device_map.keys())
                dpg.add_combo(
                    items=combo_items,
                    default_value=self._get_selected_input_label(),
                    callback=self.on_input_changed,
                    tag="input_combo",
                    no_arrow_button=True,
                    width=-1,
                )
                dpg.bind_item_theme("input_combo", self.theme_combo_dark)
            dpg.bind_item_theme("mic_input_body", self.theme_card_subbody)
        dpg.bind_item_theme("mic_input_card", self.theme_card_split)

        dpg.add_text("", tag="input_selection_hint", wrap=self.s(472), color=[255, 196, 107], show=False)

    def _build_toggles_card(self):
        """Constructs the core configuration toggles card (auto-route, music mode, autostart)."""
        with dpg.child_window(
            tag="toggles_card",
            width=-1,
            height=self.s(142),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            self._add_card_toggle_row(
                tag="chk_auto_route",
                label="Set as Default Microphone while active",
                initial_value=self.config.get("auto_route", True),
                on_click=lambda: self._on_toggle_switch_clicked("chk_auto_route"),
                icon_tex_tag="ui_icon_sliders",
                wrap_width=self.s(338),
                row_height=self.s(44),
            )
            dpg.add_separator()
            self._add_card_toggle_row(
                tag="chk_music_mode",
                label="Music & Singing Mode (Bypasses AI filter, 800ms sustain)",
                initial_value=self.config.get("music_mode", False),
                on_click=lambda: self._on_toggle_switch_clicked("chk_music_mode"),
                icon_tex_tag="ui_icon_music",
                wrap_width=self.s(338),
                row_height=self.s(52),
            )
            dpg.add_separator()
            self._add_card_toggle_row(
                tag="chk_autostart",
                label="Launch automatically on Windows startup",
                initial_value=self.is_autostart_active,
                on_click=lambda: self._on_toggle_switch_clicked("chk_autostart"),
                icon_tex_tag="ui_icon_power",
                wrap_width=self.s(338),
                row_height=self.s(44),
            )
        dpg.bind_item_theme("toggles_card", self.theme_card_split)

    def _build_actions_dock(self):
        """Constructs the recessed actions dock with CANCEL NOISE and voice test buttons."""
        with dpg.child_window(
            tag="actions_dock",
            width=-1,
            height=self.s(110),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            dpg.add_button(
                label="CANCEL NOISE",
                callback=self.toggle_stream,
                tag="btn_toggle",
                width=-1,
                height=self.s(41),
            )
            dpg.bind_item_theme("btn_toggle", self.theme_start_btn)

            dpg.add_spacer(height=self.s(8))

            dpg.add_button(
                label="Hear Myself (11s Voice Test)",
                callback=self.start_voice_test,
                tag="btn_voice_test",
                width=-1,
                height=self.s(41),
            )
            dpg.bind_item_theme("btn_voice_test", self.theme_voice_btn)

            dpg.add_spacer(height=self.s(6), tag="voice_test_spacer_toggle", show=False)

            self._add_toggle_row(
                tag="chk_voice_test_ai",
                label="Apply Noise Canceling to Voice Test Recording",
                initial_value=self.voice_test_ai_enabled,
                on_click=lambda: self._on_toggle_switch_clicked("chk_voice_test_ai"),
                show=False,
            )
        dpg.bind_item_theme("actions_dock", self.theme_actions_dock)

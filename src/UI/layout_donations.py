"""
DeepNoise UI Donations View Mixin.
Constructs the Donations overlay view: header, scrollable body with the USDT
support card, and the slide-in/out animation matching the Settings view pattern.
"""

import time

import dearpygui.dearpygui as dpg

DONATIONS_USDT_ADDRESS = "0x91a2b4dF6Ca3C09C5B5B170AD319D7fec2F8EEFD"

DONATIONS_INTRO = (
    "Donations help us keep developing DeepNoise and cover the expenses behind the "
    "product — keeping real-time AI noise cancellation free, private, and independent."
)

DONATIONS_NOTE = (
    "Works with USDT on Ethereum, Polygon, BSC, Arbitrum and other EVM networks."
)

DONATIONS_QR_TITLE = "Scan to donate"
DONATIONS_QR_SUB = "Any amount · Any EVM wallet"


class LayoutDonationsMixin:
    """Mixin for the Donations overlay view panel construction and slide animation."""

    def _build_donations_view_panel(self, header_h, body_h, panel_w, panel_h):
        """Constructs the Donations overlay view panel (slides in over the current view)."""
        with dpg.child_window(
            tag="donations_view_panel",
            pos=[panel_w + 1, 1],
            width=panel_w,
            height=panel_h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            show=False,
        ):
            # --- DONATIONS HEADER ---
            self._build_donations_header(header_h)

            dpg.add_separator()

            # --- DONATIONS BODY ---
            self._build_donations_body(body_h)

            dpg.add_separator()

            # --- DONATIONS FOOTER ---
            self._build_footer_bar("_donations")

        dpg.bind_item_theme("donations_view_panel", self.theme_view_panel)

    def _build_donations_header(self, header_h):
        """Constructs the Donations header bar: back button, title, and window controls."""
        with dpg.child_window(
            tag="donations_header_bar",
            width=-1,
            height=header_h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            with dpg.table(
                tag="donations_hdr_table",
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerV=False,
                borders_innerH=False,
                borders_outerH=False,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(92))
                with dpg.table_row():
                    with dpg.group(horizontal=True, tag="donations_hdr_left"):
                        b_back = dpg.add_image_button(
                            "ui_icon_back",
                            callback=self.close_donations,
                            tag="btn_donations_back",
                            width=self.s(16),
                            height=self.s(16),
                        )
                        dpg.bind_item_theme(b_back, self.theme_back_btn)
                        with dpg.group(tag="donations_hdr_title_wrap"):
                            dpg.add_spacer(height=self.s(3))
                            dpg.add_text("Donations", tag="donations_hdr_title", color=[245, 245, 247])
                        dpg.bind_item_theme("donations_hdr_title_wrap", self.theme_status_text_group)
                    dpg.bind_item_theme("donations_hdr_left", self.theme_footer_row)

                    with dpg.group(horizontal=True, tag="donations_hdr_right"):
                        self._build_window_controls("_donations")
                    dpg.bind_item_theme("donations_hdr_right", self.theme_footer_row)
        dpg.bind_item_theme("donations_header_bar", self.theme_header_bar)
        if self.font_header:
            dpg.bind_item_font("donations_hdr_title", self.font_header)

    def _build_donations_body(self, body_h):
        """Constructs the Donations body: support intro and the USDT card."""
        with dpg.child_window(
            tag="donations_body",
            width=-1,
            height=body_h,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            dpg.add_text(
                DONATIONS_INTRO,
                wrap=self.s(460),
                color=[164, 168, 178],
                tag="donations_intro",
            )
            dpg.add_spacer(height=self.s(16))
            self._build_donations_card()
        dpg.bind_item_theme("donations_body", self.theme_body_area)
        if self.font_small:
            dpg.bind_item_font("donations_intro", self.font_small)

    def _build_donations_card(self):
        """Constructs the USDT support glass card with wallet address, copy button, and QR."""
        with dpg.child_window(
            tag="donations_card",
            width=-1,
            height=self.s(308),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            # Card header: USDT logo + title
            with dpg.child_window(
                tag="donations_card_head",
                width=-1,
                height=self.s(56),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                with dpg.group(horizontal=True, tag="donations_card_hdr_row"):
                    if dpg.does_item_exist("usdt_logo_texture"):
                        dpg.add_image("usdt_logo_texture", width=self.s(40), height=self.s(40))
                    with dpg.group(tag="donations_card_title_wrap"):
                        dpg.add_spacer(height=self.s(4))
                        dpg.add_text("Support DeepNoise", tag="donations_card_title", color=[245, 245, 247])
                        dpg.add_text("USDT · Multichain (EVM networks)", tag="donations_card_sub", color=[142, 145, 155])
                    dpg.bind_item_theme("donations_card_title_wrap", self.theme_status_text_group)
                dpg.bind_item_theme("donations_card_hdr_row", self.theme_footer_row)
            dpg.bind_item_theme("donations_card_head", self.theme_card_subhead)

            dpg.add_separator()

            # Card body: address field + copy button + QR + network note
            with dpg.child_window(
                tag="donations_card_body",
                width=-1,
                height=self.s(248),
                border=False,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                with dpg.child_window(
                    tag="donations_addr_box",
                    width=-1,
                    height=self.s(40),
                    border=True,
                    no_scrollbar=True,
                    no_scroll_with_mouse=True,
                    always_use_window_padding=True,
                ):
                    with dpg.group(horizontal=True, tag="donations_addr_inner"):
                        with dpg.group(tag="donations_addr_text_wrap"):
                            dpg.add_spacer(height=self.s(4))
                            dpg.add_text(
                                DONATIONS_USDT_ADDRESS,
                                tag="donations_addr_text",
                                color=[127, 181, 255],
                            )
                            if self.font_mono:
                                dpg.bind_item_font("donations_addr_text", self.font_mono)
                        b_copy = dpg.add_button(
                            label="Copy",
                            tag="btn_copy_usdt",
                            callback=self._copy_usdt_address,
                            width=self.s(52),
                            height=self.s(26),
                        )
                        dpg.bind_item_theme(b_copy, self.theme_secondary_btn)
                    dpg.bind_item_theme("donations_addr_inner", self.theme_footer_row)
                dpg.bind_item_theme("donations_addr_box", self.theme_status_pill)

                dpg.add_spacer(height=self.s(12))

                # QR code section: scan-to-donate (pre-generated wallet QR asset)
                with dpg.group(horizontal=True, tag="donations_qr_row"):
                    if dpg.does_item_exist("donations_qr_texture"):
                        dpg.add_image(
                            "donations_qr_texture",
                            width=self.s(100),
                            height=self.s(100),
                        )
                    with dpg.group(tag="donations_qr_text_wrap"):
                        dpg.add_spacer(height=self.s(30))
                        dpg.add_text(
                            DONATIONS_QR_TITLE,
                            tag="donations_qr_title",
                            color=[245, 245, 247],
                        )
                        dpg.add_text(
                            DONATIONS_QR_SUB,
                            tag="donations_qr_sub",
                            color=[142, 145, 155],
                        )
                    dpg.bind_item_theme("donations_qr_text_wrap", self.theme_status_text_group)
                dpg.bind_item_theme("donations_qr_row", self.theme_footer_row)

                dpg.add_spacer(height=self.s(10))
                dpg.add_text(
                    DONATIONS_NOTE,
                    wrap=self.s(430),
                    color=[142, 145, 155],
                    tag="donations_note",
                )
                if self.font_small:
                    dpg.bind_item_font("donations_note", self.font_small)
            dpg.bind_item_theme("donations_card_body", self.theme_card_subbody)
        dpg.bind_item_theme("donations_card", self.theme_card_split)
        if self.font_header:
            dpg.bind_item_font("donations_card_title", self.font_header)
        if self.font_small:
            dpg.bind_item_font("donations_card_sub", self.font_small)
        if self.font_btn:
            dpg.bind_item_font("donations_qr_title", self.font_btn)
        if self.font_small:
            dpg.bind_item_font("donations_qr_sub", self.font_small)

    # ------------------------------------------------------------------
    # Donations slide animation (overlay over the current view)
    # ------------------------------------------------------------------
    def open_donations(self, sender=None, app_data=None):
        """Slides the Donations view in from the right, over the current view."""
        if not getattr(self, "_ui_built", False):
            return
        if not dpg.does_item_exist("donations_view_panel"):
            return
        anim = getattr(self, "_donations_slide_anim", None)
        if anim is not None and not anim.get("closing"):
            return  # already opening or open
        w = getattr(self, "_panel_w", self.s(514))
        dpg.show_item("donations_view_panel")
        dpg.set_item_pos("donations_view_panel", [w + 1, 1])
        self._donations_slide_anim = {
            "start": time.perf_counter(),
            "duration": 0.22,
            "from_x": w + 1,
            "to_x": 1,
            "closing": False,
        }

    def close_donations(self, sender=None, app_data=None):
        """Slides the Donations view back out to the right."""
        if not getattr(self, "_ui_built", False):
            return
        if not dpg.does_item_exist("donations_view_panel"):
            return
        anim = getattr(self, "_donations_slide_anim", None)
        if anim is not None and anim.get("closing"):
            return  # already closing
        w = getattr(self, "_panel_w", self.s(514))
        dpg.show_item("donations_view_panel")
        dpg.set_item_pos("donations_view_panel", [1, 1])
        self._donations_slide_anim = {
            "start": time.perf_counter(),
            "duration": 0.22,
            "from_x": 1,
            "to_x": w + 1,
            "closing": True,
        }

    def _sync_donations(self):
        """Per-frame: drives the Donations slide animation and copy-button feedback."""
        anim = getattr(self, "_donations_slide_anim", None)
        if anim is not None and dpg.does_item_exist("donations_view_panel"):
            p = min(1.0, (time.perf_counter() - anim["start"]) / anim["duration"])
            ease = 1.0 - (1.0 - p) ** 3
            x = int(round(anim["from_x"] + (anim["to_x"] - anim["from_x"]) * ease))
            dpg.set_item_pos("donations_view_panel", [x, 1])
            if p >= 1.0:
                self._donations_slide_anim = None
                if anim.get("closing"):
                    dpg.hide_item("donations_view_panel")

        feedback_until = getattr(self, "_usdt_copy_feedback_until", 0)
        if feedback_until and time.perf_counter() > feedback_until:
            self._usdt_copy_feedback_until = 0
            if dpg.does_item_exist("btn_copy_usdt"):
                dpg.configure_item("btn_copy_usdt", label="Copy")

    def _copy_usdt_address(self):
        """Copies the USDT wallet address to the clipboard with brief feedback."""
        try:
            dpg.set_clipboard_text(DONATIONS_USDT_ADDRESS)
        except Exception:
            return
        if dpg.does_item_exist("btn_copy_usdt"):
            dpg.configure_item("btn_copy_usdt", label="Copied!")
        self._usdt_copy_feedback_until = time.perf_counter() + 1.5
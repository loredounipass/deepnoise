"""
DeepNoise UI Layout Controls Mixin.
Custom interactive controls and per-frame animation sync: VAD threshold
slider, banner EQ animation, button icon overlays, and render-frame updates.
"""

import math
import time

import dearpygui.dearpygui as dpg

class LayoutControlsMixin:
    """Mixin for custom controls and per-frame animation synchronization."""

    def _draw_vad_slider(self):
        """Draws the custom continuous Voice Sensitivity Threshold slider track, fill, and thumb."""
        if not dpg.does_item_exist("slider_vad_dl"):
            return
        dpg.delete_item("slider_vad_dl", children_only=True)
        w = getattr(self, "_vad_slider_w", self.s(450))
        h = getattr(self, "_vad_slider_h", self.s(24))
        pad_x = self.s(8)
        x0 = pad_x
        x1 = max(x0 + 10, w - pad_x)
        cy = h / 2.0
        track_half = self.s(3)

        val = getattr(self, "_vad_value", 0.70)
        t = max(0.0, min(1.0, (val - self._vad_min) / (self._vad_max - self._vad_min)))
        thumb_x = x0 + t * (x1 - x0)

        # Recessed track
        dpg.draw_rectangle(
            (x0, cy - track_half),
            (x1, cy + track_half),
            rounding=track_half,
            fill=(14, 15, 19, 255),
            color=(67, 71, 82, 220),
            parent="slider_vad_dl",
        )
        # Filled blue portion
        if thumb_x > x0 + 1:
            dpg.draw_rectangle(
                (x0, cy - track_half),
                (max(x0 + track_half * 2, thumb_x), cy + track_half),
                rounding=track_half,
                fill=(0, 112, 224, 255),
                color=(0, 112, 224, 255),
                parent="slider_vad_dl",
            )
        # Circular thumb (blue ring + bright center)
        dpg.draw_circle(
            (thumb_x, cy),
            self.s(8),
            fill=(0, 112, 224, 255),
            color=(0, 112, 224, 255),
            parent="slider_vad_dl",
        )
        dpg.draw_circle(
            (thumb_x, cy),
            self.s(5.5),
            fill=(245, 245, 247, 255),
            color=(245, 245, 247, 255),
            parent="slider_vad_dl",
        )

    def _update_vad_from_mouse(self):
        """Updates VAD slider value from current mouse X coordinate."""
        if not dpg.does_item_exist("slider_vad_dl"):
            return
        try:
            mx = dpg.get_mouse_pos(local=False)[0]
            rect_min_x = dpg.get_item_rect_min("slider_vad_dl")[0]
            w = getattr(self, "_vad_slider_w", self.s(450))
            pad_x = self.s(8)
            x0 = pad_x
            x1 = max(x0 + 10, w - pad_x)
            local_x = mx - rect_min_x
            t = max(0.0, min(1.0, (local_x - x0) / (x1 - x0)))
            new_val = round(self._vad_min + t * (self._vad_max - self._vad_min), 2)
            if abs(new_val - self._vad_value) >= 0.005:
                self._vad_value = new_val
                self._draw_vad_slider()
                if dpg.does_item_exist("threshold_readout"):
                    dpg.configure_item("threshold_readout", label=f"{new_val:.2f}")
                if dpg.does_item_exist("slider_vad"):
                    dpg.set_value("slider_vad", new_val)
                self.on_vad_slider_changed("slider_vad", new_val)
        except Exception:
            pass

    def _on_vad_drawlist_clicked(self, sender=None, app_data=None):
        """Starts dragging the custom VAD threshold slider."""
        self._vad_dragging = True
        self._update_vad_from_mouse()

    def _sync_banner_eq_animation(self):
        """Animates the 6 vertical EQ bars in the Virtual Mic banner (~15fps smooth breathe)."""
        if not dpg.does_item_exist("banner_eq_pill") or not dpg.is_item_visible("banner_eq_pill"):
            return
        now = time.perf_counter()
        if now - getattr(self, "_eq_last_step", 0.0) < 0.065:
            return
        self._eq_last_step = now

        eq_h = self.s(26)
        bar_w = self.s(3.2)
        gap = self.s(6.5)
        sx = self.s(10)
        by = eq_h - self.s(6)
        max_heights = [self.s(6), self.s(12), self.s(8), self.s(14), self.s(10), self.s(6)]
        delays = [0.0, 0.3, 0.6, 0.15, 0.45, 0.75]

        for idx, (mh, dly) in enumerate(zip(max_heights, delays)):
            btag = f"banner_eq_bar_{idx}"
            if not dpg.does_item_exist(btag):
                continue
            phase = 0.5 + 0.5 * math.sin((now + dly) * (2.0 * math.pi / 2.2))
            bh = mh * (0.55 + 0.45 * phase)
            alpha = int(190 + 65 * phase)
            bx = sx + idx * gap
            dpg.configure_item(
                btag,
                pmin=(bx, by - bh),
                pmax=(bx + bar_w, by),
                fill=(126, 226, 168, alpha),
                color=(126, 226, 168, alpha),
            )

    def _sync_button_icon_overlays(self):
        """Positions crisp overlay icons, combo accent bar/chevron, and CANCEL LED clipped to stage."""
        if not dpg.does_item_exist("viewport_overlay_layer"):
            return
        modal_open = dpg.does_item_exist("modal_vbcable") and dpg.is_item_shown("modal_vbcable")
        if modal_open:
            dpg.configure_item("viewport_overlay_layer", show=False)
            return
        # The Donations overlay covers the view; hide the main/settings overlay
        # icons (drawn on the front viewport layer) so they don't render on top
        # of the opaque Donations panel. Robust: hide the layer AND each icon
        # individually, and treat the slide animation as "active" too.
        donations_active = getattr(self, "_donations_slide_anim", None) is not None or (
            dpg.does_item_exist("donations_view_panel") and dpg.is_item_shown("donations_view_panel")
        )
        if donations_active:
            dpg.configure_item("viewport_overlay_layer", show=False)
            for _ov in ("ov_top_specular", "ov_combo_accent", "ov_icon_unfold",
                        "ov_cancel_led_halo", "ov_cancel_led", "ov_icon_settings",
                        "ov_icon_ai_asr", "ov_icon_toggle", "ov_icon_voice_test",
                        "ov_icon_next", "ov_icon_donations_main", "ov_icon_donations"):
                if dpg.does_item_exist(_ov):
                    dpg.configure_item(_ov, show=False)
            return
        dpg.configure_item("viewport_overlay_layer", show=True)

        vp_w = max(1, dpg.get_viewport_client_width())
        clip_l = float(self.s(5))
        clip_r = float(vp_w - self.s(5))

        # 1. Button icon overlays
        # Per-spec optical lift: font_btn buttons (taller, 16px label) need the icon
        # lifted to align with the label's optical center; font_small header buttons
        # (29px) align centered with no lift.
        specs = [
            ("btn_open_settings", "ov_icon_settings", self.s(14), 0.72, "left", self.font_small, self.s(5), 0.0),
            ("btn_ai_asr", "ov_icon_ai_asr", self.s(14), 0.72, "left", self.font_small, self.s(5), 0.0),
            ("btn_open_donations_main", "ov_icon_donations_main", self.s(14), 0.72, "left", self.font_small, self.s(5), 0.0),
            ("btn_open_donations", "ov_icon_donations", self.s(14), 0.72, "left", self.font_small, self.s(5), 0.0),
            ("btn_toggle", "ov_icon_toggle", self.s(17), 0.535, "left", self.font_btn, self.s(11), 0.135),
            ("btn_voice_test", "ov_icon_voice_test", self.s(17), 0.535, "left", self.font_btn, self.s(11), 0.135),
            ("btn_how_to_use_next", "ov_icon_next", self.s(13), 0.34, "right", self.font_small, self.s(5), 0.0),
        ]
        for btn_tag, ov_tag, icon_sz, align_x, side, font_used, gap, lift in specs:
            if not dpg.does_item_exist(ov_tag):
                continue
            if not dpg.does_item_exist(btn_tag) or not dpg.is_item_visible(btn_tag):
                dpg.configure_item(ov_tag, show=False)
                continue
            cfg = dpg.get_item_configuration(btn_tag)
            if btn_tag == "btn_voice_test" and isinstance(cfg, dict) and not cfg.get("enabled", True):
                dpg.configure_item(ov_tag, show=False)
                continue

            bmin = dpg.get_item_rect_min(btn_tag)
            bsize = dpg.get_item_rect_size(btn_tag)
            if not bmin or not bsize or bsize[0] <= 2 or bsize[1] <= 2:
                dpg.configure_item(ov_tag, show=False)
                continue
            if bmin[0] + bsize[0] <= clip_l or bmin[0] >= clip_r:
                dpg.configure_item(ov_tag, show=False)
                continue

            label = str(dpg.get_item_label(btn_tag) or "")
            tsize = dpg.get_text_size(label, font=font_used) if font_used else dpg.get_text_size(label)
            tw = float(tsize[0]) if tsize else float(len(label) * self.s(7))
            text_x = bmin[0] + max(0.0, (bsize[0] - tw) * align_x)

            ix0 = (text_x - gap - icon_sz) if side == "left" else (text_x + tw + gap)
            iy0 = bmin[1] + (bsize[1] - icon_sz) * 0.5 - icon_sz * lift
            ix1 = ix0 + icon_sz
            iy1 = iy0 + icon_sz

            if ix1 <= clip_l or ix0 >= clip_r:
                dpg.configure_item(ov_tag, show=False)
                continue

            c_x0 = max(clip_l, ix0)
            c_x1 = min(clip_r, ix1)
            u0 = (c_x0 - ix0) / float(icon_sz)
            u1 = (c_x1 - ix0) / float(icon_sz)
            dpg.configure_item(ov_tag, pmin=[c_x0, iy0], pmax=[c_x1, iy1], uv_min=[u0, 0.0], uv_max=[u1, 1.0], show=True)

        # 2. CANCEL NOISE right-side status LED dot
        if dpg.does_item_exist("btn_toggle") and dpg.is_item_visible("btn_toggle"):
            bmin = dpg.get_item_rect_min("btn_toggle")
            bsize = dpg.get_item_rect_size("btn_toggle")
            if bmin and bsize and bsize[0] > 20:
                cx = bmin[0] + bsize[0] - self.s(15)
                cy = bmin[1] + bsize[1] * 0.5
                if clip_l + 4 < cx < clip_r - 4:
                    dpg.configure_item("ov_cancel_led_halo", center=[cx, cy], show=True)
                    dpg.configure_item("ov_cancel_led", center=[cx, cy], show=True)
                else:
                    dpg.configure_item("ov_cancel_led_halo", show=False)
                    dpg.configure_item("ov_cancel_led", show=False)
            else:
                dpg.configure_item("ov_cancel_led_halo", show=False)
                dpg.configure_item("ov_cancel_led", show=False)
        else:
            dpg.configure_item("ov_cancel_led_halo", show=False)
            dpg.configure_item("ov_cancel_led", show=False)

        # 3. Microphone Input combo left vertical blue bar & right double chevron
        if dpg.does_item_exist("input_combo") and dpg.is_item_visible("input_combo"):
            cmin = dpg.get_item_rect_min("input_combo")
            csize = dpg.get_item_rect_size("input_combo")
            if cmin and csize and csize[0] > 30:
                bar_x0 = cmin[0] + self.s(10)
                bar_x1 = bar_x0 + self.s(3.2)
                bar_y0 = cmin[1] + self.s(7)
                bar_y1 = cmin[1] + csize[1] - self.s(7)
                if bar_x1 > clip_l and bar_x0 < clip_r:
                    dpg.configure_item(
                        "ov_combo_accent",
                        pmin=[max(clip_l, bar_x0), bar_y0],
                        pmax=[min(clip_r, bar_x1), bar_y1],
                        show=True,
                    )
                else:
                    dpg.configure_item("ov_combo_accent", show=False)

                if dpg.does_item_exist("ov_icon_unfold"):
                    usz = self.s(15)
                    ux0 = cmin[0] + csize[0] - usz - self.s(10)
                    uy0 = cmin[1] + (csize[1] - usz) * 0.5
                    ux1 = ux0 + usz
                    uy1 = uy0 + usz
                    if ux1 > clip_l and ux0 < clip_r:
                        cx0 = max(clip_l, ux0)
                        cx1 = min(clip_r, ux1)
                        dpg.configure_item(
                            "ov_icon_unfold",
                            pmin=[cx0, uy0],
                            pmax=[cx1, uy1],
                            uv_min=[(cx0 - ux0) / float(usz), 0.0],
                            uv_max=[(cx1 - ux0) / float(usz), 1.0],
                            show=True,
                        )
                    else:
                        dpg.configure_item("ov_icon_unfold", show=False)
            else:
                dpg.configure_item("ov_combo_accent", show=False)
                if dpg.does_item_exist("ov_icon_unfold"):
                    dpg.configure_item("ov_icon_unfold", show=False)
        else:
            dpg.configure_item("ov_combo_accent", show=False)
            if dpg.does_item_exist("ov_icon_unfold"):
                dpg.configure_item("ov_icon_unfold", show=False)

    def _on_render_frame(self):
        """Per-frame UI updates: slide animation, EQ animation, slider dragging, overlays."""
        if not getattr(self, "_ui_built", False):
            return

        # 1. Step slide transition if active
        anim = getattr(self, "_slide_anim", None)
        if anim is not None:
            w = getattr(self, "_panel_w", self.s(514))
            p = min(1.0, (time.perf_counter() - anim["start"]) / anim["duration"])
            ease = 1.0 - (1.0 - p) ** 3
            main_x = int(round(anim["from_x"] + (anim["to_x"] - anim["from_x"]) * ease))
            if dpg.does_item_exist("main_view_panel"):
                dpg.set_item_pos("main_view_panel", [main_x, 1])
            if dpg.does_item_exist("settings_view_panel"):
                dpg.set_item_pos("settings_view_panel", [main_x + w, 1])
            if p >= 1.0:
                self._slide_anim = None
                if self._active_view == "settings":
                    dpg.hide_item("main_view_panel")
                    dpg.set_item_pos("settings_view_panel", [1, 1])
                else:
                    dpg.hide_item("settings_view_panel")
                    dpg.set_item_pos("main_view_panel", [1, 1])

        # 2. Handle active VAD slider drag
        if getattr(self, "_vad_dragging", False):
            if dpg.is_mouse_button_down(dpg.mvMouseButton_Left):
                self._update_vad_from_mouse()
            else:
                self._vad_dragging = False

        # 3. Animate Virtual Mic EQ badge bars
        self._sync_banner_eq_animation()

        # 4. Sync visible status displays from active_notice
        self._sync_status_displays()

        # 5. Sync icon overlays, combo indicators, and CANCEL LED
        self._sync_button_icon_overlays()

        # 6. Donations overlay slide animation + copy-button feedback
        self._sync_donations()

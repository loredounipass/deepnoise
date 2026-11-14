"""
DeepNoise Dialog Modals.
Contains driver installer modal and user documentation modal.
"""
import time
import threading
import dearpygui.dearpygui as dpg

from src.devices import install_vbcable_driver


class ModalsMixin:
    """Mixin providing VB-Cable installation and How to Use documentation modals."""

    def run_driver_install_thread(self):
        """Runs silent VB-Cable installation in background."""
        dpg.show_item("install_spinner")
        dpg.set_value(
            "install_status_text",
            "Installing VB-Audio Virtual Cable...\n\n"
            "A Windows permission prompt (UAC) may appear.\n"
            "Please click 'Yes' to allow the installation."
        )
        dpg.configure_item("btn_install_confirm", enabled=False)
        dpg.configure_item("btn_install_cancel", enabled=False)

        def worker():
            success = install_vbcable_driver()

            # Robust polling loop: Wait for Windows AudioEndpointBuilder and Audiosrv to register endpoints
            # Check every 1.0s up to 10 seconds
            for _ in range(10):
                time.sleep(1.0)
                self._refresh_devices(reinit_portaudio=True)
                if self.is_vbcable_installed:
                    break

            dpg.hide_item("install_spinner")
            dpg.hide_item("modal_buttons_row")
            dpg.show_item("btn_install_done")

            if self.is_vbcable_installed:
                dpg.set_value(
                    "install_status_text",
                    "Virtual Audio Driver Installed & Ready!\n\n"
                    "No restart required. Clean, denoised audio is now\n"
                    "ready for all your games and voice apps."
                )
                self._update_cable_banner()
            elif success:
                dpg.set_value(
                    "install_status_text",
                    "Driver Setup Completed!\n\n"
                    "If the device does not appear immediately,\n"
                    "a quick Windows restart will finalize it."
                )
                self._update_cable_banner()
            else:
                dpg.set_value(
                    "install_status_text",
                    "Installation was cancelled or failed.\n\n"
                    "You can continue using Headphone Monitor Mode."
                )

        threading.Thread(target=worker, daemon=True).start()

    def on_install_done_click(self, sender, app_data):
        dpg.hide_item("modal_vbcable")
        self._refresh_devices(reinit_portaudio=True)
        self._update_cable_banner()

    def on_install_skip_click(self, sender, app_data):
        dpg.hide_item("modal_vbcable")
        self._refresh_devices(reinit_portaudio=True)
        self._update_cable_banner()

    def show_install_modal(self, sender=None, app_data=None):
        self._refresh_devices(reinit_portaudio=True)
        if self.is_vbcable_installed:
            self._update_cable_banner()
            return
        dpg.show_item("modal_buttons_row")
        dpg.configure_item("btn_install_confirm", enabled=True)
        dpg.configure_item("btn_install_cancel", enabled=True)
        dpg.hide_item("btn_install_done")
        dpg.hide_item("install_spinner")
        dpg.set_value(
            "install_status_text",
            "To send clean, noise-free audio into games, voice chats,\n"
            "and calls, the Virtual Audio driver is required.\n\n"
            "Do you want me to install this now?"
        )
        if dpg.does_item_exist("modal_vbcable"):
            try:
                vp_w = dpg.get_viewport_client_width()
                vp_h = dpg.get_viewport_client_height()
                w = min(self.s(450), vp_w - self.s(20))
                h = min(self.s(240), vp_h - self.s(20))
                dpg.configure_item("modal_vbcable", width=w, height=h)
                dpg.set_item_pos("modal_vbcable", [max(0, (vp_w - w) // 2), max(0, (vp_h - h) // 2)])
            except Exception:
                pass
            dpg.show_item("modal_vbcable")

    def show_how_to_use_modal(self, sender=None, app_data=None):
        """Displays the How to Use DeepNoise modal dialog, dynamically centered on the active viewport."""
        if dpg.does_item_exist("modal_how_to_use"):
            try:
                vp_w = dpg.get_viewport_client_width()
                vp_h = dpg.get_viewport_client_height()
                w = min(self.s(470), vp_w - self.s(20))
                h = min(self.s(540), vp_h - self.s(20))
                dpg.configure_item("modal_how_to_use", width=w, height=h)
                dpg.set_item_pos("modal_how_to_use", [max(0, (vp_w - w) // 2), max(0, (vp_h - h) // 2)])
                if dpg.does_item_exist("how_to_use_scroll_area"):
                    dpg.set_y_scroll("how_to_use_scroll_area", 0.0)
            except Exception:
                pass
            dpg.show_item("modal_how_to_use")

    def _build_modals(self):
        """Builds VB-Cable install modal and How to Use documentation modal."""
        # --- MODAL: VB-CABLE SETUP ---
        base_vp_w = self.s(520)
        base_vp_h = self.s(652)
        modal_w = min(self.s(450), base_vp_w - self.s(20))
        modal_h = min(self.s(240), base_vp_h - self.s(20))
        modal_x = max(0, (base_vp_w - modal_w) // 2)
        modal_y = max(0, (base_vp_h - modal_h) // 2)
        with dpg.window(
            label="Virtual Audio Cable Setup",
            modal=True,
            show=False,
            tag="modal_vbcable",
            no_resize=True,
            no_move=True,
            no_scrollbar=True,
            width=modal_w,
            height=modal_h,
            pos=[modal_x, modal_y]
        ):
            dpg.add_text(
                "To send clean, noise-free audio into games, voice chats,\n"
                "and calls, the Virtual Audio driver is required.\n\n"
                "Do you want me to install this now?",
                tag="install_status_text",
                color=[35, 45, 60]
            )
            dpg.add_spacer(height=self.s(8))
            dpg.add_loading_indicator(tag="install_spinner", show=False, radius=float(self.s(3)), color=[35, 115, 225], secondary_color=[200, 215, 235])
            dpg.add_spacer(height=self.s(8))

            with dpg.group(horizontal=True, tag="modal_buttons_row"):
                dpg.add_button(
                    label="Install (1-Click)",
                    callback=lambda s, a: self.run_driver_install_thread(),
                    tag="btn_install_confirm",
                    width=self.s(180),
                    height=self.s(34)
                )
                dpg.add_button(
                    label="Not Now",
                    callback=self.on_install_skip_click,
                    tag="btn_install_cancel",
                    width=self.s(110),
                    height=self.s(34)
                )

            with dpg.group(horizontal=True):
                dpg.add_spacer(width=(modal_w - self.s(130)) // 2 - self.s(18))
                dpg.add_button(
                    label="OK",
                    callback=self.on_install_done_click,
                    tag="btn_install_done",
                    show=False,
                    width=self.s(130),
                    height=self.s(34)
                )
        dpg.bind_item_theme("modal_vbcable", self.theme_modal)
        dpg.bind_item_theme("btn_install_confirm", self.theme_voice_btn)
        dpg.bind_item_theme("btn_install_cancel", self.theme_secondary_btn)
        dpg.bind_item_theme("btn_install_done", self.theme_voice_btn)

        # --- MODAL: HOW TO USE DEEPNOISE ---
        guide_w = min(self.s(470), base_vp_w - self.s(20))
        guide_h = min(self.s(540), base_vp_h - self.s(20))
        guide_x = max(0, (base_vp_w - guide_w) // 2)
        guide_y = max(0, (base_vp_h - guide_h) // 2)
        with dpg.window(
            label="DeepNoise Documentation & User Guide",
            modal=True,
            show=False,
            tag="modal_how_to_use",
            no_resize=True,
            no_move=True,
            no_scrollbar=True,
            width=guide_w,
            height=guide_h,
            pos=[guide_x, guide_y]
        ):
            with dpg.child_window(
                tag="how_to_use_scroll_area",
                width=-1,
                height=-1,
                border=False,
                no_scrollbar=False,
            ):
                dpg.add_spacer(height=self.s(6))

                # 1. Microphone Input
                dpg.add_text("1. Microphone Input", color=[20, 105, 215], tag="doc_title_1")
                dpg.add_text(
                    "Selects your physical recording source (microphone, headset, or USB interface). "
                    "DeepNoise interfaces directly with Windows CoreAudio / WASAPI at 48kHz with ultra-low latency. "
                    "Switching microphones reconfigures the audio pipeline in real time.",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )
                dpg.add_spacer(height=self.s(4))
                dpg.add_separator()
                dpg.add_spacer(height=self.s(4))

                # 2. Microphone Boost
                dpg.add_text("2. Microphone Boost (0 dB, +5 dB, +10 dB, +15 dB)", color=[20, 105, 215], tag="doc_title_2")
                dpg.add_text(
                    "Provides clean digital pre-amplification before neural processing. "
                    "Ideal for low-gain headsets or distant laptop microphones. "
                    "Ensures the AI noise model receives an optimal signal level without audio clipping.",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )
                dpg.add_spacer(height=self.s(4))
                dpg.add_separator()
                dpg.add_spacer(height=self.s(4))

                # 3. Voice Sensitivity Threshold
                dpg.add_text("3. Voice Sensitivity Threshold", color=[20, 105, 215], tag="doc_title_3")
                dpg.add_text(
                    "Calibrates the neural Voice Activity Detection (VAD) adaptive gate.\n"
                    "- Higher values (0.70 - 0.95): Closes the gate more aggressively; best for noisy environments with loud mechanical keyboards or background chatter.\n"
                    "- Lower values (0.20 - 0.40): Keeps the gate sensitive for quiet speech, whispering, and nuanced vocals.",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )
                dpg.add_spacer(height=self.s(4))
                dpg.add_separator()
                dpg.add_spacer(height=self.s(4))

                # 4. Set as Default Microphone while active
                dpg.add_text("4. Set as Default Microphone while active", color=[20, 105, 215], tag="doc_title_4")
                dpg.add_text(
                    "Automates system-wide audio routing. When CANCEL NOISE is active, "
                    "DeepNoise sets Windows Default Recording and Communication device to 'CABLE Output'. "
                    "When stopped or closed, your original physical microphone is restored instantly with zero app restarts.",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )
                dpg.add_spacer(height=self.s(4))
                dpg.add_separator()
                dpg.add_spacer(height=self.s(4))

                # 5. Music & Singing Mode
                dpg.add_text("5. Music & Singing Mode", color=[20, 105, 215], tag="doc_title_5")
                dpg.add_text(
                    "Optimized for singing, musical instruments, and continuous vocal expressions. "
                    "Extends vocal hangover sustain from 320ms to 800ms and bypasses speech suppression "
                    "to preserve natural acoustic resonance, sustained notes, and musical dynamics.",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )
                dpg.add_spacer(height=self.s(4))
                dpg.add_separator()
                dpg.add_spacer(height=self.s(4))

                # 6. Launch automatically on Windows startup
                dpg.add_text("6. Launch automatically on Windows startup", color=[20, 105, 215], tag="doc_title_6")
                dpg.add_text(
                    "Registers DeepNoise in Windows Startup (HKCU Run). "
                    "Launches minimized to the System Tray on boot so your microphone is always clean "
                    "and ready, consuming near-zero idle CPU.",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )
                dpg.add_spacer(height=self.s(4))
                dpg.add_separator()
                dpg.add_spacer(height=self.s(4))

                # 7. CANCEL NOISE
                dpg.add_text("7. CANCEL NOISE (Main Engine)", color=[20, 105, 215], tag="doc_title_7")
                dpg.add_text(
                    "Activates the real-time AI noise suppression engine. "
                    "Executes high-pass filtering (80Hz), RNNoise deep neural network inference (<10ms latency), "
                    "transient suppression, and adaptive gating. Click again to stop and restore physical mic.",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )
                dpg.add_spacer(height=self.s(4))
                dpg.add_separator()
                dpg.add_spacer(height=self.s(4))

                # 8. Hear Myself (Voice Test)
                dpg.add_text("8. Hear Myself (Voice Test & A/B Comparison)", color=[20, 105, 215], tag="doc_title_8")
                dpg.add_text(
                    "Instant voice preview and A/B filter verification studio:\n"
                    "- Zero Disk Usage: Audio is stored strictly in RAM.\n"
                    "- 2-Step Flow: Click 'Hear Myself' to reveal the Noise Canceling toggle and 'Start Test'. Click 'Start Test' to begin.\n"
                    "- Live Noise Canceling Toggle: Flip the switch while playing to hear live comparison between raw background noise and crystal-clear voice.\n"
                    "- Instant Stop: Stop anytime during test with 'Stop Test'.",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )
                dpg.add_spacer(height=self.s(4))
                dpg.add_separator()
                dpg.add_spacer(height=self.s(4))

                # Integration Tip
                dpg.add_text("Pro Tip: App-Specific Audio Settings", color=[18, 140, 68], tag="doc_title_tip")
                dpg.add_text(
                    "If an app or game (e.g., Discord, CS:GO, Call of Duty) does not follow Windows Default Device, "
                    "go to its in-game audio settings and explicitly set:\n"
                    "Microphone / Input -> CABLE Output (VB-Audio Virtual Cable)",
                    color=[45, 55, 72],
                    wrap=self.s(390)
                )

                dpg.add_spacer(height=self.s(14))

                # Centered "Got It" button inside scroll area at the end of the documentation
                with dpg.group(horizontal=True):
                    dpg.add_spacer(width=(guide_w - self.s(160)) // 2 - self.s(18))
                    dpg.add_button(
                        label="Got It",
                        callback=lambda: dpg.hide_item("modal_how_to_use"),
                        tag="btn_how_to_use_ok",
                        width=self.s(160),
                        height=self.s(34)
                    )

                dpg.add_spacer(height=self.s(18))

        dpg.bind_item_theme("modal_how_to_use", self.theme_modal)
        dpg.bind_item_theme("btn_how_to_use_ok", self.theme_voice_btn)

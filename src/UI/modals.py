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
        """Navigates to the Settings view where the How to Use guide is displayed."""
        if hasattr(self, "open_settings"):
            self.open_settings()

    def _build_modals(self):
        """Builds VB-Cable install modal styled for the dark Apple Liquid Glass theme."""
        # --- MODAL: VB-CABLE SETUP ---
        base_vp_w = self.s(524)
        base_vp_h = self.s(602)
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
                color=[220, 224, 232]
            )
            dpg.add_spacer(height=self.s(8))
            dpg.add_loading_indicator(
                tag="install_spinner",
                show=False,
                radius=float(self.s(3)),
                color=[10, 132, 255],
                secondary_color=[64, 68, 79]
            )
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

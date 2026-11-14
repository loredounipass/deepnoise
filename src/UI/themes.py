"""
DeepNoise UI Theme and Font Definitions.
Provides Apple Liquid Glass translucent aesthetic and bundled typography.
"""
import os
import dearpygui.dearpygui as dpg

from .assets import APP_DIR


class ThemesMixin:
    """Mixin for DearPyGui font registration and themes."""

    def _setup_fonts(self):
        """Configures fonts using Bundled Inter with system Segoe UI / Arial fallback."""
        bundled_font_dir = os.path.join(APP_DIR, "assets", "fonts")
        system_font_dir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts")

        inter_reg = os.path.join(bundled_font_dir, "Inter-Regular.ttf")
        inter_semi = os.path.join(bundled_font_dir, "Inter-SemiBold.ttf")
        inter_bold = os.path.join(bundled_font_dir, "Inter-Bold.ttf")

        if os.path.exists(inter_reg):
            path_regular = inter_reg
            path_semibold = inter_semi if os.path.exists(inter_semi) else inter_reg
            path_bold = inter_bold if os.path.exists(inter_bold) else path_semibold
            font_family = "Bundled Inter"
        elif os.path.exists(os.path.join(system_font_dir, "segoeui.ttf")):
            path_regular = os.path.join(system_font_dir, "segoeui.ttf")
            path_semibold = os.path.join(system_font_dir, "seguisb.ttf")
            path_bold = os.path.join(system_font_dir, "segoeuib.ttf")
            font_family = "System Segoe UI"
        else:
            path_regular = os.path.join(system_font_dir, "arial.ttf")
            path_semibold = os.path.join(system_font_dir, "arialbd.ttf")
            path_bold = os.path.join(system_font_dir, "arialbd.ttf")
            font_family = "Universal Arial"

        print(f"[GUI] Active Font Engine: {font_family}")

        with dpg.font_registry():
            if path_regular and os.path.exists(path_regular):
                self.font_body = dpg.add_font(path_regular, self.s(17))
                bold_file = path_semibold if (path_semibold and os.path.exists(path_semibold)) else path_bold
                self.font_header = dpg.add_font(bold_file, self.s(18)) if (bold_file and os.path.exists(bold_file)) else self.font_body
                self.font_btn = dpg.add_font(path_bold if (path_bold and os.path.exists(path_bold)) else bold_file, self.s(20))
                self.font_notice = dpg.add_font(path_regular, self.s(18))
                self.font_small = dpg.add_font(path_regular, self.s(17))
                dpg.bind_font(self.font_body)
            else:
                self.font_body = None
                self.font_header = None
                self.font_btn = None
                self.font_notice = None
                self.font_small = None

    def _setup_themes(self):
        """Creates and configures all DearPyGui themes."""
        # Apple Liquid Glass theme with translucent frosted crystal styling
        with dpg.theme() as self.global_theme:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (250, 252, 255, 238))
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (244, 247, 252, 215))
                dpg.add_theme_color(dpg.mvThemeCol_PopupBg, (255, 255, 255, 248))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (212, 224, 238, 190))
                dpg.add_theme_color(dpg.mvThemeCol_BorderShadow, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (240, 244, 251, 210))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, (230, 238, 248, 235))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgActive, (220, 230, 245, 245))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBg, (246, 248, 252, 220))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgActive, (240, 244, 250, 240))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgCollapsed, (246, 248, 252, 220))
                dpg.add_theme_color(dpg.mvThemeCol_MenuBarBg, (255, 255, 255, 240))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrab, (195, 208, 224, 160))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabHovered, (170, 185, 205, 200))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabActive, (145, 162, 185, 220))
                dpg.add_theme_color(dpg.mvThemeCol_CheckMark, (0, 122, 255))
                dpg.add_theme_color(dpg.mvThemeCol_SliderGrab, (0, 122, 255))
                dpg.add_theme_color(dpg.mvThemeCol_SliderGrabActive, (0, 105, 225))
                dpg.add_theme_color(dpg.mvThemeCol_Button, (242, 246, 252, 210))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (230, 238, 248, 235))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (218, 228, 242, 245))
                dpg.add_theme_color(dpg.mvThemeCol_Header, (232, 242, 255, 190))
                dpg.add_theme_color(dpg.mvThemeCol_HeaderHovered, (218, 232, 252, 220))
                dpg.add_theme_color(dpg.mvThemeCol_HeaderActive, (198, 220, 248, 240))
                dpg.add_theme_color(dpg.mvThemeCol_Separator, (216, 225, 238, 170))
                dpg.add_theme_color(dpg.mvThemeCol_SeparatorHovered, (195, 208, 225, 200))
                dpg.add_theme_color(dpg.mvThemeCol_SeparatorActive, (170, 185, 210, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (15, 23, 42))
                dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (120, 135, 155))
                dpg.add_theme_color(dpg.mvThemeCol_TextSelectedBg, (180, 215, 255, 180))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, self.s(10))
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(9))
                dpg.add_theme_style(dpg.mvStyleVar_GrabRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(10), self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(14), self.s(12))

        # Start button theme (Apple Spring Green with crisp white text)
        with dpg.theme() as self.theme_start_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (48, 185, 92))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (56, 205, 102))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (38, 160, 78))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(8))

        # Stop button theme (Apple Crimson Coral with crisp white text)
        with dpg.theme() as self.theme_stop_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (235, 55, 55))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (250, 70, 70))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (205, 40, 40))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(8))

        # Banner install button theme (Clean Apple Accent with subtle crystal border)
        with dpg.theme() as self.theme_banner_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (235, 243, 255, 230))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (222, 235, 255, 245))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (205, 225, 250, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (155, 195, 248))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (10, 80, 185))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Status card child window theme (Frosted glass plate)
        with dpg.theme() as self.theme_status_card:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (244, 247, 252, 215))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (215, 225, 238, 190))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(14), self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(9))

        # Status text group theme (Zero item spacing so spacer sets exact vertical offset)
        with dpg.theme() as self.theme_status_text_group:
            with dpg.theme_component(dpg.mvGroup):
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)

        # Footer row theme (compact horizontal item spacing for tight social icons)
        with dpg.theme() as self.theme_footer_row:
            with dpg.theme_component(dpg.mvGroup):
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(4), 0)

        # Sponsor link button theme (Blue text, transparent background)
        with dpg.theme() as self.theme_link_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (235, 242, 252, 180))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (220, 232, 248, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (0, 122, 255))

        # Boost active button theme (Apple System Blue with White text)
        with dpg.theme() as self.theme_boost_active:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 122, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (25, 140, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (0, 105, 225))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 122, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Boost inactive button theme (Frosted Glass capsule with subtle crystal outline and dark slate text)
        with dpg.theme() as self.theme_boost_inactive:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (244, 247, 252, 210))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (234, 240, 248, 235))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (222, 230, 240, 245))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (212, 222, 235, 180))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (25, 38, 55))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Voice test button theme (Apple System Electric Blue with White text)
        with dpg.theme() as self.theme_voice_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 122, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (25, 140, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (0, 105, 225))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Icon button theme (completely transparent, zero border, zero frame padding)
        with dpg.theme() as self.theme_icon_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_BorderShadow, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, 0, 0)
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_BorderShadow, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, 0, 0)

        # Voice test button theme (Frosted surface - Unavailable while active)
        with dpg.theme() as self.theme_voice_btn_disabled:
            for state in (True, False):
                with dpg.theme_component(dpg.mvButton, enabled_state=state):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (240, 243, 248, 180))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (240, 243, 248, 180))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (240, 243, 248, 180))
                    dpg.add_theme_color(dpg.mvThemeCol_Border, (222, 228, 236, 160))
                    dpg.add_theme_color(dpg.mvThemeCol_Text, (135, 148, 165))
                    dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (135, 148, 165))
                    dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                    dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Unified Modal theme (Apple frosted glass modal)
        with dpg.theme() as self.theme_modal:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (255, 255, 255, 250))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBg, (246, 248, 252, 240))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgActive, (240, 244, 250, 250))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgCollapsed, (246, 248, 252, 240))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (212, 222, 235, 200))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (15, 23, 42))
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(10), self.s(10))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(18), self.s(16))
                dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, self.s(10))
                dpg.add_theme_color(dpg.mvThemeCol_Button, (235, 55, 55))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (250, 70, 70))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (205, 40, 40))
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (235, 55, 55))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (250, 70, 70))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (205, 40, 40))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Modal secondary/cancel button theme (Frosted glass light surface)
        with dpg.theme() as self.theme_secondary_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (244, 247, 252, 210))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (234, 240, 248, 235))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (222, 230, 240, 245))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (210, 220, 232, 180))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (35, 50, 70))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        dpg.bind_theme(self.global_theme)

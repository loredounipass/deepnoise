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
        # Apple Liquid Glass theme with translucent frosted crystal styling (Smoky Cool-Grey Liquid Glass)
        with dpg.theme() as self.global_theme:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (224, 230, 238, 248))
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (234, 239, 246, 225))
                dpg.add_theme_color(dpg.mvThemeCol_PopupBg, (236, 240, 246, 250))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (182, 196, 214, 220))
                dpg.add_theme_color(dpg.mvThemeCol_BorderShadow, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (232, 238, 245, 225))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, (240, 245, 252, 245))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgActive, (216, 225, 236, 250))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBg, (220, 226, 235, 240))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgActive, (220, 226, 235, 252))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgCollapsed, (220, 226, 235, 240))
                dpg.add_theme_color(dpg.mvThemeCol_MenuBarBg, (226, 232, 240, 245))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrab, (175, 190, 208, 180))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabHovered, (155, 172, 192, 220))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabActive, (135, 152, 175, 240))
                dpg.add_theme_color(dpg.mvThemeCol_CheckMark, (0, 122, 255))
                dpg.add_theme_color(dpg.mvThemeCol_SliderGrab, (0, 122, 255))
                dpg.add_theme_color(dpg.mvThemeCol_SliderGrabActive, (0, 105, 225))
                dpg.add_theme_color(dpg.mvThemeCol_Button, (230, 236, 244, 220))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (238, 244, 252, 240))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (216, 225, 236, 245))
                dpg.add_theme_color(dpg.mvThemeCol_Header, (220, 232, 246, 210))
                dpg.add_theme_color(dpg.mvThemeCol_HeaderHovered, (208, 224, 244, 235))
                dpg.add_theme_color(dpg.mvThemeCol_HeaderActive, (192, 214, 240, 250))
                dpg.add_theme_color(dpg.mvThemeCol_Separator, (190, 204, 222, 190))
                dpg.add_theme_color(dpg.mvThemeCol_SeparatorHovered, (170, 186, 208, 220))
                dpg.add_theme_color(dpg.mvThemeCol_SeparatorActive, (150, 168, 192, 240))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (15, 23, 42))
                dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (110, 125, 145))
                dpg.add_theme_color(dpg.mvThemeCol_TextSelectedBg, (175, 210, 250, 190))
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
                dpg.add_theme_color(dpg.mvThemeCol_Button, (226, 235, 248, 230))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (236, 244, 254, 245))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (212, 225, 244, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (155, 185, 222))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (10, 80, 185))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Status card child window theme (Frosted glass plate)
        with dpg.theme() as self.theme_status_card:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (232, 238, 246, 225))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (182, 196, 216, 220))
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
                dpg.add_theme_color(dpg.mvThemeCol_Button, (230, 236, 244, 220))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (238, 244, 252, 240))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (216, 225, 236, 245))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (182, 196, 216, 210))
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
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (225, 230, 238, 190))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (225, 230, 238, 190))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (225, 230, 238, 190))
                    dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 204, 216, 170))
                    dpg.add_theme_color(dpg.mvThemeCol_Text, (125, 138, 155))
                    dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (125, 138, 155))
                    dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                    dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Unified Modal theme (Apple frosted glass modal)
        with dpg.theme() as self.theme_modal:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (235, 240, 247, 252))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBg, (224, 230, 238, 245))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgActive, (220, 226, 235, 252))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgCollapsed, (224, 230, 238, 245))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (182, 196, 214, 220))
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
                dpg.add_theme_color(dpg.mvThemeCol_Button, (230, 236, 244, 220))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (238, 244, 252, 240))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (216, 225, 236, 245))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (182, 196, 214, 200))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (30, 45, 65))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        dpg.bind_theme(self.global_theme)

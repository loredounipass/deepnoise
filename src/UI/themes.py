"""
DeepNoise UI Theme and Font Definitions.
Provides dark Apple Liquid Glass translucent aesthetic and bundled typography.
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
                self.font_body = dpg.add_font(path_regular, self.s(16))
                bold_file = path_semibold if (path_semibold and os.path.exists(path_semibold)) else path_bold
                self.font_header = dpg.add_font(bold_file, self.s(17)) if (bold_file and os.path.exists(bold_file)) else self.font_body
                self.font_btn = dpg.add_font(path_bold if (path_bold and os.path.exists(path_bold)) else bold_file, self.s(16))
                self.font_notice = dpg.add_font(path_regular, self.s(15))
                self.font_small = dpg.add_font(path_regular, self.s(14))
                self.font_mono = dpg.add_font(bold_file, self.s(15)) if (bold_file and os.path.exists(bold_file)) else self.font_body
                dpg.bind_font(self.font_body)
            else:
                self.font_body = None
                self.font_header = None
                self.font_btn = None
                self.font_notice = None
                self.font_small = None
                self.font_mono = None

    def _setup_themes(self):
        """Creates and configures all DearPyGui dark Liquid Glass themes."""
        # Global dark Apple Liquid Glass base theme
        with dpg.theme() as self.global_theme:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (27, 29, 34, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (35, 38, 45, 255))
                dpg.add_theme_color(dpg.mvThemeCol_PopupBg, (28, 30, 35, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (64, 68, 79, 215))
                dpg.add_theme_color(dpg.mvThemeCol_BorderShadow, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (15, 16, 20, 255))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, (28, 31, 38, 255))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgActive, (36, 40, 48, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBg, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgActive, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgCollapsed, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_MenuBarBg, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarBg, (20, 22, 26, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrab, (68, 73, 86, 180))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabHovered, (90, 96, 112, 220))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabActive, (112, 118, 136, 240))
                dpg.add_theme_color(dpg.mvThemeCol_CheckMark, (0, 112, 224))
                dpg.add_theme_color(dpg.mvThemeCol_SliderGrab, (0, 112, 224))
                dpg.add_theme_color(dpg.mvThemeCol_SliderGrabActive, (10, 132, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Button, (38, 41, 48, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (51, 55, 64, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (44, 47, 55, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Header, (0, 112, 224, 150))
                dpg.add_theme_color(dpg.mvThemeCol_HeaderHovered, (0, 112, 224, 200))
                dpg.add_theme_color(dpg.mvThemeCol_HeaderActive, (10, 132, 255, 230))
                dpg.add_theme_color(dpg.mvThemeCol_Separator, (54, 58, 68, 195))
                dpg.add_theme_color(dpg.mvThemeCol_SeparatorHovered, (68, 73, 86, 220))
                dpg.add_theme_color(dpg.mvThemeCol_SeparatorActive, (85, 90, 105, 240))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (245, 245, 247))
                dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (142, 145, 155))
                dpg.add_theme_color(dpg.mvThemeCol_TextSelectedBg, (0, 112, 224, 130))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, self.s(10))
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_GrabRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ScrollbarSize, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(8), self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(14), self.s(12))

        # Root primary window theme (outer titanium/optical glass bezel)
        with dpg.theme() as self.theme_main_window:
            with dpg.theme_component(dpg.mvWindowAppItem):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (24, 26, 32, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (78, 84, 98, 240))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(4), self.s(4))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_WindowBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, self.s(10))

        # Inner optical glass stage container inside bezel
        with dpg.theme() as self.theme_stage:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (27, 29, 34, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (84, 89, 102, 215))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 1, 1)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(8))

        # Slide panel containers (transparent/dark inner, zero padding)
        with dpg.theme() as self.theme_view_panel:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (27, 29, 34, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)

        # Header bar theme
        with dpg.theme() as self.theme_header_bar:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(16), self.s(10))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(6), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)

        # Footer bar theme
        with dpg.theme() as self.theme_footer_bar:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(18), self.s(10))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(6), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)

        # Scrollable/main body container
        with dpg.theme() as self.theme_body_area:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (27, 29, 34, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(18), self.s(14))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(8), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)

        # Standard dark card container
        with dpg.theme() as self.theme_card:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (35, 38, 45, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (64, 68, 79, 215))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(14), self.s(12))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(8), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        # Split card container (1px padding so inner panels never paint over outer 1px rounded border)
        with dpg.theme() as self.theme_card_split:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (35, 38, 45, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (64, 68, 79, 215))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 1, 1)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        # Darker subheader strip inside split cards
        with dpg.theme() as self.theme_card_subhead:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (28, 30, 36, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(13), self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(8), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)

        # Table theme with zero vertical cell padding (keeps ImGui default 4px horizontal)
        # so fixed-height strips center their icon+text rows instead of pushing them down
        with dpg.theme() as self.theme_table_vflush:
            with dpg.theme_component(dpg.mvTable):
                dpg.add_theme_style(dpg.mvStyleVar_CellPadding, 4, 0)

        # Body area inside split cards (transparent so outer card rounded bg/border remain intact)
        with dpg.theme() as self.theme_card_subbody:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(13), self.s(11))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(8), self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)

        # Toggle row inside card (transparent so outer card rounded bg/border remain intact)
        with dpg.theme() as self.theme_toggle_row:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(13), self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(8), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)

        # Stepper footer strip inside How to Use card (transparent)
        with dpg.theme() as self.theme_step_body:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(13), self.s(9))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(8), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)

        # Dark recessed input combo (extra left padding for blue vertical accent bar)
        with dpg.theme() as self.theme_combo_dark:
            with dpg.theme_component(dpg.mvCombo):
                dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (14, 15, 19, 255))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, (20, 22, 28, 255))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgActive, (26, 29, 36, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Button, (14, 15, 19, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (30, 33, 42, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (38, 42, 52, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (67, 71, 82, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (245, 245, 247))
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(22), self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)

        # Header Settings button
        with dpg.theme() as self.theme_header_settings_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (38, 41, 48, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (51, 55, 64, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (44, 47, 55, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (67, 71, 82, 225))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (245, 245, 247))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(8), self.s(4))
                dpg.add_theme_style(dpg.mvStyleVar_ButtonTextAlign, 0.72, 0.5)

        # Recessed pill container for window controls (-, □, ×)
        with dpg.theme() as self.theme_win_ctrl_pill:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (14, 15, 19, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (64, 68, 79, 215))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(5), self.s(3))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(4), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        # Header window control buttons (-, max)
        with dpg.theme() as self.theme_win_ctrl_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (51, 55, 64, 230))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (61, 65, 76, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(4), self.s(4))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(5))

        with dpg.theme() as self.theme_win_close_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (74, 24, 24, 240))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (105, 32, 32, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(4), self.s(4))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(5))

        # Settings header back arrow square button
        with dpg.theme() as self.theme_back_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (38, 41, 48, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (51, 55, 64, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (44, 47, 55, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (67, 71, 82, 225))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(5), self.s(5))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))

        # Recessed Actions Dock container wrapping CANCEL NOISE + Hear Myself
        with dpg.theme() as self.theme_actions_dock:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (18, 20, 25, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (62, 66, 77, 215))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(10), self.s(10))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(8), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        # Start button theme (Emerald Green #157347 with crisp white text)
        with dpg.theme() as self.theme_start_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (21, 115, 71))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (26, 134, 83))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (17, 94, 58))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (62, 165, 115, 110))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ButtonTextAlign, 0.535, 0.5)

        # Stop button theme (Crimson Coral with crisp white text)
        with dpg.theme() as self.theme_stop_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (217, 54, 54))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (235, 68, 68))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (185, 42, 42))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (255, 115, 115, 110))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ButtonTextAlign, 0.535, 0.5)

        # Banner install button theme
        with dpg.theme() as self.theme_banner_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (44, 47, 55, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (61, 65, 76, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (38, 41, 48, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (145, 95, 35, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 196, 107))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))

        # Status card child window themes (OK green & Warning amber)
        with dpg.theme() as self.theme_status_card_ok:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (19, 46, 32, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (52, 106, 75, 220))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(14), self.s(9))
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        with dpg.theme() as self.theme_status_card_warn:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (52, 35, 16, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (145, 95, 35, 220))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(14), self.s(9))
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        self.theme_status_card = self.theme_status_card_ok

        # Status text group theme (Zero item spacing)
        with dpg.theme() as self.theme_status_text_group:
            with dpg.theme_component(dpg.mvGroup):
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)

        # Bottom status pill box (Main & Settings view)
        with dpg.theme() as self.theme_status_pill:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (14, 15, 19, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (62, 66, 77, 210))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(12), self.s(7))
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        # Footer row theme (compact horizontal spacing)
        with dpg.theme() as self.theme_footer_row:
            with dpg.theme_component(dpg.mvGroup):
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(6), 0)

        # Link button theme
        with dpg.theme() as self.theme_link_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (51, 55, 64, 180))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (61, 65, 76, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (10, 132, 255))

        # Boost segmented tray
        with dpg.theme() as self.theme_boost_tray:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (14, 15, 19, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (58, 62, 72, 210))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(4), self.s(4))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(4), 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        # Boost active button theme (System Blue #0070E0 with White text)
        with dpg.theme() as self.theme_boost_active:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 112, 224))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (10, 132, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (0, 94, 190))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 112, 224, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))

        # Boost inactive button theme (Transparent inside dark tray, subtle hover)
        with dpg.theme() as self.theme_boost_inactive:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (51, 55, 64, 190))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (61, 65, 76, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (184, 186, 194))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))

        # Readout badge pill theme (0 dB / 0.40)
        with dpg.theme() as self.theme_badge_pill:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (58, 62, 73, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (58, 62, 73, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (58, 62, 73, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (78, 83, 96, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (245, 245, 247))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(8), self.s(3))

        # Voice test button theme (Electric Blue #0070E0 with White text)
        with dpg.theme() as self.theme_voice_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 112, 224))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (10, 132, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (0, 94, 190))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (55, 150, 245, 100))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ButtonTextAlign, 0.535, 0.5)

        # Next button theme (How to Use stepper)
        with dpg.theme() as self.theme_next_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 112, 224))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (10, 132, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (0, 94, 190))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (55, 150, 245, 100))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_ButtonTextAlign, 0.34, 0.5)

        # Icon button theme (social links: transparent with subtle hover highlight)
        with dpg.theme() as self.theme_icon_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (51, 55, 64, 210))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (61, 65, 76, 240))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_BorderShadow, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(3), self.s(3))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (51, 55, 64, 210))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (61, 65, 76, 240))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_BorderShadow, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(3), self.s(3))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))

        # Voice test disabled theme
        with dpg.theme() as self.theme_voice_btn_disabled:
            for state in (True, False):
                with dpg.theme_component(dpg.mvButton, enabled_state=state):
                    dpg.add_theme_color(dpg.mvThemeCol_Button, (38, 41, 48, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (38, 41, 48, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (38, 41, 48, 255))
                    dpg.add_theme_color(dpg.mvThemeCol_Border, (64, 68, 79, 180))
                    dpg.add_theme_color(dpg.mvThemeCol_Text, (120, 124, 134))
                    dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, (120, 124, 134))
                    dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                    dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(8))
                    dpg.add_theme_style(dpg.mvStyleVar_ButtonTextAlign, 0.5, 0.5)

        # Unified Modal theme (Dark Apple frosted glass modal)
        with dpg.theme() as self.theme_modal:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (30, 32, 37, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBg, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgActive, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TitleBgCollapsed, (24, 26, 31, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (67, 71, 82, 230))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (245, 245, 247))
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(10), self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(18), self.s(16))
                dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, self.s(10))
                dpg.add_theme_color(dpg.mvThemeCol_Button, (217, 54, 54))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (235, 68, 68))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (185, 42, 42))
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (217, 54, 54))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (235, 68, 68))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (185, 42, 42))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        # Modal secondary/cancel button theme
        with dpg.theme() as self.theme_secondary_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (44, 47, 55, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (58, 62, 73, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (38, 41, 48, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (67, 71, 82, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (235, 237, 242))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(7))

        dpg.bind_theme(self.global_theme)

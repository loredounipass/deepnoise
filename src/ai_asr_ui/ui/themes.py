"""
AI ASR UI Typography and Silver Liquid-Glass Themes.
Configures bundled Inter fonts and light anodized-silver DearPyGui themes.
"""

import os
import dearpygui.dearpygui as dpg

from .assets import APP_DIR


class AIAsrThemesMixin:
    """Mixin for AI ASR fonts and light anodized-silver themes."""

    def _setup_fonts(self):
        """Registers bundled Inter fonts matching the AI ASR typographic scale."""
        bundled_dir = os.path.join(APP_DIR, "assets", "fonts")
        system_dir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts")

        inter_reg = os.path.join(bundled_dir, "Inter-Regular.ttf")
        inter_semi = os.path.join(bundled_dir, "Inter-SemiBold.ttf")
        inter_bold = os.path.join(bundled_dir, "Inter-Bold.ttf")

        if os.path.exists(inter_reg):
            p_reg = inter_reg
            p_semi = inter_semi if os.path.exists(inter_semi) else inter_reg
            p_bold = inter_bold if os.path.exists(inter_bold) else p_semi
        else:
            p_reg = os.path.join(system_dir, "segoeui.ttf")
            p_semi = os.path.join(system_dir, "seguisb.ttf")
            p_bold = os.path.join(system_dir, "segoeuib.ttf")

        with dpg.font_registry():
            if p_reg and os.path.exists(p_reg):
                # Heavier, bolder face for the transcript & translation panes
                # (thicker / bold text). Falls back to the regular face when no
                # bold font file is bundled or installed.
                _bold_src = p_bold if (p_bold and os.path.exists(p_bold)) else p_reg
                self.font_transcript = dpg.add_font(_bold_src, self.s(18))
                self.font_body_lg = dpg.add_font(p_reg, self.s(15))
                self.font_body_md = dpg.add_font(p_reg, self.s(13))
                self.font_label = dpg.add_font(p_reg, self.s(12))
                semi_src = p_semi if os.path.exists(p_semi) else p_bold
                self.font_title = dpg.add_font(semi_src, self.s(14)) if os.path.exists(semi_src) else self.font_body_md
                self.font_semibold_md = dpg.add_font(semi_src, self.s(13)) if os.path.exists(semi_src) else self.font_body_md
                self.font_label_bold = dpg.add_font(semi_src, self.s(12)) if os.path.exists(semi_src) else self.font_label
                dpg.bind_font(self.font_body_md)
            else:
                self.font_transcript = None
                self.font_body_lg = None
                self.font_body_md = None
                self.font_label = None
                self.font_title = None
                self.font_semibold_md = None
                self.font_label_bold = None

    def _setup_themes(self):
        """Creates all light anodized-silver & liquid-glass themes."""
        # Global light silver theme
        with dpg.theme() as self.theme_asr_global:
            with dpg.theme_component(dpg.mvAll):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (238, 241, 245, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (247, 249, 252, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (20, 24, 32, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Separator, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_WindowBorderSize, 0.0)
            with dpg.theme_component(dpg.mvText):
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, 0, 0)

        # Primary root window (outer anodized silver bezel container)
        with dpg.theme() as self.theme_asr_root:
            with dpg.theme_component(dpg.mvWindowAppItem):
                dpg.add_theme_color(dpg.mvThemeCol_WindowBg, (214, 221, 230, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (130, 142, 160, 220))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_WindowBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, self.s(12))

        # Inner chassis shell
        with dpg.theme() as self.theme_asr_shell:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (242, 245, 250, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(10))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        # Anodized chrome top bars (title bar + language bar)
        with dpg.theme() as self.theme_asr_chrome_bar:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (244, 247, 251, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)

        # Footer enterprise bar
        with dpg.theme() as self.theme_asr_footer_bar:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (230, 235, 242, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)

        # Liquid glass pane container
        with dpg.theme() as self.theme_asr_pane:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (242, 246, 251, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)

        # Language selector recessed well button (centered text, crisp 1px border)
        with dpg.theme() as self.theme_asr_lang_btn:
            with dpg.theme_component(dpg.mvButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (248, 250, 253, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 255, 255, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (241, 245, 250, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (20, 24, 32, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(12), self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_ButtonTextAlign, 0.5, 0.5)

        # Silver pill control button (window - □ × and swap button)
        with dpg.theme() as self.theme_asr_pill_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (244, 247, 252, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 255, 255, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (230, 236, 244, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(6), self.s(6))

        with dpg.theme() as self.theme_asr_close_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (244, 247, 252, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (252, 234, 234, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (244, 214, 214, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(6), self.s(6))

        # Circular swap button theme
        with dpg.theme() as self.theme_asr_swap_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (245, 248, 252, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 255, 255, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (230, 236, 244, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(18))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(8), self.s(8))

        # Circular History icon button in title bar
        with dpg.theme() as self.theme_asr_history_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (244, 247, 252, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (255, 255, 255, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (230, 236, 244, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(13))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 1.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(5.5), self.s(5.5))

        # History button dark slate tooltip
        with dpg.theme() as self.theme_asr_tooltip:
            with dpg.theme_component(dpg.mvTooltip):
                dpg.add_theme_color(dpg.mvThemeCol_PopupBg, (30, 36, 48, 245))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (45, 53, 68, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(9), self.s(5))
            with dpg.theme_component(dpg.mvText):
                dpg.add_theme_color(dpg.mvThemeCol_Text, (255, 255, 255, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, 0, 0)

        # History left drawer container
        with dpg.theme() as self.theme_asr_history_drawer:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (238, 243, 250, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (195, 202, 212, 255))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, self.s(10))
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 1.0)

        # Subtle flat close button inside History drawer header
        with dpg.theme() as self.theme_asr_drawer_close_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (222, 229, 240, 220))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (206, 215, 229, 255))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(6))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(5), self.s(5))

        # Flat Clear (×) button at top-right of the left transcript input pane:
        # only the × glyph is visible — no background box, no border.
        with dpg.theme() as self.theme_asr_clear_btn:
            with dpg.theme_component(dpg.mvImageButton):
                dpg.add_theme_color(dpg.mvThemeCol_Button, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (222, 229, 240, 160))
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, (206, 215, 229, 220))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, self.s(4))
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(3), self.s(3))

        # Transparent editable multiline transcript input surface
        with dpg.theme() as self.theme_asr_transcript_input:
            with dpg.theme_component(dpg.mvInputText):
                dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_FrameBgActive, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Text, (20, 24, 32, 255))
                dpg.add_theme_color(dpg.mvThemeCol_TextSelectedBg, (0, 102, 204, 55))
                # Blinking caret must be dark: DPG's default InputText cursor
                # color is white, which would be invisible on this light pane.
                dpg.add_theme_color(dpg.mvThemeCol_InputTextCursor, (20, 24, 32, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrab, (150, 160, 176, 220))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabHovered, (120, 131, 148, 255))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabActive, (100, 111, 128, 255))
                dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, 0)
                dpg.add_theme_style(dpg.mvStyleVar_FrameBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_FramePadding, self.s(2), self.s(2))
                # Visible vertical scrollbar once the transcript overflows the box
                dpg.add_theme_style(dpg.mvStyleVar_ScrollbarSize, self.s(8))
                dpg.add_theme_style(dpg.mvStyleVar_ScrollbarRounding, self.s(4))

        # Scrollable text containers (left transcript editor + right translation output)
        # Keep scrolling active (no_scrollbar=False) while hiding the visual bar.
        with dpg.theme() as self.theme_asr_right_scroll:
            with dpg.theme_component(dpg.mvChildWindow):
                dpg.add_theme_color(dpg.mvThemeCol_ChildBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_Border, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarBg, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrab, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabHovered, (0, 0, 0, 0))
                dpg.add_theme_color(dpg.mvThemeCol_ScrollbarGrabActive, (0, 0, 0, 0))
                dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, self.s(2), self.s(2))
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 0)
                dpg.add_theme_style(dpg.mvStyleVar_ChildBorderSize, 0.0)
                dpg.add_theme_style(dpg.mvStyleVar_ScrollbarSize, 0)

        # Zero-spacing horizontal group theme
        with dpg.theme() as self.theme_asr_row_grp:
            with dpg.theme_component(dpg.mvGroup):
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, self.s(6), 0)

        with dpg.theme() as self.theme_asr_tight_grp:
            with dpg.theme_component(dpg.mvGroup):
                dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 0, 0)

        dpg.bind_theme(self.theme_asr_global)

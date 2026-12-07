"""Multi-theme visual system for MuQ DJ Player:
- 2006 Apple Tuner (default: dark anodized gunmetal + liquid chrome + aqua gel)
- Pure Y2K Liquid Metal (Oakley / Sony MiniDisc sculptural brushed silver + cobalt gel)
- Frutiger Aero (luminous sky-water glass + glossy aqua gel)
- Strawberry Milk (Hello Kitty / Y2K glossy pastel pearl pink + berry gel)
- Clean Minimal Apple (matte obsidian graphite + Apple Blue + hairline precision)
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QProxyStyle
from PySide6.QtSvg import QSvgRenderer

GLOSS = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {a}, stop:0.48 {b}, stop:0.52 {c}, stop:1 {d})"


@dataclass(frozen=True)
class ThemeSpec:
    id: str
    name: str
    short: str
    is_light: bool
    glossy: bool
    titlebar_bgr: int
    bg_top: str
    bg_bottom: str
    panel: str
    edge: str
    edge_light: str
    text: str
    muted: str
    faint: str
    accent: str
    accent_deep: str
    accent_fg: str
    sidebar_grad: str
    sidebar_border: str
    glass_bg: str
    glass_border: str
    glass_top: str
    console_bg: str
    console_border: str
    console_top: str
    minibar_bg: str
    minibar_border: str
    faceplate_bg: str
    faceplate_border: str
    faceplate_top: str
    popover_bg: str
    menu_bg: str
    input_bg: str
    input_border: str
    input_bottom: str
    table_alt: str
    table_sel: str
    list_hover: str
    scroll_handle: str
    tooltip_bg: str
    # Custom-painted BlobButton / SeekBar / Canvas material stops (4-stop vertical gradient)
    btn_rest: tuple[str, str, str, str]
    btn_hover: tuple[str, str, str, str]
    btn_down: tuple[str, str, str, str]
    btn_on: tuple[str, str, str, str]
    btn_disabled: tuple[str, str, str, str]
    btn_border: str
    btn_on_border: str
    btn_fg: str
    btn_on_fg: str
    btn_gloss_alpha: int
    chrome_css: str
    chrome_hover_css: str
    aqua_gloss_css: str
    aqua_hover_css: str
    chip_bg: str
    header_bar_bg: str
    header_bar_hover: str
    map_bg: str
    map_grid: str
    # Structural / feature differences per theme (more than just color!)
    tab_radius: int = 20
    console_radius: int = 32
    chip_radius: int = 13
    show_beat_meter: bool = True
    cover_reflection: float = 0.18
    cover_gloss: bool = True
    sidebar_flat: bool = False


THEMES: dict[str, ThemeSpec] = {
    "tuner": ThemeSpec(
        id="tuner",
        name="2006 Apple Tuner",
        short="Tuner",
        is_light=False,
        glossy=True,
        titlebar_bgr=0x00120E0D,
        bg_top="#161b22",
        bg_bottom="#06080b",
        panel="#12161c",
        edge="#2c3440",
        edge_light="#5d6877",
        text="#e3eaf2",
        muted="#8492a3",
        faint="#5d6a7b",
        accent="#4fd8ff",
        accent_deep="#0a86c0",
        accent_fg="#03202c",
        sidebar_grad="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1f2630, stop:0.88 #12171e, stop:1 #090c10)",
        sidebar_border="rgba(255,255,255,22)",
        glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(36,44,56,208), stop:1 rgba(12,16,22,235))",
        glass_border="rgba(255,255,255,24)",
        glass_top="rgba(255,255,255,60)",
        console_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(72,84,100,132), stop:0.48 rgba(24,30,38,188), stop:1 rgba(11,14,19,228))",
        console_border="rgba(255,255,255,28)",
        console_top="rgba(255,255,255,92)",
        minibar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2c3440, stop:0.06 #1a2028, stop:1 #0c0f14)",
        minibar_border="rgba(255,255,255,40)",
        faceplate_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #556170, stop:0.14 #2c343f, stop:0.5 #1b212a, stop:0.88 #12161d, stop:1 #28303b)",
        faceplate_border="#7d8b9c",
        faceplate_top="#c2d0de",
        popover_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #28313d, stop:1 #12161c)",
        menu_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #262e39, stop:1 #14181f)",
        input_bg="rgba(7, 10, 14, 215)",
        input_border="#303946",
        input_bottom="#465160",
        table_alt="rgba(255,255,255,7)",
        table_sel="rgba(79,216,255,42)",
        list_hover="rgba(255,255,255,14)",
        scroll_handle="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #626f80, stop:0.5 #3f4956, stop:1 #2b333d)",
        tooltip_bg="#192028",
        btn_rest=("#727e8d", "#3b444f", "#232931", "#323a45"),
        btn_hover=("#8b97a6", "#4b5563", "#2b323c", "#3d4652"),
        btn_down=("#2a313b", "#1e242c", "#161b21", "#20262f"),
        btn_on=("#b8f3ff", "#3cc3f2", "#0a7fb8", "#2fb9ee"),
        btn_disabled=("#343c47", "#232830", "#171b21", "#1e232b"),
        btn_border="#9aa6b5",
        btn_on_border="#e8f9ff",
        btn_fg="#e9f2fa",
        btn_on_fg="#03202c",
        btn_gloss_alpha=150,
        chrome_css=GLOSS.format(a="#4a5563", b="#2a313b", c="#1c222a", d="#262d37"),
        chrome_hover_css=GLOSS.format(a="#5a6676", b="#333b47", c="#222932", d="#2e3642"),
        aqua_gloss_css=GLOSS.format(a="#a6f0ff", b="#33bdf0", c="#0a86c0", d="#29b8ee"),
        aqua_hover_css=GLOSS.format(a="#c2f6ff", b="#4fcaf5", c="#1395d0", d="#3cc4f3"),
        chip_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(56,66,80,195), stop:0.5 rgba(30,36,45,205), stop:1 rgba(22,27,34,220))",
        header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,22), stop:1 rgba(255,255,255,6))",
        header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(79,216,255,34), stop:1 rgba(79,216,255,10))",
        map_bg="#090d12",
        map_grid="#18222e",
    ),
    "liquid": ThemeSpec(
        id="liquid",
        name="Y2K Liquid Metal",
        short="Liquid",
        is_light=True,
        glossy=True,
        titlebar_bgr=0x00E4DDD6,
        bg_top="#e7edf4",
        bg_bottom="#9eaac0",
        panel="#cfd7e2",
        edge="#8a96a8",
        edge_light="#ffffff",
        text="#111926",
        muted="#3f4d61",
        faint="#5b697e",
        accent="#1473e6",
        accent_deep="#0047b3",
        accent_fg="#ffffff",
        sidebar_grad="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #eef3f9, stop:0.45 #cfd7e3, stop:0.88 #aeb9c9, stop:1 #7b8798)",
        sidebar_border="rgba(40,54,74,65)",
        glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(248,251,255,215), stop:0.48 rgba(215,224,236,195), stop:0.52 rgba(194,205,220,200), stop:1 rgba(224,232,242,215))",
        glass_border="rgba(70,84,104,95)",
        glass_top="rgba(255,255,255,235)",
        console_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,235), stop:0.45 rgba(208,217,229,225), stop:0.52 rgba(164,176,194,230), stop:1 rgba(212,221,232,235))",
        console_border="rgba(68,82,102,130)",
        console_top="rgba(255,255,255,250)",
        minibar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f5f8fc, stop:0.08 #d4dce7, stop:0.5 #b8c3d2, stop:1 #9aa6b8)",
        minibar_border="rgba(255,255,255,220)",
        faceplate_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.18 #d7e0ea, stop:0.5 #a8b5c6, stop:0.85 #cbd5e2, stop:1 #edf2f8)",
        faceplate_border="#67758a",
        faceplate_top="#ffffff",
        popover_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f0f4f9, stop:0.5 #d2dbe6, stop:1 #bcc7d6)",
        menu_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f4f7fb, stop:1 #d3dce7)",
        input_bg="rgba(255, 255, 255, 205)",
        input_border="#7c899c",
        input_bottom="#ffffff",
        table_alt="rgba(255,255,255,55)",
        table_sel="rgba(20,115,230,45)",
        list_hover="rgba(255,255,255,110)",
        scroll_handle="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #e2e8f0, stop:0.5 #8f9cad, stop:1 #647183)",
        tooltip_bg="#eef3f8",
        btn_rest=("#ffffff", "#cfd8e4", "#8d9bad", "#c4cedb"),
        btn_hover=("#ffffff", "#dfe7f1", "#9eadbf", "#d5dfe9"),
        btn_down=("#98a5b6", "#b6c2d1", "#cfd8e4", "#aebbc9"),
        btn_on=("#9dd2ff", "#2e92ff", "#004fd6", "#298dff"),
        btn_disabled=("#d6dde6", "#b8c2cf", "#9aa5b4", "#aeb8c6"),
        btn_border="#6d7b8e",
        btn_on_border="#d8eeff",
        btn_fg="#121b28",
        btn_on_fg="#ffffff",
        btn_gloss_alpha=200,
        chrome_css=GLOSS.format(a="#f8fbff", b="#ccd6e2", c="#9aa8ba", d="#c7d1de"),
        chrome_hover_css=GLOSS.format(a="#ffffff", b="#dde5ef", c="#aebbc9", d="#d9e2ec"),
        aqua_gloss_css=GLOSS.format(a="#9bd2ff", b="#2a8eff", c="#004fd6", d="#2c92ff"),
        aqua_hover_css=GLOSS.format(a="#b8e0ff", b="#49a0ff", c="#0b5ee5", d="#4ea4ff"),
        chip_bg=GLOSS.format(a="#f6f9fd", b="#cfd8e4", c="#a7b4c4", d="#cfd8e4"),
        header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,210), stop:1 rgba(185,198,214,130))",
        header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(160,210,255,210), stop:1 rgba(90,165,245,120))",
        map_bg="#182230",
        map_grid="#2b3a4f",
        tab_radius=26,
        console_radius=36,
        chip_radius=13,
        show_beat_meter=True,
        cover_reflection=0.20,
        cover_gloss=True,
        sidebar_flat=False,
    ),
    "aero": ThemeSpec(
        id="aero",
        name="Frutiger Aero",
        short="Aero",
        is_light=True,
        glossy=True,
        titlebar_bgr=0x00FCEFD8,
        bg_top="#e6f9ff",
        bg_bottom="#8cd4f5",
        panel="#d7f2ff",
        edge="#6eb6db",
        edge_light="#ffffff",
        text="#082438",
        muted="#245778",
        faint="#3f7394",
        accent="#0095e8",
        accent_deep="#006ab8",
        accent_fg="#ffffff",
        sidebar_grad="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(242,252,255,235), stop:0.85 rgba(186,234,255,215), stop:1 rgba(130,206,242,210))",
        sidebar_border="rgba(255,255,255,190)",
        glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,215), stop:0.48 rgba(226,248,255,185), stop:0.52 rgba(202,238,255,180), stop:1 rgba(235,251,255,205))",
        glass_border="rgba(75,165,215,120)",
        glass_top="rgba(255,255,255,245)",
        console_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,235), stop:0.46 rgba(212,244,255,205), stop:0.52 rgba(168,225,252,205), stop:1 rgba(222,248,255,225))",
        console_border="rgba(48,148,205,130)",
        console_top="rgba(255,255,255,250)",
        minibar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.1 #d4f3ff, stop:0.52 #a6dffb, stop:1 #cef1ff)",
        minibar_border="rgba(255,255,255,230)",
        faceplate_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.18 #d8f4ff, stop:0.5 #a6dffb, stop:0.85 #ccf0ff, stop:1 #eefbff)",
        faceplate_border="#4fa8d8",
        faceplate_top="#ffffff",
        popover_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f2fcff, stop:1 #c6ecff)",
        menu_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f5fdff, stop:1 #cdefff)",
        input_bg="rgba(255, 255, 255, 220)",
        input_border="#67b6df",
        input_bottom="#ffffff",
        table_alt="rgba(255,255,255,75)",
        table_sel="rgba(0,155,235,45)",
        list_hover="rgba(255,255,255,135)",
        scroll_handle="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #b9ecff, stop:0.5 #4bb7ec, stop:1 #2292d4)",
        tooltip_bg="#f2fcff",
        btn_rest=("#ffffff", "#dff6ff", "#a9ddf8", "#d7f4ff"),
        btn_hover=("#ffffff", "#ecfbff", "#bbe8ff", "#e8f9ff"),
        btn_down=("#9ed7f5", "#bae5fb", "#d7f3ff", "#b2e2fa"),
        btn_on=("#c6fbff", "#38ccff", "#0084d6", "#39d9ff"),
        btn_disabled=("#d9f0fa", "#c2e2f2", "#a9d3e8", "#bedfed"),
        btn_border="#59aedb",
        btn_on_border="#e8fcff",
        btn_fg="#082840",
        btn_on_fg="#ffffff",
        btn_gloss_alpha=195,
        chrome_css=GLOSS.format(a="#ffffff", b="#d9f4ff", c="#a8ddf8", d="#d4f3ff"),
        chrome_hover_css=GLOSS.format(a="#ffffff", b="#e8f9ff", c="#bde8ff", d="#e4f8ff"),
        aqua_gloss_css=GLOSS.format(a="#c2fbff", b="#32c9ff", c="#0085d8", d="#38daff"),
        aqua_hover_css=GLOSS.format(a="#d8fdff", b="#55d4ff", c="#0d96e8", d="#5ae2ff"),
        chip_bg=GLOSS.format(a="#ffffff", b="#daf5ff", c="#b4e3fa", d="#dcf6ff"),
        header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,220), stop:1 rgba(180,232,255,140))",
        header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(190,248,255,230), stop:1 rgba(95,205,255,140))",
        map_bg="#0c263b",
        map_grid="#1c496b",
        tab_radius=22,
        console_radius=34,
        chip_radius=13,
        show_beat_meter=True,
        cover_reflection=0.22,
        cover_gloss=True,
        sidebar_flat=False,
    ),
    "kawaii": ThemeSpec(
        id="kawaii",
        name="Strawberry Milk (Y2K Pink)",
        short="Pink",
        is_light=True,
        glossy=True,
        titlebar_bgr=0x00F2E0FF,
        bg_top="#fff7fb",
        bg_bottom="#ffcce2",
        panel="#ffe8f2",
        edge="#e69bbd",
        edge_light="#ffffff",
        text="#3c1327",
        muted="#7d3b5c",
        faint="#9e5c7c",
        accent="#f04393",
        accent_deep="#cc2472",
        accent_fg="#ffffff",
        sidebar_grad="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #fff9fc, stop:0.84 #ffd9ea, stop:1 #f5b4d2)",
        sidebar_border="rgba(255,255,255,200)",
        glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,228), stop:0.48 rgba(255,235,245,205), stop:0.52 rgba(255,221,237,200), stop:1 rgba(255,242,248,220))",
        glass_border="rgba(235,135,180,125)",
        glass_top="rgba(255,255,255,248)",
        console_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,240), stop:0.46 rgba(255,226,240,218), stop:0.52 rgba(252,196,222,218), stop:1 rgba(255,234,244,235))",
        console_border="rgba(232,120,172,135)",
        console_top="rgba(255,255,255,252)",
        minibar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.1 #ffe0ee, stop:0.52 #ffc2de, stop:1 #ffe3f0)",
        minibar_border="rgba(255,255,255,235)",
        faceplate_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.18 #ffe3f0, stop:0.5 #ffc2de, stop:0.85 #ffdfee, stop:1 #fff5fa)",
        faceplate_border="#e38ab4",
        faceplate_top="#ffffff",
        popover_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fff7fb, stop:1 #ffd6e8)",
        menu_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fff9fc, stop:1 #ffdbeb)",
        input_bg="rgba(255, 255, 255, 232)",
        input_border="#e399bc",
        input_bottom="#ffffff",
        table_alt="rgba(255,255,255,88)",
        table_sel="rgba(240,67,147,42)",
        list_hover="rgba(255,255,255,145)",
        scroll_handle="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #ffc8e1, stop:0.5 #f57ab3, stop:1 #dc4c90)",
        tooltip_bg="#fff5fa",
        btn_rest=("#ffffff", "#ffe8f2", "#fbc4dd", "#ffe7f2"),
        btn_hover=("#ffffff", "#fff1f7", "#ffd2e6", "#fff1f8"),
        btn_down=("#f3b0cf", "#fbc8df", "#ffe3f0", "#f8bdd8"),
        btn_on=("#ffd0e6", "#ff6eb0", "#df2f7f", "#ff87be"),
        btn_disabled=("#f7dce8", "#ecc8d8", "#dfb4c8", "#ebd0dc"),
        btn_border="#e08eb5",
        btn_on_border="#ffe8f4",
        btn_fg="#44162c",
        btn_on_fg="#ffffff",
        btn_gloss_alpha=200,
        chrome_css=GLOSS.format(a="#ffffff", b="#ffe6f1", c="#fbc5de", d="#ffe6f1"),
        chrome_hover_css=GLOSS.format(a="#ffffff", b="#fff1f7", c="#ffd3e7", d="#fff0f7"),
        aqua_gloss_css=GLOSS.format(a="#ffcce4", b="#ff68ad", c="#de2d7d", d="#ff84bc"),
        aqua_hover_css=GLOSS.format(a="#ffdeee", b="#ff82bc", c="#eb3f8d", d="#ff9bc9"),
        chip_bg=GLOSS.format(a="#ffffff", b="#ffe8f2", c="#fccce2", d="#ffebf4"),
        header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,230), stop:1 rgba(255,204,228,150))",
        header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,222,238,235), stop:1 rgba(255,152,202,155))",
        map_bg="#24101c",
        map_grid="#452137",
        tab_radius=26,
        console_radius=36,
        chip_radius=13,
        show_beat_meter=True,
        cover_reflection=0.16,
        cover_gloss=True,
        sidebar_flat=False,
    ),
    "minimal": ThemeSpec(
        id="minimal",
        name="Clean Minimal Apple",
        short="Minimal",
        is_light=False,
        glossy=False,
        titlebar_bgr=0x00161514,
        bg_top="#16171a",
        bg_bottom="#0e0f11",
        panel="#18191d",
        edge="#2a2c31",
        edge_light="#3e4148",
        text="#f2f3f5",
        muted="#9a9da5",
        faint="#676b74",
        accent="#0a84ff",
        accent_deep="#0066d6",
        accent_fg="#ffffff",
        sidebar_grad="#121316",
        sidebar_border="rgba(255,255,255,14)",
        glass_bg="rgba(28,30,34,230)",
        glass_border="rgba(255,255,255,18)",
        glass_top="rgba(255,255,255,22)",
        console_bg="rgba(26,28,32,235)",
        console_border="rgba(255,255,255,20)",
        console_top="rgba(255,255,255,28)",
        minibar_bg="#141518",
        minibar_border="rgba(255,255,255,18)",
        faceplate_bg="#1a1c20",
        faceplate_border="#34373e",
        faceplate_top="#454952",
        popover_bg="#1d1f24",
        menu_bg="#1d1f24",
        input_bg="rgba(255,255,255,12)",
        input_border="rgba(255,255,255,20)",
        input_bottom="rgba(255,255,255,20)",
        table_alt="rgba(255,255,255,5)",
        table_sel="rgba(10,132,255,48)",
        list_hover="rgba(255,255,255,12)",
        scroll_handle="#3a3d45",
        tooltip_bg="#222429",
        btn_rest=("#282a30", "#282a30", "#25272d", "#25272d"),
        btn_hover=("#34373f", "#34373f", "#31343c", "#31343c"),
        btn_down=("#1d1f24", "#1d1f24", "#1d1f24", "#1d1f24"),
        btn_on=("#1b8dff", "#0a84ff", "#0a84ff", "#0074eb"),
        btn_disabled=("#1f2126", "#1f2126", "#1f2126", "#1f2126"),
        btn_border="rgba(255,255,255,24)",
        btn_on_border="#4ca4ff",
        btn_fg="#eef0f3",
        btn_on_fg="#ffffff",
        btn_gloss_alpha=0,
        chrome_css="#26282e",
        chrome_hover_css="#32353d",
        aqua_gloss_css="#0a84ff",
        aqua_hover_css="#2492ff",
        chip_bg="rgba(255,255,255,14)",
        header_bar_bg="rgba(255,255,255,8)",
        header_bar_hover="rgba(255,255,255,18)",
        map_bg="#0d0e11",
        map_grid="#1e2026",
        tab_radius=12,
        console_radius=18,
        chip_radius=8,
        show_beat_meter=False,
        cover_reflection=0.0,
        cover_gloss=False,
        sidebar_flat=True,
    ),
}

_ACTIVE_THEME = "tuner"

BG_TOP = THEMES["tuner"].bg_top
BG_BOTTOM = THEMES["tuner"].bg_bottom
PANEL = THEMES["tuner"].panel
EDGE = THEMES["tuner"].edge
EDGE_LIGHT = THEMES["tuner"].edge_light
TEXT = THEMES["tuner"].text
MUTED = THEMES["tuner"].muted
FAINT = THEMES["tuner"].faint
AQUA = THEMES["tuner"].accent
AQUA_DEEP = THEMES["tuner"].accent_deep
IRIS_A = "#8a5cff"
IRIS_B = "#3fe0ff"
LCD_BG = "#04161d"
LCD_ON = "#6ff3ff"
LCD_GHOST = "#0d2e38"

CHROME = THEMES["tuner"].chrome_css
CHROME_HOVER = THEMES["tuner"].chrome_hover_css
AQUA_GLOSS = THEMES["tuner"].aqua_gloss_css


DISPLAY = "Michroma"
BODY = "Segoe UI"
FONT_DIR = Path(__file__).parent / "fonts"
_fonts_loaded = False

FONT_PRESETS: dict[str, tuple[str, str, str]] = {
    "hybrid": ("Crisp Hybrid (Segoe UI + Michroma)", "Segoe UI", "Michroma"),
    "classic": ("Classic Y2K (Exo 2 + Michroma)", "Exo 2", "Michroma"),
    "native": ("Ultra-Crisp Native (Segoe UI)", "Segoe UI", "Segoe UI Semibold"),
    "geometric": ("Geometric (Bahnschrift)", "Bahnschrift", "Bahnschrift"),
    "technical": ("Technical (Cascadia + Michroma)", "Cascadia Code", "Michroma"),
}
_ACTIVE_PRESET = "hybrid"


def active_theme() -> ThemeSpec:
    return THEMES.get(_ACTIVE_THEME, THEMES["tuner"])


def current_theme() -> str:
    return _ACTIVE_THEME


def set_theme(theme_id: str) -> str:
    """Switch active visual theme globally and sync module-level color tokens."""
    global _ACTIVE_THEME, BG_TOP, BG_BOTTOM, PANEL, EDGE, EDGE_LIGHT, TEXT, MUTED, FAINT, AQUA, AQUA_DEEP
    global CHROME, CHROME_HOVER, AQUA_GLOSS, STYLESHEET
    key = theme_id if theme_id in THEMES else "tuner"
    _ACTIVE_THEME = key
    t = THEMES[key]
    BG_TOP = t.bg_top
    BG_BOTTOM = t.bg_bottom
    PANEL = t.panel
    EDGE = t.edge
    EDGE_LIGHT = t.edge_light
    TEXT = t.text
    MUTED = t.muted
    FAINT = t.faint
    AQUA = t.accent
    AQUA_DEEP = t.accent_deep
    CHROME = t.chrome_css
    CHROME_HOVER = t.chrome_hover_css
    AQUA_GLOSS = t.aqua_gloss_css
    STYLESHEET = build_stylesheet()
    return key


def _apply_crisp_aa(f: QFont) -> QFont:
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality)
    f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return f


def current_font_preset() -> str:
    return _ACTIVE_PRESET


def set_font_preset(preset_id: str) -> str:
    """Switch active UI & display fonts globally with crisp anti-aliasing."""
    global DISPLAY, BODY, _ACTIVE_PRESET, STYLESHEET
    key = preset_id if preset_id in FONT_PRESETS else "hybrid"
    _ACTIVE_PRESET = key
    _, body_name, display_name = FONT_PRESETS[key]
    BODY = body_name
    DISPLAY = display_name
    STYLESHEET = build_stylesheet()
    return key


def load_fonts():
    global _fonts_loaded
    if _fonts_loaded:
        return
    _fonts_loaded = True
    for f in FONT_DIR.glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(f))


def display_font(px: int, spacing: float = 1.0) -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies([DISPLAY, "Segoe UI Semibold", "Bahnschrift", "sans-serif"])
    f.setPixelSize(px)
    f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    f.setCapitalization(QFont.AllUppercase)
    return _apply_crisp_aa(f)


def lcd_font(px: int, bold: bool = True) -> QFont:
    return display_font(px)


def body_font(px: int, weight=QFont.Normal) -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies([BODY, "Segoe UI", "Noto Sans", "sans-serif"])
    f.setPixelSize(px)
    f.setWeight(weight)
    return _apply_crisp_aa(f)


def ui_font() -> QFont:
    load_fonts()
    f = QFont()
    f.setFamilies([BODY, "Segoe UI", "Noto Sans", "sans-serif"])
    f.setPointSizeF(10)
    return _apply_crisp_aa(f)


def build_stylesheet() -> str:
    """Generate the full QSS stylesheet for the currently active ThemeSpec and font preset."""
    t = active_theme()
    disp = f'"{DISPLAY}", "Segoe UI Semibold", sans-serif'
    body = f'"{BODY}", "Segoe UI", sans-serif'
    slider_groove_bg = "rgba(0, 0, 0, 42)" if t.is_light else "rgba(4, 7, 11, 200)"
    slider_groove_bd = "rgba(255, 255, 255, 190)" if t.is_light else "rgba(255, 255, 255, 24)"
    tab_bd = t.edge if t.is_light else "#38414e"
    tab_top = "#ffffff" if t.is_light else ("rgba(255,255,255,24)" if not t.glossy else "#7c8898")
    tab_on_bd = t.btn_on_border
    tab_on_top = "#ffffff" if t.glossy else t.btn_on_border
    ghost_hover_bg = "rgba(255,255,255,145)" if t.is_light else "rgba(255,255,255,14)"
    ghost_hover_bd = t.edge if t.is_light else "rgba(255,255,255,26)"
    hdr_sep = "rgba(0,0,0,22)" if t.is_light else "rgba(255,255,255,18)"
    side_tab_rest = (
        f"background: transparent; border: 1px solid transparent; border-radius: {t.tab_radius}px;"
        if t.sidebar_flat
        else f"background: {t.chrome_css}; border: 1px solid {tab_bd}; border-top-color: {tab_top}; border-radius: {t.tab_radius}px;"
    )
    side_tab_hover = (
        f"background: rgba(255,255,255,14); border-color: rgba(255,255,255,16); color: {t.text};"
        if t.sidebar_flat
        else f"background: {t.chrome_hover_css}; color: {t.text}; border-top-color: {tab_on_top};"
    )
    seg_rad = 9 if not t.glossy else 15
    card_rad = 14 if not t.glossy else 20
    return f"""
* {{ outline: none; }}
QWidget {{ color: {t.text}; background: transparent; selection-background-color: {t.accent_deep}; selection-color: white; }}
#Root {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {t.bg_top}, stop:1 {t.bg_bottom}); }}
QToolTip {{ background: {t.tooltip_bg}; color: {t.text}; border: 1px solid {t.edge_light}; padding: 5px 9px; border-radius: 9px; font-size: 11px; }}

#Sidebar {{ background: {t.sidebar_grad}; border-right: 1px solid {t.sidebar_border}; }}
#Brand {{ font-family: {disp}; font-size: 12px; letter-spacing: 2px; color: {t.text}; }}
#BrandSub {{ font-family: {disp}; font-size: 7px; letter-spacing: 1px; color: {t.accent}; }}
QToolButton#SideTab {{ {side_tab_rest}
    color: {t.muted}; font-family: {body}; font-size: 9px; font-weight: 700; letter-spacing: 1px; padding: 8px 2px 6px 2px; }}
QToolButton#SideTab:hover {{ {side_tab_hover} }}
QToolButton#SideTab:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; }}

QPushButton#Seg {{ background: {t.chrome_css}; border: 1px solid {tab_bd}; border-top-color: {tab_top}; border-radius: 0px;
    color: {t.muted}; font-family: {body}; font-size: 11px; font-weight: 600; min-height: 30px; max-height: 30px; padding: 0 15px; }}
QPushButton#Seg[segPos="first"] {{ border-top-left-radius: {seg_rad}px; border-bottom-left-radius: {seg_rad}px; }}
QPushButton#Seg[segPos="mid"] {{ border-left: none; }}
QPushButton#Seg[segPos="last"] {{ border-top-right-radius: {seg_rad}px; border-bottom-right-radius: {seg_rad}px; border-left: none; }}
QPushButton#Seg:hover {{ background: {t.chrome_hover_css}; color: {t.text}; }}
QPushButton#Seg:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; font-weight: 700; }}

QPushButton#Pill {{ background: {t.chrome_css}; border: 1px solid {tab_bd}; border-top-color: {tab_top}; border-radius: {seg_rad}px;
    padding: 0 16px; min-height: 30px; max-height: 30px; font-family: {body}; font-size: 11px; font-weight: 600; color: {t.text}; }}
QPushButton#Pill:hover {{ background: {t.chrome_hover_css}; }}
QPushButton#Pill:pressed {{ background: {t.panel}; }}
QPushButton#Pill:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; font-weight: 700; }}
QPushButton#PillAqua {{ background: {t.aqua_gloss_css}; border: 1px solid {tab_on_bd}; border-top-color: {tab_on_top}; border-radius: {seg_rad}px;
    padding: 0 18px; min-height: 30px; max-height: 30px; font-family: {body}; font-size: 11px; font-weight: 700; color: {t.accent_fg}; }}
QPushButton#PillAqua:hover {{ background: {t.aqua_hover_css}; }}

QLineEdit {{ background: {t.input_bg}; border: 1px solid {t.input_border}; border-bottom-color: {t.input_bottom};
    border-radius: {seg_rad}px; min-height: 30px; max-height: 30px; padding: 0 14px; font-family: {body}; font-size: 12px;
    color: {t.text}; selection-background-color: {t.accent_deep}; }}
QLineEdit:focus {{ border-color: {t.accent}; }}

#Title {{ font-family: {body}; font-size: 24px; font-weight: 600; color: {t.text}; }}
#Sub {{ color: {t.muted}; font-size: 13px; }}
#Faint {{ color: {t.faint}; font-size: 11px; }}
#Section {{ color: {t.accent}; font-family: {disp}; font-size: 8px; letter-spacing: 2px; }}
#Crumb {{ color: {t.muted}; font-family: {body}; font-size: 13px; font-weight: 600; }}

#Glass {{ background: {t.glass_bg}; border: 1px solid {t.glass_border}; border-top-color: {t.glass_top}; border-radius: {card_rad}px; }}
#Console {{ background: {t.console_bg}; border: 1px solid {t.console_border}; border-top-color: {t.console_top}; border-radius: {t.console_radius}px; }}
#Popover {{ background: {t.popover_bg}; border: 1px solid {t.edge_light}; border-top-color: {tab_on_top}; border-radius: {card_rad}px; }}
#MiniBar {{ background: {t.minibar_bg}; border-top: 1px solid {t.minibar_border}; }}

QTableView, QListView, QTreeView {{ background: transparent; border: none; gridline-color: transparent; }}
QTableView::item, QTreeView::item {{ padding: 0 10px; border: none; }}
QTableView::item:selected, QTreeView::item:selected, QListView::item:selected {{ background: {t.table_sel}; color: {t.text}; }}
QTableView {{ alternate-background-color: {t.table_alt}; }}
QHeaderView::section {{ background: transparent; color: {t.faint}; border: none; border-bottom: 1px solid {hdr_sep};
    padding: 7px 10px; font-family: {body}; font-size: 11px; font-weight: 600; }}
QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ padding: 8px 12px; border-radius: {t.chip_radius}px; margin: 1px 0; color: {t.muted}; }}
QListWidget::item:hover {{ background: {t.list_hover}; color: {t.text}; }}
#Legend::item {{ padding: 6px 10px; font-weight: 600; }}
QListWidget::item:selected {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; font-weight: 700; }}

QMenu {{ background: {t.menu_bg}; border: 1px solid {t.edge}; border-top-color: {tab_on_top}; border-radius: {card_rad - 4}px; padding: 6px; }}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: {max(6, t.chip_radius - 4)}px; background: transparent; font-size: 12px; color: {t.text}; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::item:selected {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; }}
QMenu::separator {{ height: 1px; background: {hdr_sep}; margin: 5px 8px; }}

QSlider::groove:horizontal {{ height: 5px; border-radius: 2px; background: {slider_groove_bg}; border: 1px solid {slider_groove_bd}; }}
QSlider::sub-page:horizontal {{ border-radius: 2px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_deep}, stop:1 {t.accent}); }}
QSlider::handle:horizontal {{ width: 13px; height: 13px; margin: -5px 0; border-radius: 6px;
    background: qradialgradient(cx:0.35, cy:0.3, radius:0.9, fx:0.35, fy:0.3, stop:0 #ffffff, stop:0.45 #c6d0dc, stop:1 #586473);
    border: 1px solid {t.edge}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 3px; }}
QScrollBar::handle:vertical {{ background: {t.scroll_handle}; border-radius: 4px; min-height: 40px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 3px; }}
QScrollBar::handle:horizontal {{ background: {t.scroll_handle}; border-radius: 4px; min-width: 40px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}
QSplitter::handle {{ background: transparent; }}
QInputDialog, QMessageBox {{ background: {t.panel}; color: {t.text}; }}

QPushButton#DbBadge {{ background: {t.chrome_css}; border: 1px solid {tab_bd}; border-top-color: {tab_top};
    border-radius: {min(16, t.tab_radius)}px; color: {t.muted}; font-family: {body}; font-size: 10px; font-weight: 600; padding: 6px 6px; text-align: center; }}
QPushButton#DbBadge:hover {{ background: {t.chrome_hover_css}; border-color: {t.accent}; color: {t.text}; }}

QPushButton#SubTab {{ background: {t.chrome_css}; border: 1px solid {tab_bd}; border-top-color: {tab_top}; border-radius: {t.chip_radius}px;
    color: {t.muted}; font-family: {body}; font-size: 11px; font-weight: 600; min-height: 26px; max-height: 26px; padding: 0 14px; }}
QPushButton#SubTab:hover {{ color: {t.text}; background: {t.chrome_hover_css}; }}
QPushButton#SubTab:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; font-weight: 700; }}

QPushButton#MiniChip {{ background: {t.chip_bg}; border: 1px solid {tab_bd}; border-top-color: {tab_top}; border-radius: {t.chip_radius}px;
    color: {t.text}; font-family: {body}; font-size: 11px; font-weight: 600; min-height: 26px; max-height: 26px; padding: 0 13px; }}
QPushButton#MiniChip:hover {{ background: {t.chrome_hover_css}; border-color: {t.accent}; color: {t.text}; }}
QPushButton#MiniChip:pressed {{ background: {t.panel}; }}
QPushButton#MiniChip:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; font-weight: 700; }}

QPushButton#GhostPill {{ background: transparent; border: 1px solid transparent; border-radius: {t.chip_radius}px;
    color: {t.muted}; font-family: {body}; font-size: 11px; font-weight: 600; min-height: 26px; max-height: 26px; padding: 0 12px; }}
QPushButton#GhostPill:hover {{ background: {ghost_hover_bg}; border-color: {ghost_hover_bd}; color: {t.text}; }}
QPushButton#GhostPill:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; font-weight: 700; }}

QPushButton#LinkBtn {{ background: transparent; border: none; padding: 0; text-align: left; }}
QPushButton#LinkBtn:hover {{ text-decoration: underline; }}

#InspectorCard {{ background: {t.popover_bg}; border: 1px solid {t.edge_light}; border-top-color: {t.accent}; border-radius: {card_rad}px; }}
#WelcomeCard {{ background: {t.glass_bg}; border: 1px solid {t.edge_light}; border-top-color: {t.accent}; border-radius: {card_rad + 4}px; }}
#MiniFaceplate {{ background: {t.faceplate_bg}; border: 1px solid {t.faceplate_border}; border-top-color: {t.faceplate_top}; border-radius: {card_rad}px; }}

QProgressBar#AquaBar {{ background: {slider_groove_bg}; border: 1px solid {t.edge}; border-radius: 5px; height: 10px; color: transparent; }}
QProgressBar#AquaBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_deep}, stop:1 {t.accent}); }}
"""


STYLESHEET = build_stylesheet()


class Y2KStyle(QProxyStyle):
    """Fusion, plus frameless translucent popups so menus can have real rounded corners."""

    def __init__(self):
        super().__init__("Fusion")

    def polish(self, target):
        if isinstance(target, QMenu) and not target.testAttribute(Qt.WA_TranslucentBackground):
            target.setWindowFlags(target.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
            target.setAttribute(Qt.WA_TranslucentBackground)
        return super().polish(target)

_SOLID = 'fill="currentColor" stroke="currentColor" stroke-width="2.2"'

_ICONS = {
    "albums": '<rect x="3.5" y="3.5" width="7.5" height="7.5" rx="2.4"/><rect x="13" y="3.5" width="7.5" height="7.5" rx="2.4"/><rect x="3.5" y="13" width="7.5" height="7.5" rx="2.4"/><rect x="13" y="13" width="7.5" height="7.5" rx="2.4"/>',
    "player": '<circle cx="12" cy="12" r="8.8"/><circle cx="12" cy="12" r="2.8"/><path d="M12 3.2a8.8 8.8 0 0 1 8.8 8.8"/>',
    "playlists": '<path d="M4.5 6.5h10M4.5 11.5h10M4.5 16.5h6.5"/><circle cx="17.4" cy="17.4" r="2.4"/><path d="M19.8 17.4V8.2l-2.6.9"/>',
    "play": f'<path d="M8.2 5.6v12.8c0 .9 1 1.4 1.7.9l9.4-6.4c.6-.4.6-1.4 0-1.8L9.9 4.7c-.7-.5-1.7 0-1.7.9z" {_SOLID}/>',
    "pause": f'<rect x="6.6" y="5.2" width="3.4" height="13.6" rx="1.7" {_SOLID}/><rect x="14" y="5.2" width="3.4" height="13.6" rx="1.7" {_SOLID}/>',
    "prev": f'<path d="M17.6 6.6v10.8c0 .8-.9 1.3-1.6.8l-7.4-5.4c-.6-.4-.6-1.2 0-1.6L16 5.8c.7-.5 1.6 0 1.6.8z" {_SOLID}/><rect x="6" y="6" width="1.8" height="12" rx=".9" {_SOLID}/>',
    "next": f'<path d="M6.4 6.6v10.8c0 .8.9 1.3 1.6.8l7.4-5.4c.6-.4.6-1.2 0-1.6L8 5.8c-.7-.5-1.6 0-1.6.8z" {_SOLID}/><rect x="16.2" y="6" width="1.8" height="12" rx=".9" {_SOLID}/>',
    "shuffle": '<path d="M3.5 7.5h3c4 0 6 9 10 9h3.5M3.5 16.5h3c1.5 0 2.6-1.3 3.5-3M13.9 10c1-1.4 2-2.5 3.3-2.5h3.3"/><path d="m17.8 5 2.7 2.5-2.7 2.5M17.8 14l2.7 2.5-2.7 2.5"/>',
    "dj": '<circle cx="12" cy="12" r="8.8"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><path d="M12 6.8a5.2 5.2 0 0 1 5.2 5.2"/><path d="M6.8 12a5.2 5.2 0 0 0 5.2 5.2"/>',
    "djskip": f'<path d="M5 7v10c0 .8.9 1.3 1.6.8l6.6-5c.6-.4.6-1.2 0-1.6L6.6 6.2C5.9 5.7 5 6.2 5 7z" {_SOLID}/><path d="M17.5 4.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8zM18.8 14.2l.5 1.4 1.4.5-1.4.5-.5 1.4-.5-1.4-1.4-.5 1.4-.5z" fill="currentColor" stroke="currentColor" stroke-width="1.1"/>',
    "volume": f'<path d="M10.5 6.2 6.8 9.2H4.5v5.6h2.3l3.7 3z" {_SOLID}/><path d="M15 9a4.2 4.2 0 0 1 0 6M17.8 6.2a8.2 8.2 0 0 1 0 11.6"/>',
    "mute": f'<path d="M10.5 6.2 6.8 9.2H4.5v5.6h2.3l3.7 3z" {_SOLID}/><path d="m15 9.5 5 5M20 9.5l-5 5"/>',
    "back": '<path d="m14.5 5.5-6.5 6.5 6.5 6.5"/>',
    "plus": '<path d="M12 5.5v13M5.5 12h13"/>',
    "minus": '<path d="M5.5 12h13"/>',
    "reseed": '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.2" fill="currentColor"/><path d="M12 2.5v3.2M12 18.3v3.2M2.5 12h3.2M18.3 12h3.2"/>',
    "tune": '<path d="M4.5 7.5h8.3M17.2 7.5h2.3M4.5 16.5h2.3M11.2 16.5h8.3"/><circle cx="15" cy="7.5" r="2.2"/><circle cx="9" cy="16.5" r="2.2"/>',
    "map": '<circle cx="6.5" cy="7" r="1.9"/><circle cx="17" cy="5.5" r="1.5"/><circle cx="11.5" cy="12.8" r="2.3"/><circle cx="18" cy="16" r="1.9"/><circle cx="6.5" cy="18.5" r="1.5"/>',
    "sparkle": f'<path d="M12 4l1.6 4.6L18.2 10l-4.6 1.6L12 16.2l-1.6-4.6L5.8 10l4.6-1.4z" {_SOLID}/>',
    "note": '<path d="M9 17.5V5.6l10.5-2v12"/><circle cx="6.6" cy="17.5" r="2.4"/><circle cx="17.1" cy="15.6" r="2.4"/>',
    "encode": '<path d="M3 12h1.5M7 8.5v7M11 5v14M15 7.5v9M19 10v4"/>',
    "tag": '<path d="M3.8 12.6V5.2c0-.8.6-1.4 1.4-1.4h7.4c.4 0 .7.1 1 .4l6.6 6.6c.5.5.5 1.4 0 2l-7.4 7.4c-.5.5-1.4.5-2 0l-6.6-6.6c-.3-.3-.4-.6-.4-1z"/><circle cx="8.4" cy="8.4" r="1.7"/>',
    "folder": '<path d="M3.5 7A1.5 1.5 0 0 1 5 5.5h4l2 2h8A1.5 1.5 0 0 1 20.5 9v8.5A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z"/>',
    "heart": '<path d="M12 19.4s-6.8-4.4-8.4-8.2C2.3 8.1 4.4 5 7.5 5c1.9 0 3.4 1 4.5 2.4C13.1 6 14.6 5 16.5 5c3.1 0 5.2 3.1 3.9 6.2-1.6 3.8-8.4 8.2-8.4 8.2z"/>',
    "heart_filled": f'<path d="M12 19.4s-6.8-4.4-8.4-8.2C2.3 8.1 4.4 5 7.5 5c1.9 0 3.4 1 4.5 2.4C13.1 6 14.6 5 16.5 5c3.1 0 5.2 3.1 3.9 6.2-1.6 3.8-8.4 8.2-8.4 8.2z" {_SOLID}/>',
    "repeat": '<path d="M17 4.5 20 7.5 17 10.5"/><path d="M4 11.5V9.5a2 2 0 0 1 2-2h14"/><path d="M7 19.5 4 16.5 7 13.5"/><path d="M20 12.5v2a2 2 0 0 1-2 2H4"/>',
    "repeat_one": '<path d="M17 4.5 20 7.5 17 10.5"/><path d="M4 11.5V9.5a2 2 0 0 1 2-2h14"/><path d="M7 19.5 4 16.5 7 13.5"/><path d="M20 12.5v2a2 2 0 0 1-2 2H4"/><path d="M11.4 10.5h1.2v4.2"/>',
    "reset": '<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3L4.5 9"/><path d="M4.5 4.5V9H9"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.3-5.6L20 8.5"/><path d="M20 4.5v4h-4"/>',
    "mini": '<rect x="3.5" y="5.5" width="17" height="13" rx="2.5"/><rect x="11.5" y="11" width="6.5" height="5" rx="1.2" fill="currentColor" stroke="none"/>',
    "expand": '<path d="M9 4.5H4.5V9M15 4.5h4.5V9M9 19.5H4.5V15M15 19.5h4.5V15"/>',
    "queue": '<path d="M4.5 6.5h15M4.5 11.5h11M4.5 16.5h8"/><path d="m16.5 13.5 4 2.5-4 2.5z" fill="currentColor"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6"/><path d="m15.2 15.2 4.3 4.3"/>',
    "save": '<path d="M5.5 4.5h10.5l2.5 2.5v12.5a1 1 0 0 1-1 1h-12a1 1 0 0 1-1-1v-14a1 1 0 0 1 1-1z"/><path d="M8.5 4.5v5h6v-5M8 19.5v-5.5h8v5.5"/>',
    "duplicate": '<rect x="8.5" y="8.5" width="10.5" height="10.5" rx="2"/><path d="M15.5 8.5V6.5a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h2"/>',
    "edit": '<path d="m15.8 5.2 3 3L9 18H6v-3z"/>',
    "trash": '<path d="M5 7h14M9.5 7V5h5v2M7 7l.8 12c0 .8.7 1.5 1.5 1.5h5.4c.8 0 1.5-.7 1.5-1.5L17 7"/>',
    "export": '<path d="M12 15V4.5M8 8.5l4-4 4 4"/><path d="M4.5 14.5v4a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-4"/>',
    "import_m3u": '<path d="M12 4.5V15M8 11l4 4 4-4"/><path d="M4.5 14.5v4a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-4"/>',
    "locate": '<circle cx="12" cy="12" r="4"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/>',
    "close": '<path d="m7 7 10 10M17 7 7 17"/>',
    "check": '<path d="m5.5 12.5 4.2 4.2 8.8-9.2"/>',
    "more": '<circle cx="6" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="18" cy="12" r="1.6" fill="currentColor"/>',
}


def _screen_ratio() -> float:
    app = QGuiApplication.instance()
    screen = app.primaryScreen() if app else None
    return max(1.0, screen.devicePixelRatio()) if screen else 2.0


@lru_cache(maxsize=512)
def _render_icon(name: str, colour: str, size: int, ratio: float) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colour}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_ICONS[name]}</svg>').replace("currentColor", colour)
    px = QPixmap(round(size * ratio), round(size * ratio))
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    px.setDevicePixelRatio(ratio)
    return px


def icon_pixmap(name: str, colour: str = TEXT, size: int = 18, ratio: float | None = None) -> QPixmap:
    return _render_icon(name, colour, size, round(ratio or _screen_ratio(), 2))


def icon(name: str, colour: str = TEXT, checked: str | None = None, size: int = 18) -> QIcon:
    ic = QIcon()
    ic.addPixmap(icon_pixmap(name, colour, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(icon_pixmap(name, checked or colour, size), QIcon.Normal, QIcon.On)
    return ic


def colour(hex_: str, alpha: int = 255) -> QColor:
    c = QColor(hex_)
    c.setAlpha(alpha)
    return c

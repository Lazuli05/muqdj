"""7-Theme architectural visual system for MuQ / MuQ DJ Player.

Each theme controls layout mode, curated typography, icon style, physical materials,
album card framing, and backdrop art:
- standard_dark  : Kubuntu / KDE Breeze dark — modern, flat, clean, nothing fancy
- standard_light : Kubuntu / KDE Breeze light — clean modern light counterpart
- liquid_metal   : 3D rounded brushed silver metal around everything (light/dark studio backdrop)
- apple          : 2000s-2010s iMac OS X — floating art, colored Aqua icons, top text menu bar (light/dark)
- tuner          : Business-casual dark Y2K car stereo — sleek smoked titanium, no fake LCDs
- pink           : Kawaii girls' notebook — lined paper, SVG strawberry & heart icons, Polaroid album frame
- aero           : Frutiger Aero — luminous sky-water aurora, 3D specular bubbles, heavy Aero glass transparency
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QProxyStyle
from PySide6.QtSvg import QSvgRenderer

GLOSS = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {a}, stop:0.48 {b}, stop:0.52 {c}, stop:1 {d})"

# Classic 2006-2010 Mac OS X colored icon palette (for the Apple theme)
APPLE_ICON_COLORS: dict[str, str] = {
    "player": "#1c8aff",
    "albums": "#8b5cf6",
    "playlists": "#ff4d7e",
    "map": "#1bbf72",
    "tag": "#f59e0b",
    "encode": "#06b6d4",
    "settings": "#64748b",
    "dj": "#1c8aff",
    "heart": "#ff4d7e",
    "heart_filled": "#ff2d68",
}


@dataclass(frozen=True)
class ThemeSpec:
    id: str
    name: str
    short: str
    tagline: str
    is_light: bool
    glossy: bool
    supports_mode_toggle: bool  # True for liquid_metal (backdrop only) and apple (full light/dark)
    mode: str                   # "dark" | "light"
    titlebar_bgr: int
    body_family: str
    display_family: str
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
    tab_radius: int = 18
    console_radius: int = 30
    chip_radius: int = 12
    show_beat_meter: bool = False
    cover_reflection: float = 0.0
    cover_gloss: bool = False
    sidebar_flat: bool = False
    nav_mode: str = "left_list"  # "left_tiles" | "top_bar" | "top_text_bar" | "left_list"
    icon_stroke: float = 1.7
    icon_variant: str = "standard"
    swatch: tuple[str, str, str] = ("#1b1e20", "#232629", "#3daee9")
    title_family: str = ""
    title_weight: int = 600


_APPLE_LIGHT = ThemeSpec(
    id="apple",
    name="Apple (OS X)",
    short="Apple",
    tagline="2015 OS X El Capitan · traffic lights, thin icons, vibrancy and blurred album light",
    is_light=True,
    glossy=True,
    supports_mode_toggle=True,
    mode="light",
    titlebar_bgr=0x00ECE8E4,
    body_family="Segoe UI Variable Text, Segoe UI",
    display_family="Segoe UI Variable Text, Segoe UI",
    title_family="Segoe UI Variable Display, Segoe UI",
    title_weight=600,
    bg_top="#f7f8fa",
    bg_bottom="#e7eaef",
    panel="#f0f2f5",
    edge="#c4cad3",
    edge_light="#ffffff",
    text="#1d1f23",
    muted="#5d6470",
    faint="#818996",
    accent="#fa2d48",
    accent_deep="#d91a36",
    accent_fg="#ffffff",
    sidebar_grad="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f5f6f8, stop:1 #dcdfe5)",
    sidebar_border="#c2c7d0",
    glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,235), stop:1 rgba(240,243,248,225))",
    glass_border="rgba(165,174,188,135)",
    glass_top="rgba(255,255,255,250)",
    console_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,240), stop:0.5 rgba(235,239,245,232), stop:1 rgba(218,224,233,235))",
    console_border="rgba(155,165,180,150)",
    console_top="rgba(255,255,255,255)",
    minibar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f5f6f8, stop:0.5 #e3e6eb, stop:1 #d2d6de)",
    minibar_border="#b9bfc9",
    faceplate_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fbfcfd, stop:0.5 #e8ecf2, stop:1 #d7dce5)",
    faceplate_border="#b2bac6",
    faceplate_top="#ffffff",
    popover_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:1 #edf0f5)",
    menu_bg="rgba(252,253,255,248)",
    input_bg="#ffffff",
    input_border="#bcc3ce",
    input_bottom="#d3d8e0",
    table_alt="rgba(0,0,0,6)",
    table_sel="rgba(250,45,72,40)",
    list_hover="rgba(0,0,0,10)",
    scroll_handle="#b5bdc9",
    tooltip_bg="#f8f9fb",
    btn_rest=("#ffffff", "#eef1f6", "#dfe4ec", "#eceff5"),
    btn_hover=("#ffffff", "#f6f8fb", "#e8ecf3", "#f4f6fa"),
    btn_down=("#d3d9e3", "#dfe4ec", "#e8ecf2", "#d8dee8"),
    btn_on=("#ff8a9b", "#fa3a55", "#e11d3c", "#ff5a72"),
    btn_disabled=("#ebedf0", "#e3e6ea", "#dce0e5", "#e5e8ec"),
    btn_border="#aeb6c4",
    btn_on_border="#e11d3c",
    btn_fg="#23272e",
    btn_on_fg="#ffffff",
    btn_gloss_alpha=135,
    chrome_css=GLOSS.format(a="#ffffff", b="#edf0f5", c="#dde2ea", d="#eceff4"),
    chrome_hover_css=GLOSS.format(a="#ffffff", b="#f6f8fb", c="#e7ebf2", d="#f4f6fa"),
    aqua_gloss_css=GLOSS.format(a="#ff8a9b", b="#fa3a55", c="#e11d3c", d="#ff5a72"),
    aqua_hover_css=GLOSS.format(a="#ff9fae", b="#ff5069", c="#ec2a49", d="#ff6c82"),
    chip_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:1 #e4e8ef)",
    header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,230), stop:1 rgba(232,237,244,210))",
    header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(250,45,72,36), stop:1 rgba(250,45,72,12))",
    map_bg="#eef0f3",
    map_grid="#d6dae0",
    tab_radius=12,
    console_radius=28,
    chip_radius=12,
    show_beat_meter=False,
    cover_reflection=0.14,
    cover_gloss=False,
    sidebar_flat=True,
    nav_mode="top_text_bar",
    icon_stroke=1.2,
    icon_variant="apple",
    swatch=("#f6f6f6", "#e0e0e0", "#fa2d48"),
)

_APPLE_DARK = replace(
    _APPLE_LIGHT,
    is_light=False,
    mode="dark",
    titlebar_bgr=0x001E1C1B,
    bg_top="#1e2024",
    bg_bottom="#121316",
    panel="#1a1c20",
    edge="#333740",
    edge_light="#545a67",
    text="#f0f2f5",
    muted="#98a0ad",
    faint="#6a717d",
    accent="#ff375f",
    accent_deep="#e0234a",
    accent_fg="#ffffff",
    sidebar_grad="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2b2e35, stop:1 #1b1d22)",
    sidebar_border="rgba(255,255,255,22)",
    glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(46,50,58,220), stop:1 rgba(26,28,33,235))",
    glass_border="rgba(255,255,255,26)",
    glass_top="rgba(255,255,255,58)",
    console_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(62,67,78,200), stop:0.5 rgba(30,33,39,225), stop:1 rgba(18,20,24,240))",
    console_border="rgba(255,255,255,28)",
    console_top="rgba(255,255,255,75)",
    minibar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2e323a, stop:0.5 #202329, stop:1 #16181c)",
    minibar_border="rgba(255,255,255,24)",
    faceplate_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #353942, stop:0.5 #21242b, stop:1 #17191e)",
    faceplate_border="#4b515e",
    faceplate_top="#767f91",
    popover_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2c3038, stop:1 #1a1c21)",
    menu_bg="rgba(36,39,46,246)",
    input_bg="rgba(12,14,17,210)",
    input_border="#3a3f4a",
    input_bottom="#4c5260",
    table_alt="rgba(255,255,255,6)",
    table_sel="rgba(250,45,72,40)",
    list_hover="rgba(255,255,255,14)",
    scroll_handle="#4c5260",
    tooltip_bg="#24272e",
    btn_rest=("#4e5461", "#333842", "#24272f", "#2f333d"),
    btn_hover=("#5d6473", "#3e4450", "#2d313b", "#393f4b"),
    btn_down=("#24272e", "#1d2026", "#181a1f", "#20232a"),
    btn_on=("#ff8a9b", "#fa3a55", "#e11d3c", "#ff5a72"),
    btn_disabled=("#2d3139", "#24272e", "#1d2025", "#22252b"),
    btn_border="#676f80",
    btn_on_border="#e11d3c",
    btn_fg="#eef1f6",
    btn_on_fg="#ffffff",
    btn_gloss_alpha=115,
    chrome_css=GLOSS.format(a="#464c58", b="#2d313a", c="#21242b", d="#2a2e37"),
    chrome_hover_css=GLOSS.format(a="#555c6a", b="#383d48", c="#2a2e37", d="#343944"),
    chip_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3a3f4a, stop:1 #252830)",
    header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,18), stop:1 rgba(255,255,255,6))",
    header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(250,45,72,36), stop:1 rgba(250,45,72,12))",
    map_bg="#101216",
    map_grid="#232730",
    swatch=("#1e1e1e", "#3a3a3a", "#ff375f"),
)

THEMES: dict[str, ThemeSpec] = {
    "standard_dark": ThemeSpec(
        id="standard_dark",
        name="Standard Dark",
        short="Dark",
        tagline="Clean Kubuntu / KDE Breeze dark desktop — modern, crisp, zero clutter",
        is_light=False,
        glossy=False,
        supports_mode_toggle=False,
        mode="dark",
        titlebar_bgr=0x00201E1B,
        body_family="Segoe UI Variable, Segoe UI",
        display_family="Segoe UI Variable, Segoe UI",
    title_family="Segoe UI Variable, Segoe UI",
    title_weight=600,
        bg_top='#202326',
        bg_bottom='#202326',
        panel='#18191c',
        edge='#34383d',
        edge_light='#4a5056',
        text='#fcfcfc',
        muted='#b0b7be',
        faint='#868e96',
        accent='#3daee9',
        accent_deep='#2a8bc4',
        accent_fg="#ffffff",
        sidebar_grad="#232629",
        sidebar_border="#31363b",
        glass_bg="#232629",
        glass_border="#31363b",
        glass_top="#31363b",
        console_bg="#232629",
        console_border="#31363b",
        console_top="#31363b",
        minibar_bg="#232629",
        minibar_border="#31363b",
        faceplate_bg="#232629",
        faceplate_border="#3a4047",
        faceplate_top="#3a4047",
        popover_bg="#232629",
        menu_bg="#232629",
        input_bg='#141517',
        input_border='#3b4046',
        input_bottom='#3b4046',
        table_alt="rgba(255,255,255,6)",
        table_sel="rgba(61,174,233,52)",
        list_hover="rgba(255,255,255,12)",
        scroll_handle="#454c54",
        tooltip_bg="#2a2e32",
        btn_rest=("#2d3237", "#2d3237", "#2d3237", "#2d3237"),
        btn_hover=("#373d44", "#373d44", "#373d44", "#373d44"),
        btn_down=("#1f2326", "#1f2326", "#1f2326", "#1f2326"),
        btn_on=("#3daee9", "#3daee9", "#2980b9", "#2980b9"),
        btn_disabled=("#25292d", "#25292d", "#25292d", "#25292d"),
        btn_border='#3b4046',
        btn_on_border="#5bc0f5",
        btn_fg="#eff0f1",
        btn_on_fg="#ffffff",
        btn_gloss_alpha=0,
        chrome_css="#2d3237",
        chrome_hover_css="#383e45",
        aqua_gloss_css="#3daee9",
        aqua_hover_css="#54bcf2",
        chip_bg="#2d3237",
        header_bar_bg="#2a2e33",
        header_bar_hover="#343a40",
        map_bg="#141719",
        map_grid="#262b30",
        tab_radius=6,
        console_radius=8,
        chip_radius=6,
        show_beat_meter=False,
        cover_reflection=0.0,
        cover_gloss=False,
        sidebar_flat=True,
        nav_mode="left_list",
        icon_stroke=1.6,
        icon_variant="standard",
        swatch=("#1b1e20", "#232629", "#3daee9"),
    ),
    "standard_light": ThemeSpec(
        id="standard_light",
        name="Standard Light",
        short="Light",
        tagline="Clean Kubuntu / KDE Breeze light desktop — modern, crisp, nothing fancy",
        is_light=True,
        glossy=False,
        supports_mode_toggle=False,
        mode="light",
        titlebar_bgr=0x00F1F0EF,
        body_family="Segoe UI Variable, Segoe UI",
        display_family="Segoe UI Variable, Segoe UI",
    title_family="Segoe UI Variable, Segoe UI",
    title_weight=600,
        bg_top='#eff0f1',
        bg_bottom='#eff0f1',
        panel='#ffffff',
        edge='#cdd1d5',
        edge_light="#ffffff",
        text='#232629',
        muted='#5d666f',
        faint='#717981',
        accent='#3daee9',
        accent_deep='#1e7fbf',
        accent_fg="#ffffff",
        sidebar_grad="#e3e5e7",
        sidebar_border="#cdd1d6",
        glass_bg="#fcfcfc",
        glass_border="#d0d4d8",
        glass_top="#d0d4d8",
        console_bg="#fcfcfc",
        console_border="#d0d4d8",
        console_top="#d0d4d8",
        minibar_bg="#f6f7f8",
        minibar_border="#cfd3d8",
        faceplate_bg="#fcfcfc",
        faceplate_border="#c8cdd2",
        faceplate_top="#c8cdd2",
        popover_bg="#fcfcfc",
        menu_bg="#fcfcfc",
        input_bg="#ffffff",
        input_border="#c5cad0",
        input_bottom="#c5cad0",
        table_alt="rgba(0,0,0,7)",
        table_sel="rgba(41,128,185,40)",
        list_hover="rgba(0,0,0,10)",
        scroll_handle="#bcc2c9",
        tooltip_bg="#fcfcfc",
        btn_rest=("#f5f6f7", "#f5f6f7", "#eceef0", "#eceef0"),
        btn_hover=("#ffffff", "#ffffff", "#f2f4f6", "#f2f4f6"),
        btn_down=("#dfe3e8", "#dfe3e8", "#dfe3e8", "#dfe3e8"),
        btn_on=("#3daee9", "#2980b9", "#2980b9", "#1f6fa3"),
        btn_disabled=("#eceef0", "#eceef0", "#eceef0", "#eceef0"),
        btn_border="#c2c7cd",
        btn_on_border="#2980b9",
        btn_fg="#232629",
        btn_on_fg="#ffffff",
        btn_gloss_alpha=0,
        chrome_css="#f2f4f6",
        chrome_hover_css="#ffffff",
        aqua_gloss_css="#2980b9",
        aqua_hover_css="#3494d1",
        chip_bg="#eef0f2",
        header_bar_bg="#eef0f2",
        header_bar_hover="#e0e7ee",
        map_bg="#f3f5f7",
        map_grid="#d8dee5",
        tab_radius=6,
        console_radius=8,
        chip_radius=6,
        show_beat_meter=False,
        cover_reflection=0.0,
        cover_gloss=False,
        sidebar_flat=True,
        nav_mode="left_list",
        icon_stroke=1.6,
        icon_variant="standard",
        swatch=("#eff0f1", "#fcfcfc", "#2980b9"),
    ),
    "liquid_metal": None,
    "apple": _APPLE_LIGHT,
    "tuner": ThemeSpec(
        id="tuner",
        name="Tuner",
        short="Tuner",
        tagline="Business-casual Y2K car stereo · dark smoked titanium, modern L·BEAT·R meter",
        is_light=False,
        glossy=True,
        supports_mode_toggle=False,
        mode="dark",
        titlebar_bgr=0x00120E0D,
        body_family="Bahnschrift",
        display_family="Michroma",
    title_family="Exo 2",
    title_weight=600,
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
        glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(36,44,56,210), stop:1 rgba(12,16,22,235))",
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
        input_bg="rgba(7,10,14,215)",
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
        btn_gloss_alpha=145,
        chrome_css=GLOSS.format(a="#4a5563", b="#2a313b", c="#1c222a", d="#262d37"),
        chrome_hover_css=GLOSS.format(a="#5a6676", b="#333b47", c="#222932", d="#2e3642"),
        aqua_gloss_css=GLOSS.format(a="#a6f0ff", b="#33bdf0", c="#0a86c0", d="#29b8ee"),
        aqua_hover_css=GLOSS.format(a="#c2f6ff", b="#4fcaf5", c="#1395d0", d="#3cc4f3"),
        chip_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(56,66,80,195), stop:0.5 rgba(30,36,45,205), stop:1 rgba(22,27,34,220))",
        header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,22), stop:1 rgba(255,255,255,6))",
        header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(79,216,255,34), stop:1 rgba(79,216,255,10))",
        map_bg="#090d12",
        map_grid="#18222e",
        tab_radius=20,
        console_radius=32,
        chip_radius=13,
        show_beat_meter=True,
        cover_reflection=0.18,
        cover_gloss=True,
        sidebar_flat=False,
        nav_mode="left_tiles",
        icon_stroke=1.8,
        icon_variant="tuner",
        swatch=("#161b22", "#262d37", "#4fd8ff"),
    ),
    "pink": ThemeSpec(
        id="pink",
        name="Pink Notebook",
        short="Pink",
        tagline="Kawaii diary notebook · strawberry & heart icons, Polaroid sticker frame",
        is_light=True,
        glossy=True,
        supports_mode_toggle=False,
        mode="light",
        titlebar_bgr=0x00F4E2FF,
        body_family="Candara",
        display_family="Segoe Print",
    title_family="Segoe Print",
    title_weight=700,
        bg_top="#fff8fb",
        bg_bottom="#ffd9ea",
        panel="#ffecf4",
        edge="#e69cc0",
        edge_light="#ffffff",
        text="#44162c",
        muted="#874264",
        faint="#a86587",
        accent="#f24495",
        accent_deep="#c92370",
        accent_fg="#ffffff",
        sidebar_grad="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #fff9fc, stop:0.84 #ffd9ea, stop:1 #f5b4d2)",
        sidebar_border="rgba(235,145,190,140)",
        glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,244), stop:1 rgba(255,242,249,235))",
        glass_border="#eda7c9",
        glass_top="#ffffff",
        console_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,245), stop:0.5 rgba(255,228,241,232), stop:1 rgba(253,204,228,236))",
        console_border="#e89bc1",
        console_top="#ffffff",
        minibar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.15 #ffe4f1, stop:0.55 #ffc9e2, stop:1 #ffe6f2)",
        minibar_border="#eca6c8",
        faceplate_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.2 #ffe5f1, stop:0.55 #ffc7e1, stop:1 #fff4f9)",
        faceplate_border="#e38db7",
        faceplate_top="#ffffff",
        popover_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fff9fc, stop:1 #ffdaeb)",
        menu_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fffafd, stop:1 #ffdfee)",
        input_bg="rgba(255,255,255,240)",
        input_border="#e69cc0",
        input_bottom="#ffffff",
        table_alt="rgba(242,68,149,10)",
        table_sel="rgba(242,68,149,40)",
        list_hover="rgba(242,68,149,18)",
        scroll_handle="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #ffc8e1, stop:0.5 #f57ab3, stop:1 #dc4c90)",
        tooltip_bg="#fff6fa",
        btn_rest=("#ffffff", "#ffebf4", "#fcc8e0", "#ffeaf4"),
        btn_hover=("#ffffff", "#fff3f8", "#ffd6e9", "#fff2f8"),
        btn_down=("#f3b0cf", "#fbc8df", "#ffe3f0", "#f8bdd8"),
        btn_on=("#ffd0e6", "#ff6eb0", "#df2f7f", "#ff87be"),
        btn_disabled=("#f7dce8", "#ecc8d8", "#dfb4c8", "#ebd0dc"),
        btn_border="#e293ba",
        btn_on_border="#ffe8f4",
        btn_fg="#46162d",
        btn_on_fg="#ffffff",
        btn_gloss_alpha=185,
        chrome_css=GLOSS.format(a="#ffffff", b="#ffe8f2", c="#fbc7e0", d="#ffe8f2"),
        chrome_hover_css=GLOSS.format(a="#ffffff", b="#fff2f8", c="#ffd6e9", d="#fff2f8"),
        aqua_gloss_css=GLOSS.format(a="#ffcce4", b="#ff68ad", c="#de2d7d", d="#ff84bc"),
        aqua_hover_css=GLOSS.format(a="#ffdeee", b="#ff82bc", c="#eb3f8d", d="#ff9bc9"),
        chip_bg=GLOSS.format(a="#ffffff", b="#ffeaf4", c="#fccde3", d="#ffedf5"),
        header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,240), stop:1 rgba(255,212,233,180))",
        header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,226,240,245), stop:1 rgba(255,165,210,185))",
        map_bg="#fff4f8",
        map_grid="#f7cfe0",
        tab_radius=24,
        console_radius=34,
        chip_radius=13,
        show_beat_meter=True,
        cover_reflection=0.0,
        cover_gloss=True,
        sidebar_flat=False,
        nav_mode="top_bar",
        icon_stroke=1.95,
        icon_variant="pink",
        swatch=("#fff8fb", "#ffcce2", "#f24495"),
    ),
    "aero": ThemeSpec(
        id="aero",
        name="Frutiger Aero",
        short="Aero",
        tagline="2007 sky-water glass · floating 3D bubbles, translucent glass layers & aurora",
        is_light=True,
        glossy=True,
        supports_mode_toggle=False,
        mode="light",
        titlebar_bgr=0x00FCEFD8,
        body_family="Segoe UI",
        display_family="Segoe UI",
    title_family="Segoe UI",
    title_weight=300,
        bg_top="#e6faff",
        bg_bottom="#76cdf2",
        panel="#d7f3ff",
        edge="#5db0db",
        edge_light="#ffffff",
        text="#06253b",
        muted="#1c567a",
        faint="#357296",
        accent="#0099ed",
        accent_deep="#006cb8",
        accent_fg="#ffffff",
        sidebar_grad="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(242,253,255,230), stop:0.85 rgba(182,236,255,205), stop:1 rgba(120,206,245,200))",
        sidebar_border="rgba(255,255,255,210)",
        glass_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,212), stop:0.46 rgba(226,249,255,168), stop:0.52 rgba(196,238,255,155), stop:1 rgba(235,252,255,192))",
        glass_border="rgba(255,255,255,220)",
        glass_top="rgba(255,255,255,252)",
        console_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,232), stop:0.46 rgba(210,245,255,192), stop:0.52 rgba(158,224,252,186), stop:1 rgba(220,249,255,215))",
        console_border="rgba(255,255,255,235)",
        console_top="rgba(255,255,255,255)",
        minibar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,240), stop:0.15 rgba(214,246,255,218), stop:0.52 rgba(162,226,252,212), stop:1 rgba(206,244,255,230))",
        minibar_border="rgba(255,255,255,240)",
        faceplate_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.18 #d8f4ff, stop:0.5 #a6dffb, stop:0.85 #ccf0ff, stop:1 #eefbff)",
        faceplate_border="#4fa8d8",
        faceplate_top="#ffffff",
        popover_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(246,253,255,242), stop:1 rgba(196,238,255,232))",
        menu_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(248,254,255,245), stop:1 rgba(202,240,255,238))",
        input_bg="rgba(255,255,255,218)",
        input_border="#67b6df",
        input_bottom="#ffffff",
        table_alt="rgba(255,255,255,78)",
        table_sel="rgba(0,155,235,45)",
        list_hover="rgba(255,255,255,140)",
        scroll_handle="qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #b9ecff, stop:0.5 #4bb7ec, stop:1 #2292d4)",
        tooltip_bg="#f2fcff",
        btn_rest=("#ffffff", "#dff7ff", "#a5ddf9", "#d8f5ff"),
        btn_hover=("#ffffff", "#eefcff", "#bce9ff", "#e9faff"),
        btn_down=("#9ed7f5", "#bae5fb", "#d7f3ff", "#b2e2fa"),
        btn_on=("#c6fbff", "#38ccff", "#0084d6", "#39d9ff"),
        btn_disabled=("#d9f0fa", "#c2e2f2", "#a9d3e8", "#bedfed"),
        btn_border="#59aedb",
        btn_on_border="#e8fcff",
        btn_fg="#062840",
        btn_on_fg="#ffffff",
        btn_gloss_alpha=210,
        chrome_css=GLOSS.format(a="#ffffff", b="#d9f4ff", c="#a6ddf9", d="#d4f3ff"),
        chrome_hover_css=GLOSS.format(a="#ffffff", b="#e8f9ff", c="#bde8ff", d="#e4f8ff"),
        aqua_gloss_css=GLOSS.format(a="#c2fbff", b="#32c9ff", c="#0085d8", d="#38daff"),
        aqua_hover_css=GLOSS.format(a="#d8fdff", b="#55d4ff", c="#0d96e8", d="#5ae2ff"),
        chip_bg=GLOSS.format(a="#ffffff", b="#daf5ff", c="#b2e2fa", d="#dcf6ff"),
        header_bar_bg="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,220), stop:1 rgba(180,232,255,135))",
        header_bar_hover="qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(190,248,255,235), stop:1 rgba(95,205,255,145))",
        map_bg="#e6f7ff",
        map_grid="#b8e1f3",
        tab_radius=22,
        console_radius=34,
        chip_radius=13,
        show_beat_meter=True,
        cover_reflection=0.22,
        cover_gloss=True,
        sidebar_flat=False,
        nav_mode="top_bar",
        icon_stroke=1.85,
        icon_variant="aero",
        swatch=("#e6faff", "#8cd4f5", "#19cf8b"),
    ),
}

_LIQUID_DARK = replace(
    THEMES["standard_dark"],
    id="liquid_metal",
    name="Liquid Metal",
    short="Liquid",
    tagline="Molten chrome droplets on a studio floor · fused mercury transport, seek thread and beat",
    supports_mode_toggle=True,
    mode="dark",
    titlebar_bgr=0x001A1612,
    body_family="Bahnschrift",
    display_family="Michroma",
    title_family="Exo 2",
    title_weight=800,
    bg_top="#1b1f26",
    bg_bottom="#0a0c0f",
    panel="#161a20",
    edge="#2b313b",
    edge_light="#3b434f",
    text="#eef2f7",
    muted="#a7b1be",
    faint="#7b8592",
    accent="#b3bfff",
    accent_deep="#7c8af0",
    accent_fg="#0c1117",
    sidebar_grad="#14171c",
    sidebar_border="#262b33",
    glass_bg="rgba(255,255,255,12)",
    glass_border="rgba(255,255,255,30)",
    glass_top="rgba(255,255,255,40)",
    console_bg="rgba(255,255,255,12)",
    console_border="rgba(255,255,255,30)",
    console_top="rgba(255,255,255,40)",
    minibar_bg="#14171c",
    minibar_border="#262b33",
    faceplate_bg="rgba(255,255,255,12)",
    faceplate_border="rgba(255,255,255,30)",
    faceplate_top="rgba(255,255,255,40)",
    popover_bg="#1a1e25",
    menu_bg="#1a1e25",
    input_bg="rgba(9,11,15,150)",
    input_border="rgba(255,255,255,30)",
    input_bottom="rgba(255,255,255,30)",
    table_alt="rgba(255,255,255,6)",
    table_sel="rgba(179,191,255,46)",
    list_hover="rgba(255,255,255,14)",
    scroll_handle="#3b424d",
    tooltip_bg="#1f242c",
    btn_on=("#fbfcfe", "#dfe5ec", "#9da8b6", "#f3f5f8"),
    btn_on_border="#ffffff",
    btn_on_fg="#0c1117",
    chrome_css=GLOSS.format(a="#fbfcfe", b="#dfe5ec", c="#9da8b6", d="#f3f5f8"),
    chrome_hover_css=GLOSS.format(a="#ffffff", b="#e9eef3", c="#b0bac6", d="#f6f8fa"),
    aqua_gloss_css=GLOSS.format(a="#e3e8ff", b="#bcc6ff", c="#9aa8f6", d="#c8d0ff"),
    aqua_hover_css=GLOSS.format(a="#eef1ff", b="#cbd3ff", c="#aab6f8", d="#d6dcff"),
    chip_bg="rgba(255,255,255,14)",
    header_bar_bg="rgba(255,255,255,10)",
    header_bar_hover="rgba(255,255,255,20)",
    map_bg="#0e1115",
    map_grid="#1e232b",
    tab_radius=18,
    console_radius=28,
    chip_radius=13,
    nav_mode="top_bar",
    icon_stroke=1.75,
    swatch=("#0f1216", "#cfd6df", "#b3bfff"),
)

_LIQUID_LIGHT = replace(
    THEMES["standard_light"],
    id="liquid_metal",
    name="Liquid Metal",
    short="Liquid",
    tagline=_LIQUID_DARK.tagline,
    supports_mode_toggle=True,
    mode="light",
    titlebar_bgr=0x00FBF8F7,
    body_family="Bahnschrift",
    display_family="Michroma",
    title_family="Exo 2",
    title_weight=800,
    bg_top="#f7f8fb",
    bg_bottom="#dde2e9",
    text="#141920",
    muted="#4c5664",
    faint="#6d7886",
    accent="#4651c4",
    accent_deep="#353fa8",
    accent_fg="#ffffff",
    glass_bg="rgba(255,255,255,165)",
    glass_border="rgba(20,30,45,34)",
    glass_top="rgba(255,255,255,235)",
    console_bg="rgba(255,255,255,165)",
    console_border="rgba(20,30,45,34)",
    console_top="rgba(255,255,255,235)",
    faceplate_bg="rgba(255,255,255,165)",
    faceplate_border="rgba(20,30,45,34)",
    faceplate_top="rgba(255,255,255,235)",
    input_bg="rgba(255,255,255,190)",
    input_border="rgba(20,30,45,34)",
    table_sel="rgba(70,81,196,34)",
    btn_on=("#fbfcfe", "#dfe5ec", "#9da8b6", "#f3f5f8"),
    btn_on_border="#7d8796",
    btn_on_fg="#0c1117",
    chrome_css=GLOSS.format(a="#fbfcfe", b="#dfe5ec", c="#9da8b6", d="#f3f5f8"),
    chrome_hover_css=GLOSS.format(a="#ffffff", b="#e9eef3", c="#b0bac6", d="#f6f8fa"),
    aqua_gloss_css=GLOSS.format(a="#8f99ef", b="#5a65d6", c="#3f4ac0", d="#6a74de"),
    aqua_hover_css=GLOSS.format(a="#a3abf2", b="#6c76de", c="#4f59ca", d="#7d86e4"),
    map_bg="#eef1f5",
    map_grid="#d6dce4",
    tab_radius=18,
    console_radius=28,
    chip_radius=13,
    nav_mode="top_bar",
    icon_stroke=1.75,
    swatch=("#f3f5f8", "#c8d0da", "#4651c4"),
)

THEMES["liquid_metal"] = _LIQUID_DARK
THEMES["modern"] = replace(
    THEMES["tuner"],
    id="modern",
    name="Modern",
    short="Modern",
    tagline="The original MuQ·DJ · gunmetal tiles, aqua light, cover-tinted",
    body_family="Exo 2",
    display_family="Michroma",
    title_family="",
    title_weight=400,
    nav_mode="left_tiles",
    show_beat_meter=True,
    cover_reflection=0.2,
    icon_variant="standard",
    swatch=("#161b22", "#2a313b", "#4fd8ff"),
)

_LEGACY_ALIASES = {
    "minimal": "standard_dark",
    "liquid": "liquid_metal",
    "kawaii": "pink",
}

_ACTIVE_THEME = "tuner"
_ACTIVE_MODES: dict[str, str] = {"liquid_metal": "dark", "apple": "light"}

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

DISPLAY = THEMES["tuner"].display_family
BODY = THEMES["tuner"].body_family
FONT_DIR = Path(__file__).parent / "fonts"
_fonts_loaded = False

# Kept for backward compatibility with any external import (UI uses automatic per-theme fonts)
FONT_PRESETS: dict[str, tuple[str, str, str]] = {
    "hybrid": ("Theme Default", "Segoe UI", "Michroma"),
}
_ACTIVE_PRESET = "hybrid"


def active_theme() -> ThemeSpec:
    tid = _ACTIVE_THEME
    if tid == "liquid_metal":
        return _LIQUID_LIGHT if _ACTIVE_MODES.get("liquid_metal", "dark") == "light" else _LIQUID_DARK
    if tid == "apple":
        return _APPLE_DARK if _ACTIVE_MODES.get("apple", "light") == "dark" else _APPLE_LIGHT
    return THEMES.get(tid, THEMES["tuner"])


def current_theme() -> str:
    return _ACTIVE_THEME


def current_theme_mode(theme_id: str | None = None) -> str:
    tid = _LEGACY_ALIASES.get(theme_id or _ACTIVE_THEME, theme_id or _ACTIVE_THEME)
    if tid in _ACTIVE_MODES:
        return _ACTIVE_MODES[tid]
    return THEMES.get(tid, THEMES["tuner"]).mode


def set_theme(theme_id: str, mode: str | None = None) -> str:
    """Switch active visual theme (and optional light/dark mode) and sync curated fonts & color tokens."""
    global _ACTIVE_THEME, BG_TOP, BG_BOTTOM, PANEL, EDGE, EDGE_LIGHT, TEXT, MUTED, FAINT, AQUA, AQUA_DEEP
    global CHROME, CHROME_HOVER, AQUA_GLOSS, DISPLAY, BODY, STYLESHEET
    tid = _LEGACY_ALIASES.get(theme_id, theme_id)
    key = tid if tid in THEMES else "tuner"
    _ACTIVE_THEME = key
    if mode in ("light", "dark") and key in _ACTIVE_MODES:
        _ACTIVE_MODES[key] = mode
    t = active_theme()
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
    BODY = t.body_family
    DISPLAY = t.display_family
    STYLESHEET = build_stylesheet()
    return key


def _apply_crisp_aa(f: QFont) -> QFont:
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality)
    f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return f


def current_font_preset() -> str:
    return _ACTIVE_PRESET


def set_font_preset(preset_id: str) -> str:
    return _ACTIVE_PRESET


def load_fonts():
    global _fonts_loaded
    if _fonts_loaded:
        return
    _fonts_loaded = True
    for f in FONT_DIR.glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(f))


def families(spec: str, *fallback: str) -> list[str]:
    out = [s.strip() for s in spec.split(",") if s.strip()]
    return out + [f for f in fallback if f not in out]


def qss_families(spec: str) -> str:
    return ", ".join(f'"{f}"' for f in families(spec, "Segoe UI")) + ", sans-serif"


def skin():
    from .skins import get
    return get(active_theme().id)


def display_font(px: int, spacing: float = 1.0) -> QFont:
    load_fonts()
    t = active_theme()
    f = QFont()
    f.setFamilies(families(t.display_family, "Segoe UI", "sans-serif"))
    f.setPixelSize(px)
    if t.display_family == "Michroma":
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
        f.setCapitalization(QFont.AllUppercase)
    return _apply_crisp_aa(f)


def title_font(px: int, weight=None) -> QFont:
    load_fonts()
    t = active_theme()
    f = QFont()
    f.setFamilies(families(t.title_family or t.display_family, "Segoe UI", "sans-serif"))
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(t.title_weight) if weight is None or t.title_family else weight)
    return _apply_crisp_aa(f)


def lcd_font(px: int, bold: bool = True) -> QFont:
    return display_font(px)


def body_font(px: int, weight=QFont.Normal) -> QFont:
    load_fonts()
    t = active_theme()
    f = QFont()
    f.setFamilies(families(t.body_family, "Segoe UI", "sans-serif"))
    f.setPixelSize(px)
    f.setWeight(weight)
    return _apply_crisp_aa(f)


def ui_font() -> QFont:
    load_fonts()
    t = active_theme()
    f = QFont()
    f.setFamilies(families(t.body_family, "Segoe UI", "sans-serif"))
    f.setPointSizeF(10)
    return _apply_crisp_aa(f)


def build_stylesheet() -> str:
    """Generate the full QSS stylesheet for the currently active ThemeSpec."""
    t = active_theme()
    disp = qss_families(t.display_family)
    body = qss_families(t.body_family)
    slider_groove_bg = "rgba(0,0,0,42)" if t.is_light else "rgba(4,7,11,200)"
    slider_groove_bd = "rgba(255,255,255,190)" if t.is_light else "rgba(255,255,255,24)"
    tab_bd = t.edge if t.is_light else ("#3f464e" if not t.glossy else "#38414e")
    tab_top = "#ffffff" if (t.is_light and t.glossy) else (t.edge if not t.glossy else "#7c8898")
    tab_on_bd = t.btn_on_border
    tab_on_top = "#ffffff" if t.glossy else t.btn_on_border
    ghost_hover_bg = "rgba(255,255,255,145)" if t.is_light else "rgba(255,255,255,14)"
    ghost_hover_bd = t.edge if t.is_light else "rgba(255,255,255,26)"
    hdr_sep = "rgba(0,0,0,22)" if t.is_light else "rgba(255,255,255,18)"
    seg_rad = 6 if not t.glossy else (15 if t.id != "apple" else 9)
    card_rad = 10 if not t.glossy else (26 if t.id == "liquid_metal" else 20)
    top_tab_rad = 18 if t.id in ("liquid_metal", "aero", "pink") else 8
    mac_hover_bg = "rgba(0,0,0,12)" if t.is_light else "rgba(255,255,255,14)"

    # On Liquid Metal dark studio mode, page titles sitting directly on dark studio backdrop need light ink!
    page_title_col = "#eef3f9" if (t.id == "liquid_metal" and t.mode == "dark") else t.text
    page_sub_col = "#c2ccd8" if (t.id == "liquid_metal" and t.mode == "dark") else t.muted
    page_faint_col = "#9ca8b8" if (t.id == "liquid_metal" and t.mode == "dark") else t.faint

    return f"""
* {{ outline: none; }}
QWidget {{ color: {t.text}; background: transparent; selection-background-color: {t.accent_deep}; selection-color: white; }}
#Root {{ background: transparent; }}
QToolTip {{ background: {t.tooltip_bg}; color: {t.text}; border: 1px solid {t.edge}; padding: 5px 9px; border-radius: 8px; font-size: 11px; }}

#Sidebar {{ background: {t.sidebar_grad}; border-right: 1px solid {t.sidebar_border}; }}
#TopNavBar {{ background: {t.minibar_bg}; border-bottom: 1px solid {t.sidebar_border}; }}
#Brand {{ font-family: {disp}; font-size: 13px; font-weight: 700; letter-spacing: 0.8px; color: {t.text}; }}
#BrandSub {{ font-family: {disp}; font-size: 7px; letter-spacing: 0.3px; color: {t.accent}; }}

QToolButton#SideTab {{ background: {t.chrome_css}; border: 1px solid {tab_bd}; border-top-color: {tab_top}; border-radius: {t.tab_radius}px;
    color: {t.muted}; font-family: {body}; font-size: 9px; font-weight: 700; letter-spacing: 1px; padding: 8px 2px 6px 2px; }}
QToolButton#SideTab:hover {{ background: {t.chrome_hover_css}; color: {t.text}; border-top-color: {tab_on_top}; }}
QToolButton#SideTab:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; }}

QToolButton#TopNavTab {{ background: {t.chrome_css}; border: 1px solid {tab_bd}; border-top-color: {tab_top};
    border-radius: {top_tab_rad}px; color: {t.muted}; font-family: {body}; font-size: 12px; font-weight: 600;
    padding: 0 15px; min-height: 36px; max-height: 36px; }}
QToolButton#TopNavTab:hover {{ background: {t.chrome_hover_css}; color: {t.text}; border-top-color: {tab_on_top}; }}
QToolButton#TopNavTab:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; font-weight: 700; }}

QToolButton#AppleTextTab {{ background: transparent; border: 1px solid transparent; border-radius: 7px;
    color: {t.text}; font-family: {body}; font-size: 13px; font-weight: 500; padding: 5px 12px; min-height: 28px; }}
QToolButton#AppleTextTab:hover {{ background: {mac_hover_bg}; }}
QToolButton#AppleTextTab:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; font-weight: 600; }}

QToolButton#MacSideTab {{ background: transparent; border: none; border-radius: {t.tab_radius}px;
    color: {t.muted}; font-family: {body}; font-size: 13px; font-weight: 500; padding: 8px 12px; text-align: left; }}
QToolButton#MacSideTab:hover {{ background: {mac_hover_bg}; color: {t.text}; }}
QToolButton#MacSideTab:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; font-weight: 600; }}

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

#Title {{ font-family: {body}; font-size: 24px; font-weight: 600; color: {page_title_col}; }}
#Sub {{ color: {page_sub_col}; font-size: 13px; }}
#Faint {{ color: {page_faint_col}; font-size: 11px; }}
#Glass #Title, #WelcomeCard #Title, #Popover #Title {{ color: {t.text}; }}
#Glass #Sub, #WelcomeCard #Sub, #Popover #Sub {{ color: {t.muted}; }}
#Glass #Faint, #TopNavBar #Faint, #MiniBar #Faint {{ color: {t.muted}; }}
#Section {{ color: {t.accent}; font-family: {disp}; font-size: 9px; font-weight: 700; letter-spacing: 1px; }}
#Crumb {{ color: {page_sub_col}; font-family: {body}; font-size: 13px; font-weight: 600; }}

#Glass {{ background: {t.glass_bg}; border: 1px solid {t.glass_border}; border-top-color: {t.glass_top}; border-radius: {card_rad}px; }}
#AeroStageCard {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,200), stop:0.46 rgba(226,249,255,155), stop:1 rgba(196,238,255,155));
    border: 1.5px solid rgba(255,255,255,235); border-radius: 26px; }}
#PinkNotebookCard {{ background: rgba(255,255,255,244); border: 2px solid #f2b4d3; border-radius: 24px; }}
#AppleCard {{ background: {t.glass_bg}; border: 1px solid {t.glass_border}; border-radius: 18px; }}
#Console {{ background: {t.console_bg}; border: 1px solid {t.console_border}; border-top-color: {t.console_top}; border-radius: {t.console_radius}px; }}
#FlatConsole {{ background: {t.console_bg}; border: none; border-top: 1px solid {t.console_border}; border-radius: 0px; }}
#Popover {{ background: {t.popover_bg}; border: 1px solid {t.edge_light}; border-top-color: {tab_on_top}; border-radius: {card_rad}px; }}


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

QMenu {{ background: {t.menu_bg}; border: 1px solid {t.edge}; border-top-color: {tab_on_top}; border-radius: {max(8, card_rad - 6)}px; padding: 6px; }}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: {max(5, t.chip_radius - 4)}px; background: transparent; font-size: 12px; color: {t.text}; }}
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
    border-radius: {min(14, t.tab_radius)}px; color: {t.muted}; font-family: {body}; font-size: 11px; font-weight: 600; padding: 6px 8px; text-align: center; }}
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
    color: {page_sub_col}; font-family: {body}; font-size: 11px; font-weight: 600; min-height: 26px; max-height: 26px; padding: 0 12px; }}
QPushButton#GhostPill:hover {{ background: {ghost_hover_bg}; border-color: {ghost_hover_bd}; color: {t.text}; }}
QPushButton#GhostPill:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {tab_on_bd}; border-top-color: {tab_on_top}; font-weight: 700; }}

QPushButton#LinkBtn {{ background: transparent; border: none; padding: 0; text-align: left; }}
QPushButton#LinkBtn:hover {{ text-decoration: underline; }}

#InspectorCard {{ background: {t.popover_bg}; border: 1px solid {t.edge_light}; border-top-color: {t.accent}; border-radius: {card_rad}px; }}
#WelcomeCard {{ background: {t.glass_bg}; border: 1px solid {t.edge_light}; border-top-color: {t.accent}; border-radius: {card_rad + 4}px; }}
#MiniFaceplate {{ background: {t.faceplate_bg}; border: 1px solid {t.faceplate_border}; border-top-color: {t.faceplate_top}; border-radius: {card_rad}px; }}

QProgressBar#AquaBar {{ background: {slider_groove_bg}; border: 1px solid {t.edge}; border-radius: 5px; height: 10px; color: transparent; }}
QProgressBar#AquaBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_deep}, stop:1 {t.accent}); }}
""" + skin().extra_qss()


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
    "settings": '<circle cx="12" cy="12" r="3.2"/><path d="M12 3.2v2.2M12 18.6v2.2M5.8 5.8l1.6 1.6M16.6 16.6l1.6 1.6M3.2 12h2.2M18.6 12h2.2M5.8 18.2l1.6-1.6M16.6 7.4l1.6-1.6"/>',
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
    "strawberry": '<path d="M12 20.5c-4.2-1.2-6.8-5.4-6.8-9.2 0-2.6 1.8-4.3 4.1-4.3 1.2 0 2.1.4 2.7 1 .6-.6 1.5-1 2.7-1 2.3 0 4.1 1.7 4.1 4.3 0 3.8-2.6 8-6.8 9.2z" fill="#ff5a96" stroke="#c82368" stroke-width="1.5"/><path d="M8.5 7.2c1.2-1.8 2.5-2.6 3.5-2.8 1 .2 2.3 1 3.5 2.8M12 4.2V2.6" stroke="#3db86a" stroke-width="2" fill="none"/><circle cx="9.6" cy="11.2" r=".7" fill="#fff3f8" stroke="none"/><circle cx="14.4" cy="11.2" r=".7" fill="#fff3f8" stroke="none"/><circle cx="12" cy="14.4" r=".7" fill="#fff3f8" stroke="none"/><circle cx="10.2" cy="16.4" r=".6" fill="#fff3f8" stroke="none"/><circle cx="13.8" cy="16.4" r=".6" fill="#fff3f8" stroke="none"/>',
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

# Kawaii Pink custom strawberry & heart icon overrides!
_PINK_ICONS = {
    "player": _ICONS["strawberry"],
    "dj": _ICONS["strawberry"],
    "albums": '<path d="M12 19.2s-6.4-4.1-7.9-7.7C2.9 8.6 4.8 5.6 7.7 5.6c1.8 0 3.2.9 4.3 2.2 1.1-1.3 2.5-2.2 4.3-2.2 2.9 0 4.8 3 3.6 5.9-1.5 3.6-7.9 7.7-7.9 7.7z"/><circle cx="9.2" cy="10.2" r="1.2" fill="currentColor" stroke="none"/><circle cx="14.8" cy="10.2" r="1.2" fill="currentColor" stroke="none"/>',
    "playlists": '<path d="M4.5 6.5h9M4.5 11.5h8.5M4.5 16.5h6"/><path d="M17.5 18.8s-3.3-2.1-4.1-4c-.6-1.5.3-3 1.8-3 .9 0 1.6.5 2.3 1.1.7-.6 1.4-1.1 2.3-1.1 1.5 0 2.4 1.5 1.8 3-.8 1.9-4.1 4-4.1 4z" fill="currentColor"/>',
    "sparkle": '<path d="M12 3.5l2 5.2 5.2 2-5.2 2-2 5.2-2-5.2-5.2-2 5.2-2z" fill="currentColor"/>',
}


def _screen_ratio() -> float:
    app = QGuiApplication.instance()
    screen = app.primaryScreen() if app else None
    return max(1.0, screen.devicePixelRatio()) if screen else 2.0


@lru_cache(maxsize=1024)
def _render_icon(name: str, colour: str, size: int, ratio: float, stroke: float = 1.8, variant: str = "tuner") -> QPixmap:
    glyph = skin().glyph(name) or _ICONS[name]
    join = cap = "round"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colour}" '
           f'stroke-width="{stroke}" stroke-linecap="{cap}" stroke-linejoin="{join}">{glyph}</svg>').replace("currentColor", colour)
    px = QPixmap(round(size * ratio), round(size * ratio))
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    px.setDevicePixelRatio(ratio)
    return px


def icon_pixmap(name: str, colour: str | None = None, size: int = 18, ratio: float | None = None) -> QPixmap:
    t = active_theme()
    col = colour or skin().icon_colour(name) or t.text
    return _render_icon(name, col, size, round(ratio or _screen_ratio(), 2), t.icon_stroke, t.id)


def icon(name: str, colour: str | None = None, checked: str | None = None, size: int = 18) -> QIcon:
    t = active_theme()
    off_col = colour if colour is not None else (skin().icon_colour(name) or t.text)
    on_col = checked or off_col
    ic = QIcon()
    ic.addPixmap(icon_pixmap(name, off_col, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(icon_pixmap(name, on_col, size), QIcon.Normal, QIcon.On)
    return ic


def colour(hex_: str, alpha: int = 255) -> QColor:
    c = QColor(hex_)
    c.setAlpha(alpha)
    return c

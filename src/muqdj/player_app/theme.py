"""Y2K liquid-metal theme: gunmetal body, chrome capsules, aqua LCD glow,
and an iridescent purple-to-cyan accent (think 2001 wraparound sunglasses)."""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QProxyStyle
from PySide6.QtSvg import QSvgRenderer

BG_TOP = "#161b22"
BG_BOTTOM = "#06080b"
PANEL = "#12161c"
EDGE = "#2c3440"
EDGE_LIGHT = "#5d6877"
TEXT = "#e3eaf2"
MUTED = "#8492a3"
FAINT = "#566273"
AQUA = "#4fd8ff"
AQUA_DEEP = "#0a86c0"
IRIS_A = "#8a5cff"
IRIS_B = "#3fe0ff"
LCD_BG = "#04161d"
LCD_ON = "#6ff3ff"
LCD_GHOST = "#0d2e38"


DISPLAY = "Michroma"
BODY = "Exo 2"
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


def _apply_crisp_aa(f: QFont) -> QFont:
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality)
    f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return f


def current_font_preset() -> str:
    return _ACTIVE_PRESET


def set_font_preset(preset_id: str) -> str:
    """Switch active UI & display fonts globally with crisp anti-aliasing."""
    global DISPLAY, BODY, _ACTIVE_PRESET
    key = preset_id if preset_id in FONT_PRESETS else "hybrid"
    _ACTIVE_PRESET = key
    _, body_name, display_name = FONT_PRESETS[key]
    BODY = body_name
    DISPLAY = display_name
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
    """Return STYLESHEET bound to the currently selected display and body font families."""
    return (
        STYLESHEET
        .replace('font-family: "Michroma";', f'font-family: "{DISPLAY}", "Segoe UI Semibold", sans-serif;')
        .replace('font-family: "Exo 2";', f'font-family: "{BODY}", "Segoe UI", sans-serif;')
    )


class Y2KStyle(QProxyStyle):
    """Fusion, plus frameless translucent popups so menus can have real rounded corners."""

    def __init__(self):
        super().__init__("Fusion")

    def polish(self, target):
        if isinstance(target, QMenu) and not target.testAttribute(Qt.WA_TranslucentBackground):
            target.setWindowFlags(target.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
            target.setAttribute(Qt.WA_TranslucentBackground)
        return super().polish(target)


GLOSS = ("qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {a}, stop:0.48 {b}, stop:0.52 {c}, stop:1 {d})")
CHROME = GLOSS.format(a="#4a5563", b="#2a313b", c="#1c222a", d="#262d37")
CHROME_HOVER = GLOSS.format(a="#5a6676", b="#333b47", c="#222932", d="#2e3642")
AQUA_GLOSS = GLOSS.format(a="#a6f0ff", b="#33bdf0", c="#0a86c0", d="#29b8ee")

STYLESHEET = f"""
* {{ outline: none; }}
QWidget {{ color: {TEXT}; background: transparent; selection-background-color: {AQUA_DEEP}; selection-color: white; }}
#Root {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {BG_TOP}, stop:1 {BG_BOTTOM}); }}
QToolTip {{ background: #1b2129; color: {TEXT}; border: 1px solid {EDGE_LIGHT}; padding: 5px 8px; border-radius: 8px; }}

#Sidebar {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1e252e, stop:0.9 #11151b, stop:1 #090b0e);
           border-right: 1px solid {EDGE}; }}
#Brand {{ font-family: "Michroma"; font-size: 12px; letter-spacing: 2px; color: {TEXT}; }}
#BrandSub {{ font-family: "Michroma"; font-size: 7px; letter-spacing: 1.5px; color: {AQUA}; }}
QToolButton#SideTab {{ background: {CHROME}; border: 1px solid #3a4350; border-top-color: #7a8696; border-radius: 22px;
    color: {MUTED}; font-family: "Michroma"; font-size: 8px; letter-spacing: 1px; padding: 8px 2px 6px 2px; }}
QToolButton#SideTab:hover {{ background: {CHROME_HOVER}; color: {TEXT}; }}
QToolButton#SideTab:checked {{ background: {AQUA_GLOSS}; color: #03202c; border-color: #8fe9ff; border-top-color: #e6fbff; }}

QPushButton#Seg {{ background: {CHROME}; border: 1px solid #3a4350; border-top-color: #6d7888; border-radius: 0;
    color: {MUTED}; font-family: "Michroma"; font-size: 9px; letter-spacing: 1px; padding: 8px 15px; }}
QPushButton#Seg:hover {{ color: {TEXT}; }}
QPushButton#Seg:checked {{ background: {AQUA_GLOSS}; color: #03202c; border-color: #8fe9ff; }}
QPushButton#SegFirst {{ border-top-left-radius: 15px; border-bottom-left-radius: 15px; }}
QPushButton#SegLast {{ border-top-right-radius: 15px; border-bottom-right-radius: 15px; }}

QPushButton#Pill {{ background: {CHROME}; border: 1px solid #3a4350; border-top-color: #7a8696; border-radius: 15px;
    padding: 7px 16px; min-height: 16px; font-family: "Michroma"; font-size: 9px; letter-spacing: 0.5px; color: {TEXT}; }}
QPushButton#Pill:hover {{ background: {CHROME_HOVER}; }}
QPushButton#Pill:pressed {{ background: #1a1f26; }}
QPushButton#Pill:checked {{ background: {AQUA_GLOSS}; color: #03202c; border-color: #8fe9ff; }}
QPushButton#PillAqua {{ background: {AQUA_GLOSS}; border: 1px solid #8fe9ff; border-top-color: #e6fbff; border-radius: 15px;
    padding: 7px 18px; min-height: 16px; font-family: "Michroma"; font-size: 9px; letter-spacing: 0.5px; color: #03202c; }}
QPushButton#PillAqua:hover {{ background: {GLOSS.format(a="#c2f6ff", b="#4fcaf5", c="#1395d0", d="#3cc4f3")}; }}

QLineEdit {{ background: #07090c; border: 1px solid {EDGE}; border-bottom-color: #3d4756; border-radius: 15px;
    padding: 6px 14px; color: {TEXT}; selection-background-color: {AQUA_DEEP}; }}
QLineEdit:focus {{ border-color: {AQUA}; }}

#Title {{ font-family: "Michroma"; font-size: 21px; letter-spacing: 1px; }}
#Sub {{ color: {MUTED}; }}
#Faint {{ color: {FAINT}; font-size: 11px; }}
#Section {{ color: {AQUA}; font-family: "Michroma"; font-size: 8px; letter-spacing: 2px; }}
#Crumb {{ color: {MUTED}; font-family: "Michroma"; font-size: 10px; letter-spacing: 1px; }}

#Glass {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(40,48,60,170), stop:1 rgba(14,17,22,200));
    border: 1px solid {EDGE}; border-top-color: #48525f; border-radius: 18px; }}
#Console {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(70,80,96,120), stop:0.5 rgba(24,29,37,170),
    stop:1 rgba(12,15,19,210)); border: 1px solid rgba(255,255,255,26); border-top-color: rgba(255,255,255,80);
    border-radius: 34px; }}
#Popover {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #262e39, stop:1 #12161c);
    border: 1px solid {EDGE_LIGHT}; border-top-color: #8a96a6; border-radius: 22px; }}
#MiniBar {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2a313b, stop:0.06 #1a1f27, stop:1 #0c0f13);
    border-top: 1px solid #4a5462; }}

QTableView, QListView, QTreeView {{ background: transparent; border: none; gridline-color: transparent; }}
QTableView::item, QTreeView::item {{ padding: 0 8px; border: none; }}
QTableView::item:selected, QTreeView::item:selected, QListView::item:selected {{ background: rgba(79,216,255,40); color: {TEXT}; }}
QTableView {{ alternate-background-color: rgba(255,255,255,8); }}
QHeaderView::section {{ background: transparent; color: {FAINT}; border: none; border-bottom: 1px solid {EDGE};
    padding: 7px 8px; font-family: "Michroma"; font-size: 8px; letter-spacing: 1px; }}
QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ padding: 7px 10px; border-radius: 12px; margin: 1px 0; color: {MUTED}; }}
QListWidget::item:hover {{ background: rgba(255,255,255,10); color: {TEXT}; }}
#Legend::item {{ padding: 6px 8px; font-weight: 600; }}
QListWidget::item:selected {{ background: {AQUA_GLOSS}; color: #03202c; font-weight: 700; }}

QMenu {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #232a34, stop:1 #14181e); border: 1px solid {EDGE_LIGHT};
    border-top-color: #7a8696; border-radius: 14px; padding: 7px; }}
QMenu::item {{ padding: 7px 28px 7px 12px; border-radius: 10px; background: transparent; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::item:selected {{ background: {AQUA_GLOSS}; color: #03202c; }}
QMenu::separator {{ height: 1px; background: {EDGE}; margin: 5px 8px; }}

QSlider::groove:horizontal {{ height: 6px; border-radius: 3px; background: #05070a; border: 1px solid #2a323d; }}
QSlider::sub-page:horizontal {{ border-radius: 3px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {IRIS_A}, stop:1 {IRIS_B}); }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
    background: qradialgradient(cx:0.35, cy:0.3, radius:0.9, fx:0.35, fy:0.3, stop:0 #ffffff, stop:0.45 #b9c4d0, stop:1 #4d5866);
    border: 1px solid #1a1f26; }}

QScrollBar:vertical {{ background: transparent; width: 11px; margin: 3px; }}
QScrollBar::handle:vertical {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #5c6878, stop:0.5 #3a434f, stop:1 #262d36);
    border-radius: 4px; min-height: 40px; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 3px; }}
QScrollBar::handle:horizontal {{ background: #3a434f; border-radius: 4px; min-width: 40px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}
QSplitter::handle {{ background: transparent; }}
QInputDialog, QMessageBox {{ background: {PANEL}; }}

QPushButton#DbBadge {{ background: rgba(12, 16, 22, 180); border: 1px solid {EDGE}; border-top-color: #4b5563;
    border-radius: 12px; color: {MUTED}; font-size: 10px; padding: 6px 5px; text-align: center; }}
QPushButton#DbBadge:hover {{ border-color: {AQUA}; color: {TEXT}; background: rgba(24, 34, 46, 220); }}

QPushButton#SubTab {{ background: {CHROME}; border: 1px solid #3a4350; border-top-color: #6d7888; border-radius: 11px;
    color: {MUTED}; font-family: "Michroma"; font-size: 8px; letter-spacing: 1px; padding: 4px 12px; }}
QPushButton#SubTab:hover {{ color: {TEXT}; background: {CHROME_HOVER}; }}
QPushButton#SubTab:checked {{ background: {AQUA_GLOSS}; color: #03202c; border-color: #8fe9ff; border-top-color: #e6fbff; }}

QPushButton#MiniChip {{ background: rgba(16, 22, 30, 190); border: 1px solid #384352; border-radius: 10px;
    color: {MUTED}; font-family: "Michroma"; font-size: 8px; letter-spacing: 0.8px; padding: 3px 9px; }}
QPushButton#MiniChip:hover {{ border-color: {AQUA}; color: {TEXT}; }}
QPushButton#MiniChip:checked {{ background: {AQUA_GLOSS}; color: #03202c; border-color: #8fe9ff; }}

QPushButton#LinkBtn {{ background: transparent; border: none; padding: 0; text-align: left; }}
QPushButton#LinkBtn:hover {{ text-decoration: underline; }}

#InspectorCard {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(30,38,48,238), stop:1 rgba(12,16,22,244));
    border: 1px solid {EDGE_LIGHT}; border-top-color: #8fe9ff; border-radius: 18px; }}

#WelcomeCard {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(36,44,56,220), stop:1 rgba(11,15,21,240));
    border: 1px solid {EDGE_LIGHT}; border-top-color: #8fe9ff; border-radius: 26px; }}

#MiniFaceplate {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #556170, stop:0.14 #2c343f, stop:0.5 #1b212a, stop:0.88 #12161d, stop:1 #28303b);
    border: 1px solid #7d8b9c; border-top-color: #c2d0de; border-radius: 20px; }}

QProgressBar#AquaBar {{ background: #05070a; border: 1px solid #2a323d; border-radius: 5px; height: 10px; color: transparent; }}
QProgressBar#AquaBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {IRIS_A}, stop:1 {IRIS_B}); }}
"""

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

"""The encoder wears the player's Y2K liquid-metal look: same palette, fonts, icons
and chrome, plus rules for the encoder's forms, cards and progress bars."""

from __future__ import annotations

import os
import tempfile

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap

from ..player_app import theme as pt
from ..player_app.theme import (AQUA, AQUA_DEEP, AQUA_GLOSS, CHROME, CHROME_HOVER, EDGE, EDGE_LIGHT, FAINT, GLOSS,
                                IRIS_A, IRIS_B, MUTED, TEXT, Y2KStyle, body_font, display_font, load_fonts)

BG = "#07090c"
SURFACE = pt.PANEL
SURFACE_2 = "#1a2029"
SURFACE_3 = "#252d38"
BORDER = EDGE
ACCENT = AQUA
ACCENT_2 = "#5ff0b8"
DANGER = "#ff6b81"
WARN = "#f5b754"

pt._ICONS.update({
    "encode": '<path d="M3 12h1.5M7 8.5v7M11 5v14M15 7.5v9M19 10v4"/>',
    "library": '<path d="M4.5 6h14M4.5 10.5h14M4.5 15h9M4.5 19.5h6"/><circle cx="17.6" cy="18" r="2.2"/><path d="M19.8 18v-6.5"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="m19.5 19.5-3.6-3.6"/>',
    "database": '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.8"/><path d="M4.5 5.5v13c0 1.6 3.4 2.8 7.5 2.8s7.5-1.2 7.5-2.8v-13"/><path d="M4.5 12c0 1.6 3.4 2.8 7.5 2.8s7.5-1.2 7.5-2.8"/>',
    "stop": f'<rect x="6.5" y="6.5" width="11" height="11" rx="2.6" {pt._SOLID}/>',
    "minus": '<path d="M5.5 12h13"/>',
    "file": '<path d="M13.8 3.5H7.5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8.2z"/><path d="M13.8 3.5v4.7h4.7"/>',
    "new": '<path d="M13.8 3.5H7.5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8.2z"/><path d="M13.8 3.5v4.7h4.7M12 11.5v6M9 14.5h6"/>',
    "check": '<path d="m5.5 12.5 4.2 4.2 8.8-9.2" stroke-width="3"/>',
    "trash": '<path d="M4.5 7h15M10 11v6M14 11v6M6.5 7l1 12.5a1.5 1.5 0 0 0 1.5 1.4h6a1.5 1.5 0 0 0 1.5-1.4l1-12.5M9.5 7V4.5h5V7"/>',
    "tag": '<path d="M3.5 12.2V4.8a1.3 1.3 0 0 1 1.3-1.3h7.4l8.3 8.3a1.3 1.3 0 0 1 0 1.8l-7.4 7.4a1.3 1.3 0 0 1-1.8 0z"/><circle cx="8" cy="8" r="1.4" fill="currentColor"/>',
})

icon_pixmap = pt.icon_pixmap
ICON_SIZE = QSize(18, 18)


def app_font() -> QFont:
    return pt.ui_font()


def icon(name: str, colour: str = TEXT, size: int = 18) -> QIcon:
    ic = QIcon()
    ic.addPixmap(icon_pixmap(name, colour, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(icon_pixmap(name, colour, size), QIcon.Normal, QIcon.On)
    ic.addPixmap(icon_pixmap(name, FAINT, size), QIcon.Disabled, QIcon.Off)
    return ic


def nav_icon(name: str) -> QIcon:
    ic = QIcon()
    ic.addPixmap(icon_pixmap(name, MUTED, 22), QIcon.Normal, QIcon.Off)
    ic.addPixmap(icon_pixmap(name, "#03202c", 22), QIcon.Normal, QIcon.On)
    ic.addPixmap(icon_pixmap(name, "#03202c", 22), QIcon.Active, QIcon.On)
    ic.addPixmap(icon_pixmap(name, TEXT, 22), QIcon.Active, QIcon.Off)
    return ic


def register_check_resource() -> str:
    """The checkbox stylesheet refers to ``:/check``; this writes the tick image and returns its path."""
    path = os.path.join(tempfile.gettempdir(), "muqdj_check_y2k.png")
    icon_pixmap("check", "#03202c", 14, 1.0).save(path)
    return path


def colour(hex_: str, alpha: int = 255) -> QColor:
    c = QColor(hex_)
    c.setAlpha(alpha)
    return c


FIELD = (f"background: {BG}; border: 1px solid {EDGE}; border-bottom-color: #3d4756; border-radius: 13px; "
         f"padding: 6px 12px; color: {TEXT};")

STYLESHEET = pt.STYLESHEET + f"""
#PageTitle {{ font-family: "Michroma"; font-size: 21px; letter-spacing: 1px; }}
#PageSub {{ color: {MUTED}; }}
#Card {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(40,48,60,170), stop:1 rgba(14,17,22,200));
    border: 1px solid {EDGE}; border-top-color: #48525f; border-radius: 18px; }}
#CardTitle {{ font-family: "Michroma"; font-size: 10px; letter-spacing: 1.5px; color: {AQUA}; }}
#CardHint {{ color: {FAINT}; font-size: 11px; }}
#Muted {{ color: {MUTED}; }}
#Big {{ font-family: "Michroma"; font-size: 15px; letter-spacing: 1px; }}
#Hero {{ font-family: "Michroma"; font-size: 18px; letter-spacing: 1px; }}
#StatValue {{ font-family: "Michroma"; font-size: 17px; letter-spacing: 0.5px; color: {TEXT}; }}
#StatLabel {{ color: {AQUA}; font-family: "Michroma"; font-size: 8px; letter-spacing: 2px; }}
#Pill {{ border-radius: 9px; padding: 3px 10px; font-family: "Michroma"; font-size: 8px; letter-spacing: 1px; }}

QPushButton {{ background: {CHROME}; border: 1px solid #3a4350; border-top-color: #7a8696; border-radius: 15px;
    padding: 7px 16px; min-height: 16px; font-family: "Michroma"; font-size: 9px; letter-spacing: 0.5px; color: {TEXT}; }}
QPushButton:hover {{ background: {CHROME_HOVER}; }}
QPushButton:pressed {{ background: #1a1f26; }}
QPushButton:disabled {{ color: {FAINT}; background: #151a20; border-color: #262d36; }}
QPushButton:checked {{ background: {AQUA_GLOSS}; color: #03202c; border-color: #8fe9ff; }}
QPushButton#Primary {{ background: {AQUA_GLOSS}; border: 1px solid #8fe9ff; border-top-color: #e6fbff; color: #03202c; padding: 8px 20px; }}
QPushButton#Primary:hover {{ background: {GLOSS.format(a="#c2f6ff", b="#4fcaf5", c="#1395d0", d="#3cc4f3")}; }}
QPushButton#Primary:disabled {{ background: #151a20; color: {FAINT}; border-color: #262d36; }}
QPushButton#Danger {{ color: {DANGER}; }}
QPushButton#Danger:disabled {{ color: {FAINT}; }}
QPushButton#Chip {{ border-radius: 12px; padding: 4px 12px; min-height: 14px; font-family: "Exo 2"; font-size: 12px; letter-spacing: 0; color: {MUTED}; }}
QPushButton#Chip:hover {{ color: {TEXT}; border-color: {AQUA}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ {FIELD} }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {AQUA}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {FAINT}; border-color: #1c222a; }}
QLineEdit#SearchBig {{ font-size: 16px; padding: 11px 18px; border-radius: 21px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: #1b2129; border: 1px solid {EDGE_LIGHT}; padding: 4px;
    selection-background-color: {AQUA_DEEP}; outline: none; }}
QPlainTextEdit#Log {{ font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; font-size: 11px; color: {MUTED};
    background: {BG}; border: 1px solid {EDGE}; border-radius: 14px; padding: 8px 10px; }}
#Card QListWidget {{ background: {BG}; border: 1px solid {EDGE}; border-radius: 14px; padding: 4px; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 8px; border: 1px solid #4a5462; background: {BG}; }}
QCheckBox::indicator:checked {{ background: {AQUA_GLOSS}; border-color: #8fe9ff; image: url(:/check); }}

QProgressBar {{ background: #05070a; border: 1px solid #2a323d; border-radius: 5px; height: 10px; color: transparent; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {IRIS_A}, stop:1 {IRIS_B}); }}
"""

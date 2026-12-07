"""The encoder wears the player's Y2K liquid-metal look: same palette, fonts, icons
and chrome, plus rules for the encoder's forms, cards, pills and progress bars."""

from __future__ import annotations

import os
import tempfile

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QFont, QIcon

from ..player_app import theme as pt
from ..player_app.theme import (
    AQUA,
    AQUA_DEEP,
    AQUA_GLOSS,
    CHROME,
    CHROME_HOVER,
    EDGE,
    EDGE_LIGHT,
    FAINT,
    GLOSS,
    IRIS_A,
    IRIS_B,
    MUTED,
    TEXT,
    Y2KStyle,
    body_font,
    display_font,
    load_fonts,
)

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
    "refresh": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3L19.5 9"/><path d="M19.5 4.5V9h-4.5"/>',
    "copy": '<rect x="9" y="9" width="10.5" height="10.5" rx="2"/><path d="M6.5 15H5.8A1.8 1.8 0 0 1 4 13.2V5.8A1.8 1.8 0 0 1 5.8 4h7.4A1.8 1.8 0 0 1 15 5.8v.7"/>',
    "save": '<path d="M5 4.5h11l3.5 3.5v11.5a1.5 1.5 0 0 1-1.5 1.5H5.5A1.5 1.5 0 0 1 4 19.5V6a1.5 1.5 0 0 1 1-1.5z"/><path d="M8 4.5v5h7v-5M7.5 21v-6.5h9V21"/>',
    "download": '<path d="M12 4.5v11M7.5 11.5 12 16l4.5-4.5M4.5 19.5h15"/>',
    "power": '<path d="M12 4v7.5"/><path d="M7.3 6.8a7.5 7.5 0 1 0 9.4 0"/>',
    "shield": '<path d="M12 3.5 5 6.5v5.3c0 4.3 3 7.5 7 8.7 4-1.2 7-4.4 7-8.7V6.5z"/><path d="m9 12.2 2.1 2.1 4.1-4.3"/>',
    "link": '<path d="M10.2 13.8a4.2 4.2 0 0 1 0-5.9l2.4-2.4a4.2 4.2 0 0 1 5.9 5.9l-1.2 1.2"/><path d="M13.8 10.2a4.2 4.2 0 0 1 0 5.9l-2.4 2.4a4.2 4.2 0 0 1-5.9-5.9l1.2-1.2"/>',
    "warning": '<path d="M12 4 3.5 19h17z"/><path d="M12 10v4.2"/><circle cx="12" cy="16.8" r=".8" fill="currentColor"/>',
    "clock": '<circle cx="12" cy="12" r="8"/><path d="M12 7.5v4.8l3.2 2"/>',
    "scan": '<path d="M4.5 8.5V6a1.5 1.5 0 0 1 1.5-1.5h2.5M15.5 4.5H18A1.5 1.5 0 0 1 19.5 6v2.5M19.5 15.5V18a1.5 1.5 0 0 1-1.5 1.5h-2.5M8.5 19.5H6A1.5 1.5 0 0 1 4.5 18v-2.5M4.5 12h15"/>',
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
    ic.addPixmap(icon_pixmap(name, FAINT, size), QIcon.Disabled, QIcon.On)
    return ic


def nav_icon(name: str) -> QIcon:
    ic = QIcon()
    ic.addPixmap(icon_pixmap(name, MUTED, 26), QIcon.Normal, QIcon.Off)
    ic.addPixmap(icon_pixmap(name, "#03202c", 26), QIcon.Normal, QIcon.On)
    ic.addPixmap(icon_pixmap(name, "#03202c", 26), QIcon.Active, QIcon.On)
    ic.addPixmap(icon_pixmap(name, TEXT, 26), QIcon.Active, QIcon.Off)
    return ic


def register_check_resource() -> str:
    """Write the checkbox tick image to temp dir and return a forward-slash path."""
    path = os.path.join(tempfile.gettempdir(), "muqdj_check_y2k.png")
    icon_pixmap("check", "#03202c", 14, 1.0).save(path)
    return path.replace("\\", "/")


def colour(hex_: str, alpha: int = 255) -> QColor:
    c = QColor(hex_)
    c.setAlpha(alpha)
    return c


FIELD = (
    f"background: {BG}; border: 1px solid {EDGE}; border-bottom-color: #3d4756; border-radius: 13px; "
    f"padding: 6px 12px; color: {TEXT};"
)

STYLESHEET = pt.STYLESHEET + f"""
QLabel#BrandSub {{ font-family: "Michroma"; font-size: 7px; letter-spacing: 0.7px; color: {AQUA}; }}
#PageTitle {{ font-family: "Michroma"; font-size: 21px; letter-spacing: 1px; }}
#PageSub {{ color: {MUTED}; }}
#Card {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(40,48,60,170), stop:1 rgba(14,17,22,200));
    border: 1px solid {EDGE}; border-top-color: #48525f; border-radius: 18px; }}
#Card[dropActive="true"] {{ border: 1px solid {AQUA}; border-top-color: #a6f0ff; }}
#CardTitle {{ font-family: "Michroma"; font-size: 10px; letter-spacing: 1.5px; color: {AQUA}; }}
#CardHint {{ color: {FAINT}; font-size: 11px; }}
#Muted {{ color: {MUTED}; }}
#Big {{ font-family: "Michroma"; font-size: 15px; letter-spacing: 1px; }}
#Hero {{ font-family: "Michroma"; font-size: 18px; letter-spacing: 1px; }}
#StatValue {{ font-family: "Michroma"; font-size: 17px; letter-spacing: 0.5px; color: {TEXT}; }}
#StatLabel {{ color: {AQUA}; font-family: "Michroma"; font-size: 8px; letter-spacing: 2px; }}

#Pill {{ border-radius: 9px; padding: 3px 10px; font-family: "Michroma"; font-size: 8px; letter-spacing: 1px;
    color: {MUTED}; background: rgba(132,146,163,30); border: 1px solid rgba(132,146,163,90); }}
#Pill[tone="muted"] {{ color: {MUTED}; background: rgba(132,146,163,30); border: 1px solid rgba(132,146,163,90); }}
#Pill[tone="ok"] {{ color: {ACCENT_2}; background: rgba(95,240,184,30); border: 1px solid rgba(95,240,184,90); }}
#Pill[tone="busy"] {{ color: {WARN}; background: rgba(245,183,84,30); border: 1px solid rgba(245,183,84,90); }}
#Pill[tone="bad"] {{ color: {DANGER}; background: rgba(255,107,129,30); border: 1px solid rgba(255,107,129,90); }}
#Pill[tone="accent"] {{ color: {ACCENT}; background: rgba(79,216,255,30); border: 1px solid rgba(79,216,255,90); }}

#PreviewBar {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2a313b, stop:0.08 #1a1f27, stop:1 #0c0f13);
    border-top: 1px solid #4a5462; }}
QToolButton#PreviewBtn {{ background: {CHROME}; border: 1px solid #3a4350; border-top-color: #7a8696;
    border-radius: 17px; padding: 0; color: {TEXT}; }}
QToolButton#PreviewBtn:hover {{ background: {CHROME_HOVER}; }}
QToolButton#PreviewBtn:pressed {{ background: #1a1f26; }}
QToolButton#PreviewBtn:disabled {{ background: #151a20; border-color: #262d36; }}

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
QPushButton#CompactBtn {{ padding: 5px 12px; min-height: 14px; font-size: 8px; border-radius: 12px; }}

QPushButton#SegL {{ border-radius: 0; border-top-left-radius: 13px; border-bottom-left-radius: 13px; padding: 5px 12px; font-size: 8px; }}
QPushButton#SegM {{ border-radius: 0; border-left: none; padding: 5px 12px; font-size: 8px; }}
QPushButton#SegR {{ border-radius: 0; border-left: none; border-top-right-radius: 13px; border-bottom-right-radius: 13px; padding: 5px 12px; font-size: 8px; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ {FIELD} }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {AQUA}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {FAINT}; border-color: #1c222a; }}
QLineEdit#SearchBig {{ font-size: 16px; padding: 11px 18px; border-radius: 21px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right;
    width: 18px; border-left: 1px solid {EDGE}; border-top-right-radius: 12px; background: rgba(255,255,255,10); }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right;
    width: 18px; border-left: 1px solid {EDGE}; border-bottom-right-radius: 12px; background: rgba(255,255,255,6); }}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: rgba(79,216,255,35); }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-bottom: 4px solid {MUTED}; background: transparent; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-top: 4px solid {MUTED}; background: transparent; }}
QComboBox {{ padding-right: 26px; }}
QComboBox::drop-down {{ subcontrol-origin: border; subcontrol-position: top right; width: 24px;
    border-left: 1px solid {EDGE}; border-top-right-radius: 12px; border-bottom-right-radius: 12px;
    background: rgba(255,255,255,8); }}
QComboBox::drop-down:hover {{ background: rgba(79,216,255,30); }}
QComboBox::down-arrow {{ width: 8px; height: 8px; image: none; border-right: 2px solid {MUTED};
    border-bottom: 2px solid {MUTED}; margin-top: -3px; }}
QComboBox QAbstractItemView {{ background: #1b2129; border: 1px solid {EDGE_LIGHT}; border-radius: 10px; padding: 4px;
    selection-background-color: {AQUA_DEEP}; selection-color: white; outline: none; }}
QPlainTextEdit#Log {{ font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; font-size: 11px; color: {MUTED};
    background: {BG}; border: 1px solid {EDGE}; border-radius: 14px; padding: 8px 10px; }}
#Card QListWidget {{ background: {BG}; border: 1px solid {EDGE}; border-radius: 14px; padding: 4px; }}
#Card QListWidget[dropActive="true"] {{ border: 1px solid {AQUA}; background: rgba(79,216,255,14); }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 8px; border: 1px solid #4a5462; background: {BG}; }}
QCheckBox::indicator:checked {{ background: {AQUA_GLOSS}; border-color: #8fe9ff; image: url(":/check"); }}

QProgressBar {{ background: #05070a; border: 1px solid #2a323d; border-radius: 5px; height: 10px; color: transparent; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {IRIS_A}, stop:1 {IRIS_B}); }}
"""

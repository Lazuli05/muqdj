"""Tagger extras on top of the player's theme: a few more icons, LED-style
check boxes, an iridescent progress bar, top embedded header bar, and the toast."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QLabel

from ..player_app import theme
from ..player_app.widgets import BlobButton

ICONS = {
    "tag": '<path d="M3.8 12.6V5.2c0-.8.6-1.4 1.4-1.4h7.4c.4 0 .7.1 1 .4l6.6 6.6c.5.5.5 1.4 0 2l-7.4 7.4c-.5.5-1.4.5-2 0l-6.6-6.6c-.3-.3-.4-.6-.4-1z"/><circle cx="8.4" cy="8.4" r="1.7"/>',
    "undo": '<path d="M8.5 5.5 4.5 9.5l4 4"/><path d="M4.5 9.5h9.5a5.5 5.5 0 0 1 0 11h-3"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "skip": '<circle cx="12" cy="12" r="8.5"/><path d="m6 18 12-12"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>',
    "files": '<path d="M7 3.5h7l4.5 4.5v11A1.5 1.5 0 0 1 17 20.5H7A1.5 1.5 0 0 1 5.5 19V5A1.5 1.5 0 0 1 7 3.5z"/><path d="M14 3.5V8h4.5"/><path d="M10.5 17v-5.5l4-.8V16"/><circle cx="9.3" cy="17" r="1.2"/><circle cx="13.3" cy="16" r="1.2"/>',
    "stop": f'<rect x="6.5" y="6.5" width="11" height="11" rx="2.5" {theme._SOLID}/>',
    "trash": '<path d="M5 7h14M9.5 7V5h5v2M7 7l.8 12c0 .8.7 1.5 1.5 1.5h5.4c.8 0 1.5-.7 1.5-1.5L17 7"/>',
    "clear": '<path d="m7 7 10 10M17 7 7 17"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0 2 5.3"/><path d="M20 4v7h-7"/>',
    "image": '<rect x="3.5" y="4.5" width="17" height="15" rx="2.2"/><circle cx="8.5" cy="9.5" r="1.6"/><path d="m20.5 15.5-4.8-4.8-6.2 6.2"/><path d="m11.5 15-2.5-2.5-5.5 5.5"/>',
    "edit": '<path d="M15.5 5.5 18.5 8.5 8 19H5v-3L15.5 5.5z"/><path d="m13.5 7.5 3 3"/>',
    "open": '<path d="M14 4.5h5.5V10"/><path d="M10 14 19.5 4.5"/><path d="M19.5 13.5v4a2 2 0 0 1-2 2h-11a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2h4"/>',
}
for _k, _v in ICONS.items():
    theme._ICONS.setdefault(_k, _v)

def build_extra() -> str:
    """Build Tagger-specific QSS dynamically from the currently active player theme."""
    t = theme.active_theme()
    led = f"background: {t.chrome_css}; border: 1px solid {t.edge}; border-top-color: {t.edge_light}; border-radius: 8px;"
    led_on = f"background: {t.aqua_gloss_css}; border: 1px solid {t.btn_on_border}; border-radius: 8px;"
    log_bg = "rgba(255,255,255,215)" if t.is_light else "rgba(4,8,11,238)"
    drop_bg = t.glass_bg
    drop_bd = t.edge if t.is_light else "#3d4756"
    lcd_bg = "rgba(255,255,255,200)" if t.is_light else theme.LCD_BG
    lcd_fg = t.accent_deep if t.is_light else theme.LCD_ON
    lcd_bd = t.edge if t.is_light else "#12404d"
    p_bg = "rgba(0,0,0,35)" if t.is_light else "#05070a"
    return f"""
QCheckBox, QRadioButton {{ spacing: 10px; color: {t.text}; font-weight: 600; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {t.faint}; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; {led} }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ {led_on} }}
QTableView::indicator {{ width: 13px; height: 13px; {led} border-radius: 7px; }}
QTableView::indicator:checked {{ {led_on} border-radius: 7px; }}
QProgressBar {{ background: {p_bg}; border: 1px solid {t.edge}; border-radius: 6px; height: 10px; color: transparent; }}
QProgressBar::chunk {{ border-radius: 5px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_deep}, stop:1 {t.accent}); }}
QPlainTextEdit#Log {{ background: {log_bg}; border: 1px solid {t.edge}; border-radius: 14px; padding: 8px;
    color: {t.muted}; font-family: Consolas, monospace; font-size: 11px; }}
QPlainTextEdit#LyricsView, QPlainTextEdit#DetailsView {{
    background: {log_bg}; border: 1px solid {t.edge}; border-radius: 10px; padding: 6px 8px;
    color: {t.text}; font-size: 11px; }}
QTableWidget QLineEdit {{ border-radius: 6px; padding: 2px 6px; }}
#TaggerHeader {{ background: {t.minibar_bg}; border-bottom: 1px solid {t.edge}; }}
#Drop {{ background: {drop_bg}; border: 2px dashed {drop_bd}; border-radius: 24px; }}
#Drop[active="true"] {{ border-color: {t.accent}; background: {t.table_sel}; }}
#Lcd {{ background: {lcd_bg}; border: 1px solid {lcd_bd}; border-radius: 12px; padding: 7px 14px;
    color: {lcd_fg}; font-size: 11px; font-weight: 600; }}
#Big {{ font-size: 17px; font-weight: 600; color: {t.text}; }}
#CoverCap {{ color: {t.muted}; font-size: 10px; }}
#Warn {{ color: {"#b86e00" if t.is_light else "#ffcf6e"}; }}
#Bad {{ color: {"#c82346" if t.is_light else "#ff7a8a"}; }}
#Good {{ color: {"#0e8a4d" if t.is_light else "#7dffb8"}; }}
QPushButton#FilterPill {{ background: {t.chip_bg}; border: 1px solid {t.edge}; border-radius: 13px;
    min-height: 26px; max-height: 26px; padding: 0 12px; font-size: 11px; font-weight: 600; color: {t.muted}; }}
QPushButton#FilterPill:hover {{ color: {t.text}; border-color: {t.accent}; }}
QPushButton#FilterPill:checked {{ background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-color: {t.btn_on_border}; font-weight: 700; }}
QPushButton#MiniAct {{ background: {t.chrome_css}; border: 1px solid {t.edge}; border-top-color: {t.edge_light}; border-radius: 13px;
    min-height: 26px; max-height: 26px; padding: 0 12px; font-size: 11px; font-weight: 600; color: {t.text}; }}
QPushButton#MiniAct:hover {{ background: {t.chrome_hover_css}; }}
QPushButton#MiniAct:disabled {{ color: {t.faint}; }}
QDialog {{ background: {t.panel}; color: {t.text}; }}
"""


EXTRA = build_extra()
STYLESHEET = theme.STYLESHEET + EXTRA

GOOD, WARN, BAD, NEW = "#7dffb8", "#ffcf6e", "#ff7a8a", theme.AQUA


class Blob(BlobButton):
    """The player's BlobButton, dimmed while disabled."""

    def changeEvent(self, e):
        if e.type() == QEvent.EnabledChange:
            if self.isEnabled():
                self.setGraphicsEffect(None)
            else:
                fx = QGraphicsOpacityEffect(self)
                fx.setOpacity(0.35)
                self.setGraphicsEffect(fx)
        super().changeEvent(e)


def glass(name: str = "Glass") -> QFrame:
    f = QFrame()
    f.setObjectName(name)
    return f


class Toast(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setStyleSheet(f"background: {theme.AQUA_GLOSS}; color: #03202c; border: 1px solid #8fe9ff;"
                           "border-radius: 16px; padding: 8px 20px; font-weight: 800; letter-spacing: 0.5px;")
        self.setGraphicsEffect(QGraphicsOpacityEffect(self))
        self.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def show_text(self, text: str):
        self.setText(text)
        self.adjustSize()
        p = self.parentWidget()
        if p is not None:
            self.move(max(8, (p.width() - self.width()) // 2), max(8, p.height() - self.height() - 72))
        self.raise_()
        self.show()
        self.timer.start(3200)

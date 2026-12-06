"""Tagger extras on top of the player's theme: a few more icons, LED-style
check boxes, an iridescent progress bar and the toast."""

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
}
for _k, _v in ICONS.items():
    theme._ICONS.setdefault(_k, _v)

LED = (f"background: {theme.CHROME}; border: 1px solid #3a4350; border-top-color: #7a8696; border-radius: 8px;")
LED_ON = (f"background: qradialgradient(cx:0.4, cy:0.35, radius:0.7, fx:0.4, fy:0.3, stop:0 #e6fbff, stop:0.45 "
          f"{theme.AQUA}, stop:1 {theme.AQUA_DEEP}); border: 1px solid #8fe9ff; border-radius: 8px;")

EXTRA = f"""
QCheckBox {{ spacing: 10px; color: {theme.TEXT}; }}
QCheckBox:disabled {{ color: #7c899a; }}
QCheckBox::indicator {{ width: 15px; height: 15px; {LED} }}
QCheckBox::indicator:checked {{ {LED_ON} }}
QTableView::indicator {{ width: 13px; height: 13px; {LED} border-radius: 7px; }}
QTableView::indicator:checked {{ {LED_ON} border-radius: 7px; }}
QProgressBar {{ background: #05070a; border: 1px solid #2a323d; border-radius: 6px; height: 10px; color: transparent; }}
QProgressBar::chunk {{ border-radius: 5px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {theme.IRIS_A},
    stop:1 {theme.IRIS_B}); }}
QPlainTextEdit#Log {{ background: rgba(4,8,11,235); border: 1px solid {theme.EDGE}; border-radius: 14px; padding: 8px;
    color: {theme.MUTED}; font-family: Consolas, monospace; font-size: 11px; }}
QTableWidget QLineEdit {{ border-radius: 6px; padding: 2px 6px; }}
#Drop {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(40,48,60,150), stop:1 rgba(14,17,22,190));
    border: 2px dashed #3d4756; border-radius: 26px; }}
#Drop[active="true"] {{ border-color: {theme.AQUA}; background: rgba(79,216,255,26); }}
#Lcd {{ background: {theme.LCD_BG}; border: 1px solid #12404d; border-radius: 12px; padding: 7px 14px;
    color: {theme.LCD_ON}; font-family: "Michroma"; font-size: 10px; letter-spacing: 1px; }}
#Big {{ font-family: "Michroma"; font-size: 15px; letter-spacing: 2px; color: {theme.TEXT}; }}
#Warn {{ color: #ffcf6e; }}
#Bad {{ color: #ff7a8a; }}
#Good {{ color: #7dffb8; }}
"""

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
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 70)
        self.raise_()
        self.show()
        self.timer.start(3200)

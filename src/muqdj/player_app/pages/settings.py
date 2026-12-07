"""Unified Settings page: Themes & Light/Dark mode, Music Library, Audio & Playback, and AI DJ."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ...core.dj import DJ_PRESETS, DJSettings
from .. import theme
from ..state import PlayerState
from ..widgets import label


class ThemeCard(QFrame):
    """Clickable theme preview card with a 3-swatch material chip."""

    picked = Signal(str)

    def __init__(self, spec: theme.ThemeSpec):
        super().__init__()
        self.theme_id = spec.id
        self.spec = spec
        self._selected = False
        self._hovered = False
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(86)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)

        self.swatch = _SwatchChip(spec.swatch, spec.glossy)
        lay.addWidget(self.swatch, 0, Qt.AlignVCenter)

        col = QVBoxLayout()
        col.setSpacing(2)
        self.name_lbl = QLabel(spec.name)
        self.name_lbl.setFont(theme.body_font(13, QFont.DemiBold))
        self.desc_lbl = QLabel(spec.tagline)
        self.desc_lbl.setFont(theme.body_font(11))
        self.desc_lbl.setWordWrap(True)
        col.addWidget(self.name_lbl)
        col.addWidget(self.desc_lbl)
        lay.addLayout(col, 1)

        self.badge = QLabel("Active")
        self.badge.setFont(theme.body_font(10, QFont.DemiBold))
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setFixedSize(54, 22)
        lay.addWidget(self.badge, 0, Qt.AlignVCenter)
        self.refresh_style(False)

    def refresh_style(self, selected: bool):
        self._selected = selected
        t = theme.active_theme()
        self.badge.setVisible(selected)
        self.name_lbl.setFont(theme.body_font(13, QFont.DemiBold))
        self.desc_lbl.setFont(theme.body_font(11))
        self.name_lbl.setStyleSheet(f"color: {t.text}; background: transparent;")
        self.desc_lbl.setStyleSheet(f"color: {t.muted}; background: transparent;")
        self.badge.setStyleSheet(
            f"background: {t.aqua_gloss_css}; color: {t.accent_fg}; border-radius: 11px;"
        )
        bd = t.accent if selected else (t.edge_light if self._hovered else t.edge)
        bg = t.list_hover if self._hovered else t.glass_bg
        bw = "2px" if selected else "1px"
        rad = 10 if not t.glossy else 16
        self.setStyleSheet(f"ThemeCard {{ background: {bg}; border: {bw} solid {bd}; border-radius: {rad}px; }}")

    def enterEvent(self, e):
        self._hovered = True
        self.refresh_style(self._selected)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hovered = False
        self.refresh_style(self._selected)
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.picked.emit(self.theme_id)
            e.accept()
            return
        super().mouseReleaseEvent(e)


class _SwatchChip(QWidget):
    def __init__(self, cols: tuple[str, str, str], glossy: bool):
        super().__init__()
        self._cols = cols
        self._glossy = glossy
        self.setFixedSize(44, 44)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, 42, 42)
        path = QPainterPath()
        path.addRoundedRect(r, 12 if self._glossy else 8, 12 if self._glossy else 8)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0.0, QColor(self._cols[0]))
        g.setColorAt(0.55, QColor(self._cols[1]))
        g.setColorAt(1.0, QColor(self._cols[2]))
        p.fillPath(path, g)
        if self._glossy:
            shine = QPainterPath()
            shine.addRoundedRect(QRectF(4, 3, 36, 17), 8, 8)
            sg = QLinearGradient(0, 3, 0, 20)
            sg.setColorAt(0.0, QColor(255, 255, 255, 145))
            sg.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillPath(shine, sg)
        p.setPen(QPen(QColor(255, 255, 255, 110), 1.2))
        p.drawPath(path)


class SettingsPage(QWidget):
    """One unified settings hub for themes, library, audio playback, and (in DJ build) AI DJ."""

    theme_requested = Signal(str, object)  # (theme_id, mode_or_none)
    open_db_requested = Signal()
    open_folder_requested = Signal()
    reload_requested = Signal()
    miniplayer_requested = Signal()
    visualizer_changed = Signal(str)

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        body = QWidget()
        scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(34, 24, 34, 28)
        root.setSpacing(18)

        root.addWidget(label("Settings", "Title"))
        root.addWidget(label("Themes, music library, audio playback, and player controls in one place.", "Sub"))

        # --- 1. THEME & APPEARANCE ---
        t_card = QFrame()
        t_card.setObjectName("Glass")
        tl = QVBoxLayout(t_card)
        tl.setContentsMargins(22, 18, 22, 18)
        tl.setSpacing(12)
        tl.addWidget(label("THEME & APPEARANCE", "Section"))

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        self.theme_cards: dict[str, ThemeCard] = {}
        n_themes = len(theme.THEMES)
        for idx, (tid, spec) in enumerate(theme.THEMES.items()):
            card = ThemeCard(spec)
            card.picked.connect(lambda k=tid: self.theme_requested.emit(k, None))
            self.theme_cards[tid] = card
            span = 2 if idx == n_themes - 1 and n_themes % 2 else 1
            grid.addWidget(card, idx // 2, idx % 2, 1, span)
        tl.addLayout(grid)

        # Conditional Light / Dark variant toggle (for Liquid Metal background & Apple Light/Dark)
        self.mode_bar = QWidget()
        ml = QHBoxLayout(self.mode_bar)
        ml.setContentsMargins(0, 4, 0, 0)
        ml.setSpacing(10)
        self.mode_label = label("Theme Mode", "Sub")
        ml.addWidget(self.mode_label)
        ml.addStretch(1)
        self.mode_group = QButtonGroup(self)
        self.mode_light_btn = QPushButton("Light")
        self.mode_dark_btn = QPushButton("Dark")
        mseg = QHBoxLayout()
        mseg.setContentsMargins(0, 0, 0, 0)
        mseg.setSpacing(0)
        for idx, (b, pos_tag, mode_val) in enumerate((
            (self.mode_light_btn, "first", "light"),
            (self.mode_dark_btn, "last", "dark"),
        )):
            b.setObjectName("Seg")
            b.setProperty("segPos", pos_tag)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, mv=mode_val: self.theme_requested.emit(theme.current_theme(), mv))
            self.mode_group.addButton(b, idx)
            mseg.addWidget(b)
        ml.addLayout(mseg)
        tl.addWidget(self.mode_bar)
        root.addWidget(t_card)

        # --- 2. MUSIC LIBRARY ---
        l_card = QFrame()
        l_card.setObjectName("Glass")
        ll = QVBoxLayout(l_card)
        ll.setContentsMargins(22, 18, 22, 18)
        ll.setSpacing(10)
        ll.addWidget(label("MUSIC LIBRARY", "Section"))
        self.lib_status = label("No library loaded", "Sub", wrap=True)
        ll.addWidget(self.lib_status)

        lrow = QHBoxLayout()
        lrow.setSpacing(10)
        self.open_folder_btn = QPushButton("Open Music Folder…")
        self.open_folder_btn.setObjectName("PillAqua" if not state.dj_enabled else "Pill")
        self.open_folder_btn.setCursor(Qt.PointingHandCursor)
        self.open_folder_btn.clicked.connect(self.open_folder_requested.emit)
        lrow.addWidget(self.open_folder_btn)

        if state.dj_enabled:
            self.open_db_btn = QPushButton("Open Database (.db)…")
            self.open_db_btn.setObjectName("PillAqua")
            self.open_db_btn.setCursor(Qt.PointingHandCursor)
            self.open_db_btn.clicked.connect(self.open_db_requested.emit)
            lrow.addWidget(self.open_db_btn)

        self.reload_btn = QPushButton("Reload Library")
        self.reload_btn.setObjectName("Pill")
        self.reload_btn.setCursor(Qt.PointingHandCursor)
        self.reload_btn.clicked.connect(self.reload_requested.emit)
        lrow.addWidget(self.reload_btn)

        self.mini_btn = QPushButton("Popup Mini-Player")
        self.mini_btn.setObjectName("Pill")
        self.mini_btn.setCursor(Qt.PointingHandCursor)
        self.mini_btn.clicked.connect(self.miniplayer_requested.emit)
        lrow.addWidget(self.mini_btn)
        lrow.addStretch(1)
        ll.addLayout(lrow)
        root.addWidget(l_card)

        # --- 3. AUDIO & PLAYBACK ---
        a_card = QFrame()
        a_card.setObjectName("Glass")
        al = QVBoxLayout(a_card)
        al.setContentsMargins(22, 18, 22, 18)
        al.setSpacing(12)
        al.addWidget(label("AUDIO & PLAYBACK", "Section"))

        xf_row = QHBoxLayout()
        xf_row.setSpacing(12)
        xf_row.addWidget(label("Crossfade between songs"))
        xf_row.addStretch(1)
        self.xf_slider = QSlider(Qt.Horizontal)
        self.xf_slider.setRange(0, 16)
        self.xf_slider.setFixedWidth(220)
        self.xf_slider.setCursor(Qt.PointingHandCursor)
        self.xf_slider.valueChanged.connect(self._on_xf)
        xf_row.addWidget(self.xf_slider)
        self.xf_val = label("3.0s", "Sub")
        self.xf_val.setFixedWidth(40)
        self.xf_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        xf_row.addWidget(self.xf_val)
        al.addLayout(xf_row)

        rg_row = QHBoxLayout()
        rg_row.addWidget(label("ReplayGain loudness normalization"))
        rg_row.addStretch(1)
        self.rg_btn = QPushButton("On")
        self.rg_btn.setObjectName("MiniChip")
        self.rg_btn.setCheckable(True)
        self.rg_btn.setCursor(Qt.PointingHandCursor)
        self.rg_btn.toggled.connect(self._on_rg)
        rg_row.addWidget(self.rg_btn)
        al.addLayout(rg_row)

        vis_row = QHBoxLayout()
        vis_row.addWidget(label("Visualizer style"))
        vis_row.addStretch(1)
        self.vis_group = QButtonGroup(self)
        self._vis_btns: dict[str, QPushButton] = {}
        vseg = QHBoxLayout()
        vseg.setContentsMargins(0, 0, 0, 0)
        vseg.setSpacing(0)
        for idx, (key, title, pos_tag) in enumerate((
            ("led", "LED", "first"),
            ("bars", "Bars", "mid"),
            ("line", "Trail", "last"),
        )):
            b = QPushButton(title)
            b.setObjectName("Seg")
            b.setProperty("segPos", pos_tag)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.visualizer_changed.emit(k))
            self.vis_group.addButton(b, idx)
            self._vis_btns[key] = b
            vseg.addWidget(b)
        vis_row.addLayout(vseg)
        al.addLayout(vis_row)
        root.addWidget(a_card)

        # --- 4. AI DJ ENGINE (DJ build only!) ---
        self._dj_sliders: dict[str, QSlider] = {}
        self._dj_vals: dict[str, QLabel] = {}
        self._dj_presets: dict[str, QPushButton] = {}
        if state.dj_enabled:
            d_card = QFrame()
            d_card.setObjectName("Glass")
            dl = QVBoxLayout(d_card)
            dl.setContentsMargins(22, 18, 22, 18)
            dl.setSpacing(12)
            dhead = QHBoxLayout()
            dhead.addWidget(label("AI DJ ENGINE", "Section"))
            dhead.addStretch(1)
            dreset = QPushButton("Reset Defaults")
            dreset.setObjectName("MiniChip")
            dreset.setCursor(Qt.PointingHandCursor)
            dreset.clicked.connect(self._reset_dj)
            dhead.addWidget(dreset)
            dl.addLayout(dhead)

            prow = QHBoxLayout()
            prow.setSpacing(6)
            for pname in DJ_PRESETS:
                pb = QPushButton(pname)
                pb.setObjectName("MiniChip")
                pb.setCheckable(True)
                pb.setCursor(Qt.PointingHandCursor)
                pb.clicked.connect(lambda _=False, n=pname: self._apply_dj_preset(n))
                self._dj_presets[pname] = pb
                prow.addWidget(pb)
            prow.addStretch(1)
            dl.addLayout(prow)

            knob_grid = QGridLayout()
            knob_grid.setContentsMargins(0, 4, 0, 0)
            knob_grid.setHorizontalSpacing(36)
            knob_grid.setVerticalSpacing(14)
            knobs = (
                ("variety", "Variety", "Safe picks", "Adventurous"),
                ("drift", "Drift", "Stay near seed", "Wander off"),
                ("seamless", "Seamless Transitions", "Any order", "Smooth blends"),
                ("artist_mix", "Artist Mix", "Same artists OK", "Always switch"),
            )
            for idx, (key, title, lo, hi) in enumerate(knobs):
                cell = QWidget()
                cell.setMaximumWidth(340)
                cl = QVBoxLayout(cell)
                cl.setContentsMargins(0, 0, 0, 0)
                cl.setSpacing(4)

                top_r = QHBoxLayout()
                top_r.setContentsMargins(0, 0, 0, 0)
                top_r.addWidget(label(title))
                top_r.addStretch(1)
                val_lbl = label("50%", "Faint")
                self._dj_vals[key] = val_lbl
                top_r.addWidget(val_lbl)
                cl.addLayout(top_r)

                sl = QSlider(Qt.Horizontal)
                sl.setRange(0, 100)
                sl.setCursor(Qt.PointingHandCursor)
                sl.valueChanged.connect(self._on_dj_slider)
                self._dj_sliders[key] = sl
                cl.addWidget(sl)

                ends = QHBoxLayout()
                ends.setContentsMargins(0, 0, 0, 0)
                ends.addWidget(label(lo, "Faint"))
                ends.addStretch(1)
                ends.addWidget(label(hi, "Faint"))
                cl.addLayout(ends)

                knob_grid.addWidget(cell, idx // 2, idx % 2)
            knob_grid.setColumnStretch(2, 1)
            dl.addLayout(knob_grid)
            root.addWidget(d_card)

        root.addStretch(1)
        state.library_changed.connect(self.refresh)
        self.refresh()

    def _on_xf(self, ticks: int):
        sec = ticks / 2.0
        self.xf_val.setText("Off" if sec < 0.1 else f"{sec:.1f}s")
        self.state.set_crossfade(sec)

    def _on_rg(self, on: bool):
        self.rg_btn.setText("On" if on else "Off")
        self.state.set_replaygain(on)

    def _apply_dj_preset(self, name: str):
        preset = DJ_PRESETS[name]
        self.state.set_dj_settings(DJSettings(**preset.to_dict()))
        self._sync_dj()

    def _on_dj_slider(self):
        if not self._dj_sliders:
            return
        for k, sl in self._dj_sliders.items():
            if k in self._dj_vals:
                self._dj_vals[k].setText(f"{sl.value()}%")
        s = DJSettings(**{k: sl.value() / 100.0 for k, sl in self._dj_sliders.items()})
        self.state.set_dj_settings(s)
        self._sync_dj_presets(s)

    def _reset_dj(self):
        self.state.set_dj_settings(DJSettings())
        self._sync_dj()

    def _sync_dj_presets(self, s: DJSettings):
        for name, preset in DJ_PRESETS.items():
            match = (
                abs(s.variety - preset.variety) < 0.02
                and abs(s.drift - preset.drift) < 0.02
                and abs(s.seamless - preset.seamless) < 0.02
                and abs(s.artist_mix - preset.artist_mix) < 0.02
            )
            btn = self._dj_presets.get(name)
            if btn is not None:
                btn.blockSignals(True)
                btn.setChecked(match)
                btn.blockSignals(False)

    def _sync_dj(self):
        s = self.state.dj_settings
        for key, sl in self._dj_sliders.items():
            val = int(round(getattr(s, key) * 100))
            sl.blockSignals(True)
            sl.setValue(val)
            sl.blockSignals(False)
            if key in self._dj_vals:
                self._dj_vals[key].setText(f"{val}%")
        self._sync_dj_presets(s)

    def refresh(self):
        cur_t = theme.current_theme()
        t = theme.active_theme()
        for tid, card in self.theme_cards.items():
            card.refresh_style(tid == cur_t)

        self.mode_bar.setVisible(t.supports_mode_toggle)
        if t.supports_mode_toggle:
            self.mode_label.setText(
                "Background" if t.id == "liquid_metal" else "Appearance"
            )
            self.mode_light_btn.blockSignals(True)
            self.mode_dark_btn.blockSignals(True)
            self.mode_light_btn.setChecked(t.mode == "light")
            self.mode_dark_btn.setChecked(t.mode == "dark")
            self.mode_light_btn.blockSignals(False)
            self.mode_dark_btn.blockSignals(False)

        if self.state.db is not None:
            self.lib_status.setText(
                f"Database: {self.state.db.path}  ·  {len(self.state.tracks):,} tracks  ·  {len(self.state.albums):,} albums"
            )
        elif self.state.folder_roots:
            self.lib_status.setText(
                f"Folder: {self.state.folder_roots[0]}  ·  {len(self.state.tracks):,} tracks  ·  {len(self.state.albums):,} albums"
            )
        else:
            self.lib_status.setText("No music library loaded yet. Open a music folder or database below.")

        self.xf_slider.blockSignals(True)
        self.xf_slider.setValue(int(round(self.state.crossfade_sec * 2)))
        self.xf_slider.blockSignals(False)
        self.xf_val.setText("Off" if self.state.crossfade_sec < 0.1 else f"{self.state.crossfade_sec:.1f}s")

        self.rg_btn.blockSignals(True)
        self.rg_btn.setChecked(self.state.replaygain_on)
        self.rg_btn.setText("On" if self.state.replaygain_on else "Off")
        self.rg_btn.blockSignals(False)

        cur_vis = str(self.state.settings.value("visualizer", "bars"))
        for k, b in self._vis_btns.items():
            b.blockSignals(True)
            b.setChecked(k == cur_vis)
            b.blockSignals(False)

        self._sync_dj()

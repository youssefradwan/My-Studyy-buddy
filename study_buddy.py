#!/usr/bin/env python3
"""Pomodoro Study Buddy — Lightweight transparent always-on-top Linux desktop pet.

Features:
- Frameless, transparent, always-on-top X11 overlay with per-pixel click-through
  via QWidget.setMask(pixmap.mask()) (X11 XShape).
- Crisp nearest-neighbor pixel-art sprites sliced from image_1.png.
- States: IDLE/WALKING, STUDYING, BREAK/PLAY, and ANGRY/DISTRACTED.
- Minimal floating pixel-style Pomodoro HUD (25:00 Study / 05:00 Break) directly
  above the buddy on left-click.
- Lightweight background thread (3s interval) watching the active X11 window
  title while STUDYING for YouTube, Instagram, TikTok, Facebook, and Chess.com.
"""

from __future__ import annotations

import os
import random
import shutil
import signal
import subprocess
import sys
import threading
import time
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

# Prefer PyQt6 if installed; fall back seamlessly to system PyQt5
try:
    from PyQt6.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal, QObject
    from PyQt6.QtGui import (
        QColor,
        QCursor,
        QFont,
        QPainter,
        QPen,
        QPixmap,
        QRegion,
        QTransform,
    )
    from PyQt6.QtWidgets import (
        QApplication,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    PYQT_VERSION = 6
except ImportError:
    from PyQt5.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal, QObject
    from PyQt5.QtGui import (
        QColor,
        QCursor,
        QFont,
        QPainter,
        QPen,
        QPixmap,
        QRegion,
        QTransform,
    )
    from PyQt5.QtWidgets import (
        QApplication,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    PYQT_VERSION = 5

import check_active_window

PROJECT_DIR = Path(__file__).resolve().parent
SPRITES_DIR = PROJECT_DIR / "sprites"

STUDY_SECONDS = 25 * 60
BREAK_SECONDS = 5 * 60
DISTRACTION_POLL_SECONDS = 3.0

# Qt5 / Qt6 enum compatibility helpers
if PYQT_VERSION == 6:
    WIN_FRAMELESS = Qt.WindowType.FramelessWindowHint
    WIN_ON_TOP = Qt.WindowType.WindowStaysOnTopHint
    WIN_TOOL = Qt.WindowType.Tool
    WIN_NO_FOCUS = Qt.WindowType.WindowDoesNotAcceptFocus
    ATTR_TRANSLUCENT = Qt.WidgetAttribute.WA_TranslucentBackground
    ATTR_SHOW_NO_ACTIVATE = Qt.WidgetAttribute.WA_ShowWithoutActivating
    BTN_LEFT = Qt.MouseButton.LeftButton
    BTN_RIGHT = Qt.MouseButton.RightButton
    CURSOR_HAND = Qt.CursorShape.PointingHandCursor
    ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
    ALIGN_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    KEY_ESC = Qt.Key.Key_Escape
else:
    WIN_FRAMELESS = Qt.FramelessWindowHint
    WIN_ON_TOP = Qt.WindowStaysOnTopHint
    WIN_TOOL = Qt.Tool
    WIN_NO_FOCUS = Qt.WindowDoesNotAcceptFocus
    ATTR_TRANSLUCENT = Qt.WA_TranslucentBackground
    ATTR_SHOW_NO_ACTIVATE = Qt.WA_ShowWithoutActivating
    BTN_LEFT = Qt.LeftButton
    BTN_RIGHT = Qt.RightButton
    CURSOR_HAND = Qt.PointingHandCursor
    ALIGN_CENTER = Qt.AlignCenter
    ALIGN_LEFT = Qt.AlignLeft | Qt.AlignVCenter
    KEY_ESC = Qt.Key_Escape


class BuddyState(Enum):
    IDLE = "IDLE"
    STUDYING = "STUDYING"
    BREAK = "BREAK"
    ANGRY = "ANGRY"


def _play_sound(kind: str = "alert") -> None:
    """Play a subtle non-blocking Linux system sound."""
    sound_candidates = {
        "alert": [
            "/usr/share/sounds/freedesktop/stereo/dialog-warning.oga",
            "/usr/share/sounds/freedesktop/stereo/bell.oga",
            "/usr/share/sounds/freedesktop/stereo/message.oga",
        ],
        "complete": [
            "/usr/share/sounds/freedesktop/stereo/complete.oga",
            "/usr/share/sounds/freedesktop/stereo/message-new-instant.oga",
            "/usr/share/sounds/freedesktop/stereo/bell.oga",
        ],
    }
    vol = "36000" if kind == "alert" else "44000"  # ~55% / ~67% subtle volume
    paplay = shutil.which("paplay")
    if paplay:
        for path in sound_candidates.get(kind, []):
            if os.path.exists(path):
                try:
                    subprocess.Popen(
                        [paplay, f"--volume={vol}", path],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return
                except OSError:
                    pass
    canberra = shutil.which("canberra-gtk-play")
    if canberra:
        event_id = "dialog-warning" if kind == "alert" else "complete"
        try:
            subprocess.Popen(
                [canberra, "-i", event_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except OSError:
            pass
    QApplication.beep()


def _flip_pixmap(pm: QPixmap) -> QPixmap:
    """Horizontally mirror a QPixmap preserving crisp nearest-neighbor pixels."""
    return pm.transformed(QTransform().scale(-1, 1))


def _ensure_sprites() -> None:
    """Slice sprites from image_1.png automatically if sprites/ is missing."""
    required = [
        "walk_0.png",
        "walk_1.png",
        "idle_0.png",
        "idle_blink.png",
        "study_0.png",
        "study_1.png",
        "break_0.png",
        "break_1.png",
        "break_2.png",
        "angry_right_0.png",
        "angry_right_1.png",
        "angry_left_0.png",
        "angry_left_1.png",
    ]
    if all((SPRITES_DIR / f).exists() for f in required):
        return
    import slice_sprites

    slice_sprites.main()


class DistractionWatcher(QObject):
    """Background thread polling active window title every 3s during STUDYING."""

    distraction_signal = pyqtSignal(bool, str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._stop_event = threading.Event()
        self._active_lock = threading.Lock()
        self._monitoring = False
        self._last_distracted = False
        self._last_site = ""
        self._thread = threading.Thread(
            target=self._run, name="DistractionWatcher", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def set_monitoring(self, enabled: bool) -> None:
        with self._active_lock:
            self._monitoring = enabled
            if not enabled:
                self._last_distracted = False
                self._last_site = ""

    def stop(self) -> None:
        self._stop_event.set()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            with self._active_lock:
                monitoring = self._monitoring

            if monitoring:
                title = check_active_window.get_active_window_title()
                site = check_active_window.detect_distraction(title) or ""
                is_distracted = bool(site)

                with self._active_lock:
                    still_monitoring = self._monitoring
                    changed = (
                        is_distracted != self._last_distracted
                        or (is_distracted and site != self._last_site)
                    )
                    if still_monitoring and changed:
                        self._last_distracted = is_distracted
                        self._last_site = site
                        self.distraction_signal.emit(is_distracted, site)

            self._stop_event.wait(DISTRACTION_POLL_SECONDS)


class PixelHUD(QWidget):
    """Minimal floating pixel-style Pomodoro HUD rendered directly above the buddy."""

    start_study_clicked = pyqtSignal()
    take_break_clicked = pyqtSignal()
    pause_resume_clicked = pyqtSignal()
    reset_clicked = pyqtSignal()
    quit_clicked = pyqtSignal()

    # UI/UX Pro Max palette tokens
    BG_DARK = "#0F172A"
    CARD_BG = "#192134"
    BORDER_OUTER = "#334155"
    BORDER_INNER = "#0B1120"
    TEXT_PRIMARY = "#FFFFFF"
    TEXT_MUTED = "#94A3B8"
    COLOR_STUDY = "#DC2626"
    COLOR_STUDY_HOVER = "#EF4444"
    COLOR_BREAK = "#059669"
    COLOR_BREAK_HOVER = "#10B981"
    COLOR_PAUSE = "#D97706"
    COLOR_PAUSE_HOVER = "#F59E0B"
    COLOR_IDLE = "#38BDF8"

    def __init__(self) -> None:
        super().__init__(
            None,
            WIN_FRAMELESS | WIN_ON_TOP | WIN_TOOL,
        )
        self.setAttribute(ATTR_TRANSLUCENT, True)
        self.setFixedWidth(252)

        self._accent_color = QColor(self.COLOR_IDLE)
        self._progress = 1.0  # 0.0 to 1.0

        self._build_ui()

    def _mono_font(self, size: int, bold: bool = False) -> QFont:
        font = QFont("Ubuntu Mono", size)
        font.setStyleHint(QFont.StyleHint.Monospace if PYQT_VERSION == 6 else QFont.Monospace)
        font.setBold(bold)
        return font

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 16)
        root.setSpacing(8)

        # Header row: status dot + badge + close button
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)

        self.status_dot = QLabel()
        self.status_dot.setFixedSize(8, 8)
        self.status_dot.setStyleSheet(f"background-color: {self.COLOR_IDLE}; border: none;")

        self.status_label = QLabel("IDLE")
        self.status_label.setFont(self._mono_font(10, bold=True))
        self.status_label.setStyleSheet(
            f"color: {self.TEXT_MUTED}; letter-spacing: 1px; background: transparent;"
        )

        self.site_badge = QLabel("")
        self.site_badge.setFont(self._mono_font(9, bold=True))
        self.site_badge.setStyleSheet(
            "color: #FFFFFF; background-color: #DC2626; padding: 1px 5px; border: 1px solid #FCA5A5;"
        )
        self.site_badge.hide()

        self.close_btn = QPushButton("X")
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.setCursor(QCursor(CURSOR_HAND))
        self.close_btn.setFont(self._mono_font(10, bold=True))
        self.close_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #1E293B;
                color: #94A3B8;
                border: 2px solid #334155;
            }
            QPushButton:hover {
                background-color: #334155;
                color: #FFFFFF;
                border: 2px solid #64748B;
            }
            """
        )
        self.close_btn.clicked.connect(self.hide)

        header.addWidget(self.status_dot)
        header.addWidget(self.status_label)
        header.addWidget(self.site_badge)
        header.addStretch(1)
        header.addWidget(self.close_btn)
        root.addLayout(header)

        # Timer display
        self.timer_label = QLabel("25:00")
        self.timer_label.setAlignment(ALIGN_CENTER)
        self.timer_label.setFont(self._mono_font(30, bold=True))
        self.timer_label.setStyleSheet(
            f"""
            QLabel {{
                color: {self.TEXT_PRIMARY};
                background-color: {self.BG_DARK};
                border: 2px solid #263248;
                padding: 6px 4px;
                letter-spacing: 3px;
            }}
            """
        )
        root.addWidget(self.timer_label)

        # Crisp pixel progress bar container (painted inside custom widget)
        self.progress_bar = _PixelProgressBar(self)
        root.addWidget(self.progress_bar)

        # Action Button Grid:
        # Row 0: Start Study | Take Break
        # Row 1: Pause / Resume (full width)
        # Row 2: Reset | Quit
        grid = QGridLayout()
        grid.setSpacing(6)
        grid.setContentsMargins(0, 2, 0, 0)

        self.btn_study = self._make_button(
            "Start Study",
            bg=self.COLOR_STUDY,
            hover=self.COLOR_STUDY_HOVER,
            border="#F87171",
            fg="#FFFFFF",
        )
        self.btn_break = self._make_button(
            "Take Break",
            bg=self.COLOR_BREAK,
            hover=self.COLOR_BREAK_HOVER,
            border="#34D399",
            fg="#FFFFFF",
        )
        self.btn_pause = self._make_button(
            "Pause",
            bg=self.COLOR_PAUSE,
            hover=self.COLOR_PAUSE_HOVER,
            border="#FCD34D",
            fg="#FFFFFF",
        )
        self.btn_reset = self._make_button(
            "Reset",
            bg="#263248",
            hover="#334155",
            border="#475569",
            fg="#F1F5F9",
        )
        self.btn_quit = self._make_button(
            "Quit",
            bg="#1F1829",
            hover="#991B1B",
            border="#7F1D1D",
            fg="#FCA5A5",
            hover_fg="#FFFFFF",
        )

        self.btn_study.clicked.connect(self.start_study_clicked.emit)
        self.btn_break.clicked.connect(self.take_break_clicked.emit)
        self.btn_pause.clicked.connect(self.pause_resume_clicked.emit)
        self.btn_reset.clicked.connect(self.reset_clicked.emit)
        self.btn_quit.clicked.connect(self.quit_clicked.emit)

        grid.addWidget(self.btn_study, 0, 0)
        grid.addWidget(self.btn_break, 0, 1)
        grid.addWidget(self.btn_pause, 1, 0, 1, 2)
        grid.addWidget(self.btn_reset, 2, 0)
        grid.addWidget(self.btn_quit, 2, 1)
        root.addLayout(grid)

        self.adjustSize()

    def _make_button(
        self,
        label: str,
        bg: str,
        hover: str,
        border: str,
        fg: str,
        hover_fg: Optional[str] = None,
    ) -> QPushButton:
        btn = QPushButton(label)
        btn.setMinimumHeight(34)
        btn.setCursor(QCursor(CURSOR_HAND))
        btn.setFont(self._mono_font(10, bold=True))
        hfg = hover_fg or fg
        btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {bg};
                color: {fg};
                border: 2px solid {border};
                padding: 4px 8px;
            }}
            QPushButton:hover {{
                background-color: {hover};
                color: {hfg};
                border: 2px solid #FFFFFF;
            }}
            QPushButton:pressed {{
                background-color: #0F172A;
                color: {fg};
                border: 2px solid {border};
            }}
            """
        )
        return btn

    def _style_pause_button(self, enabled: bool, is_paused: bool) -> None:
        self.btn_pause.setEnabled(enabled)
        if not enabled:
            self.btn_pause.setText("Pause")
            self.btn_pause.setStyleSheet(
                """
                QPushButton {
                    background-color: #1E293B;
                    color: #64748B;
                    border: 2px solid #263248;
                    padding: 4px 8px;
                }
                """
            )
            return

        if is_paused:
            self.btn_pause.setText("Resume")
            bg, hover, border, fg = "#0284C7", "#0EA5E9", "#7DD3FC", "#FFFFFF"
        else:
            self.btn_pause.setText("Pause")
            bg, hover, border, fg = (
                self.COLOR_PAUSE,
                self.COLOR_PAUSE_HOVER,
                "#FCD34D",
                "#FFFFFF",
            )

        self.btn_pause.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {bg};
                color: {fg};
                border: 2px solid {border};
                padding: 4px 8px;
            }}
            QPushButton:hover {{
                background-color: {hover};
                color: {fg};
                border: 2px solid #FFFFFF;
            }}
            QPushButton:pressed {{
                background-color: #0F172A;
                color: {fg};
                border: 2px solid {border};
            }}
            """
        )

    def update_state(
        self,
        state: BuddyState,
        remaining_seconds: int,
        total_seconds: int,
        distraction_site: str = "",
        is_paused: bool = False,
        can_pause: bool = False,
    ) -> None:
        mins, secs = divmod(max(0, remaining_seconds), 60)
        self.timer_label.setText(f"{mins:02d}:{secs:02d}")

        ratio = (remaining_seconds / total_seconds) if total_seconds > 0 else 0.0
        self._progress = max(0.0, min(1.0, ratio))

        timer_paused_visual = is_paused or state == BuddyState.ANGRY

        if state == BuddyState.ANGRY:
            accent = "#EF4444"
            label = "PAUSED!"
        elif is_paused:
            accent = self.COLOR_PAUSE_HOVER
            label = "PAUSED"
        elif state == BuddyState.STUDYING:
            accent = self.COLOR_STUDY
            label = "STUDYING"
        elif state == BuddyState.BREAK:
            accent = self.COLOR_BREAK
            label = "BREAK TIME"
        else:
            accent = self.COLOR_IDLE
            label = "IDLE"

        self._accent_color = QColor(accent)
        self.status_dot.setStyleSheet(f"background-color: {accent}; border: none;")
        self.status_label.setText(label)
        label_color = (
            "#FCA5A5"
            if state == BuddyState.ANGRY
            else ("#FCD34D" if is_paused else "#CBD5E1")
        )
        self.status_label.setStyleSheet(
            f"color: {label_color}; letter-spacing: 1px; background: transparent;"
        )

        # Highlight timer box border when paused or distracted-paused
        timer_border = (
            "#EF4444"
            if state == BuddyState.ANGRY
            else ("#F59E0B" if is_paused else "#263248")
        )
        timer_fg = "#FDE68A" if timer_paused_visual else self.TEXT_PRIMARY
        self.timer_label.setStyleSheet(
            f"""
            QLabel {{
                color: {timer_fg};
                background-color: {self.BG_DARK};
                border: 2px solid {timer_border};
                padding: 6px 4px;
                letter-spacing: 3px;
            }}
            """
        )

        if state == BuddyState.ANGRY and distraction_site:
            self.site_badge.setText(distraction_site.upper())
            self.site_badge.show()
        else:
            self.site_badge.hide()

        self._style_pause_button(enabled=can_pause, is_paused=is_paused)
        self.progress_bar.set_state(self._progress, accent)
        self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() == KEY_ESC:
            self.hide()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        """Draw crisp pixel-art bevelled card with a small pointer notch at bottom."""
        p = QPainter(self)
        p.setRenderHint(
            QPainter.RenderHint.Antialiasing if PYQT_VERSION == 6 else QPainter.Antialiasing,
            False,
        )
        w, h = self.width(), self.height()
        body_h = h - 6  # leave 6px at bottom for pixel speech notch

        # Hard pixel drop shadow
        p.fillRect(4, 4, w - 4, body_h - 2, QColor(0, 0, 0, 140))

        # Outer pixel frame (stepped 2px pixel corners)
        p.fillRect(2, 0, w - 6, body_h, QColor(self.BORDER_OUTER))
        p.fillRect(0, 2, w - 2, body_h - 4, QColor(self.BORDER_OUTER))

        # Inner card fill
        p.fillRect(2, 2, w - 6, body_h - 4, QColor(self.CARD_BG))

        # Top 3px semantic accent bar
        p.fillRect(4, 2, w - 10, 3, self._accent_color)

        # Bottom pixel pointer notch centered toward the buddy
        cx = (w - 2) // 2
        p.fillRect(cx - 6, body_h - 2, 12, 4, QColor(self.CARD_BG))
        p.fillRect(cx - 8, body_h - 2, 2, 4, QColor(self.BORDER_OUTER))
        p.fillRect(cx + 6, body_h - 2, 2, 4, QColor(self.BORDER_OUTER))
        p.fillRect(cx - 4, body_h + 2, 8, 2, QColor(self.CARD_BG))
        p.fillRect(cx - 6, body_h + 2, 2, 2, QColor(self.BORDER_OUTER))
        p.fillRect(cx + 4, body_h + 2, 2, 2, QColor(self.BORDER_OUTER))
        p.fillRect(cx - 4, body_h + 4, 8, 2, QColor(self.BORDER_OUTER))


class _PixelProgressBar(QWidget):
    """Crisp segmented pixel progress bar."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(8)
        self._ratio = 1.0
        self._color = QColor("#38BDF8")

    def set_state(self, ratio: float, hex_color: str) -> None:
        self._ratio = max(0.0, min(1.0, ratio))
        self._color = QColor(hex_color)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#0B1120"))
        fill_w = int(round((w - 2) * self._ratio))
        if fill_w > 0:
            p.fillRect(1, 1, fill_w, h - 2, self._color)
            # Subtle pixel highlight strip on top pixel row
            p.fillRect(1, 1, fill_w, 1, QColor(255, 255, 255, 75))


class StudyBuddyWidget(QWidget):
    """Transparent always-on-top desktop pet with X11 per-pixel click-through."""

    def __init__(self) -> None:
        super().__init__(
            None,
            WIN_FRAMELESS | WIN_ON_TOP | WIN_TOOL | WIN_NO_FOCUS,
        )
        self.setAttribute(ATTR_TRANSLUCENT, True)
        self.setAttribute(ATTR_SHOW_NO_ACTIVATE, True)
        self.setCursor(QCursor(CURSOR_HAND))

        _ensure_sprites()
        self.sprites: Dict[str, QPixmap] = self._load_sprites()

        # Screen geometry (availableGeometry respects bottom dock/panel)
        screen = QApplication.primaryScreen()
        self.screen_rect: QRect = screen.availableGeometry()
        self.margin_x = 96

        # Floor anchor: buddy's feet always stay anchored cleanly at bottom_y
        self.bottom_y = self.screen_rect.bottom() - 2
        self.center_x = float(self.screen_rect.right() - 160)
        self.study_home_x = self.center_x

        # State machine
        self.state = BuddyState.IDLE
        self.facing_right = False
        self.distraction_site = ""

        # Pomodoro timer state
        self.remaining_seconds = STUDY_SECONDS
        self.total_seconds = STUDY_SECONDS
        self.timer_running = False
        self.paused = False
        self.paused_mode: Optional[BuddyState] = None

        # Walking / idle micro-behavior
        self._idle_walking = True
        self._idle_phase_end = time.monotonic() + random.uniform(3.5, 6.5)
        self._blink_until = 0.0
        self._next_blink = time.monotonic() + random.uniform(2.0, 5.0)

        # Break behavior (cycles between cheer/jump roaming and coffee sipping)
        self._break_pose_idx = 0
        self._break_next_switch = time.monotonic() + 2.4
        self._break_roaming = True

        # Animation frame tracking
        self._anim_tick = 0
        self._current_pixmap: QPixmap = self.sprites["idle_0_left"]
        self._last_pixmap_key = ""

        # Drag / click disambiguation
        self._dragging = False
        self._drag_moved = False
        self._press_global_x = 0
        self._press_center_x = 0.0

        # Floating Pixel HUD
        self.hud = PixelHUD()
        self.hud.start_study_clicked.connect(self.start_study)
        self.hud.take_break_clicked.connect(self.start_break)
        self.hud.pause_resume_clicked.connect(self.toggle_pause)
        self.hud.reset_clicked.connect(self.reset_timer)
        self.hud.quit_clicked.connect(self.quit_app)
        self._sync_hud()

        # Background distraction watcher (polls every 3s while studying)
        self.watcher = DistractionWatcher()
        self.watcher.distraction_signal.connect(self._on_distraction_changed)
        self.watcher.start()

        # Main physics / animation loop (~30 FPS = ultra lightweight)
        self.frame_timer = QTimer(self)
        self.frame_timer.timeout.connect(self._on_tick)
        self.frame_timer.start(33)

        # 1-second Pomodoro countdown timer
        self.pomo_timer = QTimer(self)
        self.pomo_timer.timeout.connect(self._on_pomo_second)
        self.pomo_timer.start(1000)

        # Apply initial frame & mask
        self._apply_frame("idle_0_left")

    def _load_sprites(self) -> Dict[str, QPixmap]:
        raw_names = [
            "walk_0",
            "walk_1",
            "idle_0",
            "idle_blink",
            "study_0",
            "study_1",
            "break_0",
            "break_1",
            "break_2",
            "angry_right_0",
            "angry_right_1",
            "angry_left_0",
            "angry_left_1",
        ]
        loaded: Dict[str, QPixmap] = {}
        for name in raw_names:
            path = SPRITES_DIR / f"{name}.png"
            pm = QPixmap(str(path))
            if pm.isNull():
                raise RuntimeError(f"Failed to load sprite: {path}")
            loaded[name] = pm

        # Precompute crisp horizontal mirrors for walking, idling, and break poses
        for base in ("walk_0", "walk_1", "idle_0", "idle_blink", "break_0", "break_1", "break_2"):
            loaded[f"{base}_right"] = loaded[base]
            loaded[f"{base}_left"] = _flip_pixmap(loaded[base])

        return loaded

    def _apply_frame(self, key: str, y_bob: int = 0) -> None:
        pm = self.sprites[key]
        w, h = pm.width(), pm.height()
        win_x = int(round(self.center_x - w / 2.0))
        win_y = int(round(self.bottom_y - h - y_bob))

        needs_mask = key != self._last_pixmap_key
        self._current_pixmap = pm
        self._last_pixmap_key = key

        if self.width() != w or self.height() != h:
            self.setFixedSize(w, h)
        self.move(win_x, win_y)

        if needs_mask:
            # True X11 XShape per-pixel click-through on all transparent pixels
            self.setMask(QRegion(pm.mask()))

        self.update()
        if self.hud.isVisible():
            self._position_hud()

    def _position_hud(self) -> None:
        """Keep the floating pixel HUD centered right above the buddy and on-screen."""
        hud_w = self.hud.width()
        hud_h = self.hud.height()
        hx = int(round(self.center_x - hud_w / 2.0))
        hy = self.y() - hud_h - 8

        min_x = self.screen_rect.left() + 8
        max_x = self.screen_rect.right() - hud_w - 8
        hx = max(min_x, min(max_x, hx))
        hy = max(self.screen_rect.top() + 8, hy)
        self.hud.move(hx, hy)

    def _sync_hud(self) -> None:
        can_pause = self.paused or self.state in (
            BuddyState.STUDYING,
            BuddyState.BREAK,
            BuddyState.ANGRY,
        )
        self.hud.update_state(
            self.state,
            self.remaining_seconds,
            self.total_seconds,
            self.distraction_site,
            is_paused=self.paused,
            can_pause=can_pause,
        )

    # ---- State transitions ----

    def start_study(self) -> None:
        self.paused = False
        self.paused_mode = None
        self.state = BuddyState.STUDYING
        self.distraction_site = ""
        self.total_seconds = STUDY_SECONDS
        self.remaining_seconds = STUDY_SECONDS
        self.timer_running = True
        self.study_home_x = self.center_x
        self.watcher.set_monitoring(True)
        self._sync_hud()

    def start_break(self) -> None:
        self.paused = False
        self.paused_mode = None
        self.state = BuddyState.BREAK
        self.distraction_site = ""
        self.total_seconds = BREAK_SECONDS
        self.remaining_seconds = BREAK_SECONDS
        self.timer_running = True
        self._break_pose_idx = 0
        self._break_next_switch = time.monotonic() + 2.2
        self._break_roaming = True
        self.watcher.set_monitoring(False)
        self._sync_hud()

    def toggle_pause(self) -> None:
        if self.paused:
            resume_state = self.paused_mode or BuddyState.STUDYING
            self.paused = False
            self.paused_mode = None
            self.state = resume_state
            self.timer_running = True
            if self.state == BuddyState.STUDYING:
                self.study_home_x = self.center_x
                self.watcher.set_monitoring(True)
            else:
                self.watcher.set_monitoring(False)
            self._sync_hud()
            return

        if self.state in (BuddyState.STUDYING, BuddyState.BREAK, BuddyState.ANGRY):
            self.paused_mode = (
                BuddyState.STUDYING
                if self.state in (BuddyState.STUDYING, BuddyState.ANGRY)
                else BuddyState.BREAK
            )
            self.paused = True
            self.timer_running = False
            self.distraction_site = ""
            self.state = BuddyState.IDLE
            self._idle_walking = False
            self._idle_phase_end = time.monotonic() + 3.0
            self.watcher.set_monitoring(False)
            self._sync_hud()

    def reset_timer(self) -> None:
        self.paused = False
        self.paused_mode = None
        self.state = BuddyState.IDLE
        self.distraction_site = ""
        self.total_seconds = STUDY_SECONDS
        self.remaining_seconds = STUDY_SECONDS
        self.timer_running = False
        self._idle_walking = True
        self._idle_phase_end = time.monotonic() + random.uniform(3.0, 6.0)
        self.watcher.set_monitoring(False)
        self._sync_hud()

    def quit_app(self) -> None:
        self.watcher.stop()
        self.hud.close()
        self.close()
        QApplication.quit()

    def _on_distraction_changed(self, is_distracted: bool, site: str) -> None:
        if self.paused:
            return
        if is_distracted:
            if self.state in (BuddyState.STUDYING, BuddyState.ANGRY):
                entering_angry = self.state != BuddyState.ANGRY
                if entering_angry:
                    self.study_home_x = self.center_x
                self.state = BuddyState.ANGRY
                self.distraction_site = site
                if entering_angry:
                    _play_sound("alert")
                self._sync_hud()
        else:
            if self.state == BuddyState.ANGRY:
                self.state = BuddyState.STUDYING
                self.distraction_site = ""
                self._sync_hud()

    # ---- Timers ----

    def _on_pomo_second(self) -> None:
        # Pause countdown automatically when manually paused OR while distracted!
        if not self.timer_running or self.paused or self.state == BuddyState.ANGRY:
            return
        if self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            self._sync_hud()
            return

        # Timer reached 00:00!
        _play_sound("complete")
        if self.state in (BuddyState.STUDYING, BuddyState.ANGRY):
            self.start_break()
        elif self.state == BuddyState.BREAK:
            self.reset_timer()

    def _on_tick(self) -> None:
        self._anim_tick += 1
        now = time.monotonic()
        min_x = float(self.screen_rect.left() + self.margin_x)
        max_x = float(self.screen_rect.right() - self.margin_x)

        if self._dragging:
            # While dragging, keep buddy in current visual pose cleanly
            return

        if self.state == BuddyState.STUDYING:
            # Seated stationary at his dark desk; subtle thought-dot pulse every ~0.65s
            key = "study_0" if (self._anim_tick // 20) % 2 == 0 else "study_1"
            self._apply_frame(key, y_bob=0)
            return

        if self.state == BuddyState.ANGRY:
            # Rush to center-bottom of the screen to get user's attention!
            screen_mid = float(self.screen_rect.left() + self.screen_rect.width() / 2.0)
            dx = screen_mid - self.center_x
            if abs(dx) > 48:
                step = 5.2 if dx > 0 else -5.2
                self.facing_right = dx > 0
                self.center_x = max(min_x, min(max_x, self.center_x + step))
            else:
                # Pace indignantly right around center-bottom!
                pace_speed = 2.6 if self.facing_right else -2.6
                self.center_x += pace_speed
                if self.center_x > screen_mid + 55:
                    self.facing_right = False
                elif self.center_x < screen_mid - 55:
                    self.facing_right = True

            frame_idx = (self._anim_tick // 5) % 2
            side = "right" if self.facing_right else "left"
            self._apply_frame(f"angry_{side}_{frame_idx}", y_bob=0)
            return

        if self.state == BuddyState.BREAK:
            if now >= self._break_next_switch:
                # Cycle playfully: cheer -> jump -> coffee sip
                self._break_pose_idx = (self._break_pose_idx + 1) % 3
                if self._break_pose_idx == 2:
                    # Pause to sip coffee for ~3.5s
                    self._break_roaming = False
                    self._break_next_switch = now + 3.6
                else:
                    self._break_roaming = True
                    if random.random() < 0.45:
                        self.facing_right = not self.facing_right
                    self._break_next_switch = now + random.uniform(1.8, 2.8)

            y_bob = 0
            if self._break_roaming:
                speed = 2.2 if self.facing_right else -2.2
                self.center_x += speed
                if self.center_x >= max_x:
                    self.center_x = max_x
                    self.facing_right = False
                elif self.center_x <= min_x:
                    self.center_x = min_x
                    self.facing_right = True
                # Extra energetic hop during mid-air jump frame
                if self._break_pose_idx == 1:
                    phase = (self._anim_tick % 16) / 16.0
                    y_bob = int(round(abs(1.0 - 2.0 * phase) * -10 + 10))
                else:
                    y_bob = 3 if (self._anim_tick // 6) % 2 == 0 else 0
            else:
                # Coffee sipping pose: subtle relaxed sway
                y_bob = 1 if (self._anim_tick // 18) % 2 == 0 else 0

            side = "right" if self.facing_right else "left"
            self._apply_frame(f"break_{self._break_pose_idx}_{side}", y_bob=y_bob)
            return

        # Default state: IDLE / WALKING
        if now >= self._idle_phase_end:
            self._idle_walking = not self._idle_walking
            if self._idle_walking:
                if random.random() < 0.5:
                    self.facing_right = not self.facing_right
                self._idle_phase_end = now + random.uniform(3.5, 7.5)
            else:
                self._idle_phase_end = now + random.uniform(2.0, 4.2)

        side = "right" if self.facing_right else "left"
        if self._idle_walking:
            speed = 1.8 if self.facing_right else -1.8
            self.center_x += speed
            if self.center_x >= max_x:
                self.center_x = max_x
                self.facing_right = False
                side = "left"
            elif self.center_x <= min_x:
                self.center_x = min_x
                self.facing_right = True
                side = "right"

            step_phase = (self._anim_tick // 7) % 2
            y_bob = 2 if step_phase == 1 else 0
            self._apply_frame(f"walk_{step_phase}_{side}", y_bob=y_bob)
        else:
            # Stopped: occasionally blink or look around
            if now >= self._next_blink:
                self._blink_until = now + 0.18
                self._next_blink = now + random.uniform(2.2, 5.2)
            elif random.random() < 0.008:
                self.facing_right = not self.facing_right
                side = "right" if self.facing_right else "left"

            if now < self._blink_until:
                self._apply_frame(f"idle_blink_{side}", y_bob=0)
            else:
                self._apply_frame(f"idle_0_{side}", y_bob=0)

    # ---- Painting & Mouse interaction ----

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.drawPixmap(0, 0, self._current_pixmap)

    def _event_global_x(self, event) -> int:
        if PYQT_VERSION == 6:
            return int(event.globalPosition().x())
        return int(event.globalPos().x())

    def mousePressEvent(self, event) -> None:
        if event.button() == BTN_LEFT:
            self._dragging = True
            self._drag_moved = False
            self._press_global_x = self._event_global_x(event)
            self._press_center_x = self.center_x
            event.accept()
        elif event.button() == BTN_RIGHT:
            self._toggle_hud()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            dx = self._event_global_x(event) - self._press_global_x
            if abs(dx) >= 6:
                self._drag_moved = True
            if self._drag_moved:
                min_x = float(self.screen_rect.left() + self.margin_x)
                max_x = float(self.screen_rect.right() - self.margin_x)
                self.center_x = max(min_x, min(max_x, self._press_center_x + dx))
                self.move(int(round(self.center_x - self.width() / 2.0)), self.y())
                if self.hud.isVisible():
                    self._position_hud()
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == BTN_LEFT and self._dragging:
            was_drag = self._drag_moved
            self._dragging = False
            self._drag_moved = False
            if not was_drag:
                self._toggle_hud()
            event.accept()

    def _toggle_hud(self) -> None:
        if self.hud.isVisible():
            self.hud.hide()
        else:
            self._sync_hud()
            self.hud.adjustSize()
            self._position_hud()
            self.hud.show()
            self.hud.raise_()


def main() -> int:
    # Allow clean Ctrl+C termination
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app = QApplication(sys.argv)
    app.setApplicationName("Pomodoro Study Buddy")
    app.setQuitOnLastWindowClosed(False)

    buddy = StudyBuddyWidget()
    buddy.show()
    return app.exec() if PYQT_VERSION == 6 else app.exec_()


if __name__ == "__main__":
    sys.exit(main())

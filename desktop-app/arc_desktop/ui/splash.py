"""Monochrome startup overlay and Home shimmer skeleton driven by one timeline clock."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QEasingCurve, QRectF, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget


_SPLASH_BG = "#050505"
_SKELETON_BLOCK = "#141414"
_TRACK_COLOR = "#2A2A2A"
_WHITE = "#F7F7F7"


def asset_path(filename: str) -> str:
    """Resolve an image or font asset across source checkout and PyInstaller bundle."""
    ui_dir = Path(__file__).resolve().parent
    pkg_dir = ui_dir.parent
    candidates = [
        pkg_dir.parent / "assets" / filename,
        pkg_dir / "assets" / filename,
        Path(getattr(sys, "_MEIPASS", ".")) / "assets" / filename,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return ""


def _clamp01(x: float) -> float:
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else x)


def _ease_out(u: float) -> float:
    u = _clamp01(u)
    inv = 1.0 - u
    return 1.0 - inv * inv * inv


def _ease_in_out(u: float) -> float:
    u = _clamp01(u)
    if u < 0.5:
        return 4.0 * u * u * u
    p = -2.0 * u + 2.0
    return 1.0 - (p * p * p) / 2.0


class SplashOverlay(QWidget):
    """Full-window #050505 splash animation on a single monotonic QVariantAnimation clock.

    Timeline (ms):
      - 0-300   : 120px tile scales 0.94 -> 1.0 (ease-out), alpha = 1.0 (zero grey flash)
      - 300-450 : tile holds cleanly at scale 1.0, alpha = 1.0
      - 450-700 : tile scales 1.0 -> 0.7 and fades 1.0 -> 0.0 (gone by 700ms)
      - 700-1000: 26px loader icon fades in at centre and slides left (unclipped)
      - 900-1150: 2px #2A2A2A track expands right of icon (width 128px)
      - 1150-2050: white fill sweeps 0 -> 90%; last 10% shimmers while waiting for ready
      - >= 2050 when ready: fill jumps to 100%, icon+track fade out (200ms), then
        backdrop fades out (150ms) to reveal HomeSkeleton
    """

    first_painted = Signal()
    finished = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, False)
        self.setAutoFillBackground(False)

        tile_file = asset_path("arc-512.png") or asset_path("arc-256.png")
        loader_file = asset_path("loader_icon_white.png")
        self._tile_pixmap = QPixmap(tile_file) if tile_file else QPixmap()
        self._loader_pixmap = QPixmap(loader_file) if loader_file else QPixmap()

        self._painted_once = False
        self._clock_started = False
        self._t0 = 0.0
        self._elapsed_ms = 0.0

        self._real_progress = 0.0
        self._baseline_pre_1150 = -1.0
        self._max_fill = 0.0
        self._ready = False
        self._exit_start_ms: Optional[float] = None
        self._closed = False

        # One QVariantAnimation clock driving the whole splash sequence.
        self._clock_anim = QVariantAnimation(self)
        self._clock_anim.setStartValue(0.0)
        self._clock_anim.setEndValue(1.0)
        self._clock_anim.setDuration(1000)
        self._clock_anim.setLoopCount(-1)
        self._clock_anim.valueChanged.connect(self._on_clock_tick)

    def _ensure_clock_started(self) -> None:
        if self._clock_started or self._closed:
            return
        self._clock_started = True
        self._t0 = time.monotonic()
        self._elapsed_ms = 0.0
        self._clock_anim.start()

    def _on_clock_tick(self, _value) -> None:
        if self._closed or not self._clock_started:
            return
        t = (time.monotonic() - self._t0) * 1000.0
        self._elapsed_ms = t

        if self._exit_start_ms is None:
            can_exit = (t >= 2050.0 and self._ready) or (t >= 8050.0)
            if can_exit:
                self._exit_start_ms = t
                self._max_fill = 1.0
        else:
            if (t - self._exit_start_ms) >= 350.0:
                self._complete_finish()
                return

        self.update()

    def set_progress(self, value: float) -> None:
        clamped = _clamp01(float(value))
        if clamped > self._real_progress:
            self._real_progress = clamped

    def mark_ready(self) -> None:
        self._ready = True
        self._real_progress = 1.0

    def _complete_finish(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._clock_anim.stop()
        self.hide()
        self.finished.emit()

    def finish_immediately(self) -> None:
        """Stop animation cleanly (used by headless selftest and window teardown)."""
        if self._closed:
            return
        self._closed = True
        self._clock_anim.stop()
        self.hide()
        self.finished.emit()

    # ------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:  # noqa: N802
        if self._closed:
            return

        if self._clock_started:
            t = (time.monotonic() - self._t0) * 1000.0
            self._elapsed_ms = t
        else:
            t = 0.0

        # Exit fades:
        #   0..200ms after exit start: icon + track fade 1 -> 0 on solid #050505
        #   200..350ms after exit start: #050505 backdrop fades 1 -> 0 over HomeSkeleton
        content_alpha = 1.0
        bg_alpha = 1.0
        if self._exit_start_ms is not None:
            exit_dt = max(0.0, t - self._exit_start_ms)
            if exit_dt < 200.0:
                content_alpha = 1.0 - _ease_in_out(exit_dt / 200.0)
                bg_alpha = 1.0
            else:
                content_alpha = 0.0
                bg_alpha = 1.0 - _ease_in_out((exit_dt - 200.0) / 150.0)

        if bg_alpha <= 0.004:
            self._complete_finish()
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        bg = QColor(_SPLASH_BG)
        bg.setAlphaF(_clamp01(bg_alpha))
        painter.fillRect(self.rect(), bg)

        cx = self.width() / 2.0
        cy = self.height() / 2.0

        # 1. Tile: 0-300 scale 0.94->1.0 (ease-out); 300-450 hold; 450-700 scale 1.0->0.7 & alpha 1->0.
        if t < 700.0:
            if t < 300.0:
                tile_scale = 0.94 + 0.06 * _ease_out(t / 300.0)
                tile_alpha = 1.0
            elif t < 450.0:
                tile_scale = 1.0
                tile_alpha = 1.0
            else:
                u = _ease_in_out((t - 450.0) / 250.0)
                tile_scale = 1.0 - 0.3 * u
                tile_alpha = 1.0 - u

            if tile_alpha > 0.005:
                # Compensate ~18/512 outer alpha margin in arc-512.png so visible tile = 120px.
                base_px = 129.0 if not self._tile_pixmap.isNull() else 120.0
                size = base_px * tile_scale
                rect = QRectF(cx - size / 2.0, cy - size / 2.0, size, size)
                painter.save()
                painter.setOpacity(tile_alpha * bg_alpha)
                if not self._tile_pixmap.isNull():
                    painter.drawPixmap(rect.toRect(), self._tile_pixmap)
                else:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(_WHITE))
                    painter.drawRoundedRect(rect, 28.0, 28.0)
                painter.restore()

        # 2. Arrow+tray icon (700-1000ms) + #2A2A2A track (900-1150ms) + white fill (1150-2050ms).
        if t >= 700.0 and content_alpha > 0.005:
            icon_u = _ease_in_out((t - 700.0) / 300.0)
            icon_h = 26.0
            if not self._loader_pixmap.isNull() and self._loader_pixmap.height() > 0:
                aspect = self._loader_pixmap.width() / float(self._loader_pixmap.height())
            else:
                aspect = 1.07
            icon_w = icon_h * aspect

            # Centered combo: [icon (~28px)] + [12px gap] + [128px track] = 168px wide.
            combo_left = cx - 84.0
            start_x = cx - icon_w / 2.0
            end_x = combo_left
            icon_x = start_x + (end_x - start_x) * icon_u
            icon_rect = QRectF(icon_x, cy - icon_h / 2.0, icon_w, icon_h)

            painter.save()
            painter.setOpacity(icon_u * content_alpha)
            if not self._loader_pixmap.isNull():
                # Never clip painter to icon rect while sliding.
                painter.drawPixmap(icon_rect.toRect(), self._loader_pixmap)
            else:
                painter.setPen(QColor(_WHITE))
                painter.drawRect(icon_rect)
            painter.restore()

            if t >= 900.0:
                track_u = _ease_in_out((t - 900.0) / 250.0)
                track_w = 128.0 * track_u
                track_left = combo_left + 40.0
                track_rect = QRectF(track_left, cy - 1.0, track_w, 2.0)

                if track_w > 0.5:
                    track_path = QPainterPath()
                    track_path.addRoundedRect(track_rect, 1.0, 1.0)
                    painter.save()
                    painter.setOpacity(content_alpha)
                    painter.fillPath(track_path, QColor(_TRACK_COLOR))

                    # Fill progression starting at 1150ms -> 90% at 2050ms; 100% only when ready.
                    if t >= 1150.0:
                        if self._baseline_pre_1150 < 0.0:
                            self._baseline_pre_1150 = self._real_progress
                        time_p = _clamp01((t - 1150.0) / 900.0) * 0.90
                        late_real = _clamp01(min(0.90, self._real_progress) - min(0.90, self._baseline_pre_1150))
                        if self._exit_start_ms is not None or (t >= 2050.0 and self._ready):
                            raw_fill = 1.0
                        else:
                            raw_fill = min(0.90, max(time_p, late_real))
                        if raw_fill > self._max_fill:
                            self._max_fill = raw_fill

                        fill_w = track_w * _clamp01(self._max_fill)
                        if fill_w > 0.5:
                            fill_path = QPainterPath()
                            fill_path.addRoundedRect(QRectF(track_left, cy - 1.0, fill_w, 2.0), 1.0, 1.0)
                            painter.fillPath(fill_path, QColor(_WHITE))

                        # Keep trailing 10% as a slow looping shimmer while still loading past 2050ms.
                        if t >= 2050.0 and self._exit_start_ms is None and not self._ready:
                            tail_left = track_left + track_w * 0.88
                            tail_right = track_left + track_w
                            phase = ((t - 2050.0) % 1100.0) / 1100.0
                            band = -0.3 + phase * 1.6
                            grad = QLinearGradient(tail_left, cy, tail_right, cy)
                            c_trans = QColor(0, 0, 0, 0)
                            c_bright = QColor(_WHITE)
                            c_bright.setAlphaF(0.75)
                            grad.setColorAt(_clamp01(band - 0.3), c_trans)
                            grad.setColorAt(_clamp01(band), c_bright)
                            grad.setColorAt(_clamp01(band + 0.3), c_trans)
                            painter.save()
                            painter.setClipPath(track_path)
                            painter.fillRect(QRectF(tail_left, cy - 1.0, tail_right - tail_left, 2.0), grad)
                            painter.restore()

                    painter.restore()

        if not self._painted_once:
            self._painted_once = True
            self._ensure_clock_started()
            QTimer.singleShot(0, self.first_painted.emit)


class HomeSkeleton(QWidget):
    """Monochrome #141414 shimmering placeholder with 1.1s light band matching Home layout."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._phase = 0.0
        self._shimmer = QVariantAnimation(self)
        self._shimmer.setStartValue(0.0)
        self._shimmer.setEndValue(1.0)
        self._shimmer.setDuration(1100)
        self._shimmer.setEasingCurve(QEasingCurve.Linear)
        self._shimmer.setLoopCount(-1)
        self._shimmer.valueChanged.connect(self._on_tick)
        self._shimmer.start()

    def _on_tick(self, value) -> None:
        self._phase = float(value)
        if self.isVisible():
            self.update()

    def stop(self) -> None:
        self._shimmer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._shimmer.state() != QVariantAnimation.Running:
            self._shimmer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._shimmer.stop()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(_SPLASH_BG))

        pad = 32.0
        avail = max(240.0, self.width() - pad * 2.0)
        col_w = avail if self.width() < 900 else min(780.0, avail)
        x0 = (self.width() - col_w) / 2.0
        y = 28.0

        span = max(320.0, col_w)
        shift = -span * 0.45 + self._phase * (span * 1.9)
        shimmer = QLinearGradient(x0 + shift - 160.0, y, x0 + shift + 160.0, y + 140.0)
        shimmer.setColorAt(0.0, QColor(_SKELETON_BLOCK))
        shimmer.setColorAt(0.5, QColor(_TRACK_COLOR))
        shimmer.setColorAt(1.0, QColor(_SKELETON_BLOCK))

        def draw_block(rx: float, ry: float, rw: float, rh: float, radius: float = 8.0) -> None:
            path = QPainterPath()
            path.addRoundedRect(QRectF(rx, ry, rw, rh), radius, radius)
            painter.fillPath(path, shimmer)

        # Header row: 44x44 tile + 2 label bars + status pill
        draw_block(x0, y, 44.0, 44.0, 14.0)
        draw_block(x0 + 56.0, y + 6.0, 58.0, 15.0, 6.0)
        draw_block(x0 + 56.0, y + 27.0, 134.0, 11.0, 5.0)
        draw_block(x0 + col_w - 72.0, y + 8.0, 72.0, 28.0, 14.0)
        y += 68.0

        # Hero title + subtitle
        draw_block(x0 + 2.0, y, min(280.0, col_w * 0.48), 26.0, 8.0)
        draw_block(x0 + 2.0, y + 36.0, min(196.0, col_w * 0.34), 14.0, 6.0)
        y += 72.0

        # Input box + Analyze button
        draw_block(x0, y, col_w, 54.0, 16.0)
        y += 72.0
        draw_block(x0, y, col_w, 50.0, 15.0)
        y += 74.0

        # Section header ("Recent Downloads" + "See Library")
        draw_block(x0, y, 148.0, 16.0, 6.0)
        draw_block(x0 + col_w - 76.0, y, 76.0, 14.0, 6.0)
        y += 32.0

        # 3 Recent Downloads skeleton cards
        for _ in range(3):
            if y + 72.0 > self.height() - 16.0:
                break
            draw_block(x0, y, col_w, 72.0, 16.0)
            y += 84.0

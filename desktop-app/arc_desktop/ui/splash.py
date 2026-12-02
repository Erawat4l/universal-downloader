"""YouTube-style monochrome startup overlay and Home shimmer skeleton."""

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

from .. import theme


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


class SplashOverlay(QWidget):
    """Full-window #050505 splash animation matching the Android ArcSplashOverlay."""

    finished = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, False)
        self.setAutoFillBackground(False)

        tile_file = asset_path("arc-512.png") or asset_path("arc-256.png")
        loader_file = asset_path("loader_icon_white.png")
        self._tile_pixmap = QPixmap(tile_file) if tile_file else QPixmap()
        self._loader_pixmap = QPixmap(loader_file) if loader_file else QPixmap()

        self._started_at = time.monotonic()
        self._last_stage_at = self._started_at
        self._target_progress = 0.0
        self._ready = False
        self._exit_started = False
        self._closed = False

        self._tile_scale = 0.94
        self._tile_alpha = 1.0
        self._icon_alpha = 0.0
        self._icon_shift_x = 0.0
        self._track_fraction = 0.0
        self._line_fill = 0.0
        self._content_alpha = 1.0
        self._bg_alpha = 1.0
        self._sweep_phase = 0.0

        self._timers: list[QTimer] = []
        self._anims: list[QVariantAnimation] = []

        self._fill_anim = self._make_anim(0.0, 0.0, 220, QEasingCurve.OutCubic, self._set_line_fill)
        self._sweep_anim = QVariantAnimation(self)
        self._sweep_anim.setStartValue(0.0)
        self._sweep_anim.setEndValue(1.0)
        self._sweep_anim.setDuration(1000)
        self._sweep_anim.setLoopCount(-1)
        self._sweep_anim.valueChanged.connect(self._on_sweep_tick)
        self._anims.append(self._sweep_anim)

        self._gate_timer = QTimer(self)
        self._gate_timer.setInterval(32)
        self._gate_timer.timeout.connect(self._check_completion_gate)
        self._timers.append(self._gate_timer)

        self._start_timeline()

    # ------------------------------------------------------------ animation helpers
    def _make_anim(
        self,
        start: float,
        end: float,
        duration_ms: int,
        curve: QEasingCurve.Type,
        setter,
    ) -> QVariantAnimation:
        anim = QVariantAnimation(self)
        anim.setStartValue(float(start))
        anim.setEndValue(float(end))
        anim.setDuration(int(duration_ms))
        anim.setEasingCurve(curve)
        anim.valueChanged.connect(setter)
        self._anims.append(anim)
        return anim

    def _schedule_timer(self, delay_ms: int, fn) -> None:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(max(0, int(delay_ms)))
        timer.timeout.connect(fn)
        timer.start()
        self._timers.append(timer)

    def _set_tile_scale(self, v) -> None:
        self._tile_scale = float(v)
        self.update()

    def _set_tile_alpha(self, v) -> None:
        self._tile_alpha = float(v)
        self.update()

    def _set_icon_alpha(self, v) -> None:
        self._icon_alpha = float(v)
        self.update()

    def _set_icon_shift(self, v) -> None:
        self._icon_shift_x = float(v)
        self.update()

    def _set_track_fraction(self, v) -> None:
        self._track_fraction = float(v)
        self.update()

    def _set_line_fill(self, v) -> None:
        self._line_fill = float(v)
        self.update()

    def _set_content_alpha(self, v) -> None:
        self._content_alpha = float(v)
        self.update()

    def _set_bg_alpha(self, v) -> None:
        self._bg_alpha = float(v)
        self.update()

    def _on_sweep_tick(self, v) -> None:
        self._sweep_phase = float(v)
        if self._track_fraction > 0.35 and not self._ready:
            self.update()

    # ------------------------------------------------------------ timeline
    def _start_timeline(self) -> None:
        # 0-350ms: tile eases 0.94 -> 1.0
        scale_in = self._make_anim(0.94, 1.0, 350, QEasingCurve.InOutCubic, self._set_tile_scale)
        scale_in.start()

        # 350-750ms: tile shrinks to 0.6 & fades out
        self._schedule_timer(350, self._begin_handoff_to_loader)
        # 430ms+: loader fades in and slides left ~64px
        self._schedule_timer(430, self._begin_loader_reveal)
        # 700ms+: 2px track grows out to the right over 250ms
        self._schedule_timer(700, self._begin_track_expand)

        self._sweep_anim.start()
        self._gate_timer.start()

    def _begin_handoff_to_loader(self) -> None:
        if self._closed or self._exit_started:
            return
        self._make_anim(1.0, 0.6, 400, QEasingCurve.InOutCubic, self._set_tile_scale).start()
        self._make_anim(1.0, 0.0, 360, QEasingCurve.InOutCubic, self._set_tile_alpha).start()

    def _begin_loader_reveal(self) -> None:
        if self._closed or self._exit_started:
            return
        self._make_anim(0.0, 1.0, 240, QEasingCurve.InOutCubic, self._set_icon_alpha).start()
        self._make_anim(0.0, -64.0, 320, QEasingCurve.InOutCubic, self._set_icon_shift).start()

    def _begin_track_expand(self) -> None:
        if self._closed or self._exit_started:
            return
        self._make_anim(0.0, 1.0, 250, QEasingCurve.InOutCubic, self._set_track_fraction).start()

    def set_progress(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        if clamped <= self._target_progress and clamped < 1.0:
            return
        self._target_progress = clamped
        self._last_stage_at = time.monotonic()
        self._fill_anim.stop()
        self._fill_anim.setStartValue(self._line_fill)
        self._fill_anim.setEndValue(clamped)
        self._fill_anim.start()

    def mark_ready(self) -> None:
        self._ready = True
        self.set_progress(1.0)
        self._check_completion_gate()

    def _check_completion_gate(self) -> None:
        if self._closed or self._exit_started:
            return
        elapsed_ms = (time.monotonic() - self._started_at) * 1000.0
        if (self._ready and elapsed_ms >= 900.0) or elapsed_ms >= 3000.0:
            self._begin_exit_sequence()

    def _begin_exit_sequence(self) -> None:
        if self._exit_started or self._closed:
            return
        self._exit_started = True
        self._gate_timer.stop()
        self._sweep_anim.stop()

        self._fill_anim.stop()
        self._fill_anim.setDuration(140)
        self._fill_anim.setStartValue(self._line_fill)
        self._fill_anim.setEndValue(1.0)
        self._fill_anim.start()

        self._schedule_timer(140, self._fade_loader_out)

    def _fade_loader_out(self) -> None:
        if self._closed:
            return
        fade = self._make_anim(1.0, 0.0, 150, QEasingCurve.OutCubic, self._set_content_alpha)
        fade.finished.connect(self._fade_backdrop_out)
        fade.start()

    def _fade_backdrop_out(self) -> None:
        if self._closed:
            return
        bg = self._make_anim(1.0, 0.0, 200, QEasingCurve.OutCubic, self._set_bg_alpha)
        bg.finished.connect(self._complete_finish)
        bg.start()

    def _complete_finish(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop_all()
        self.hide()
        self.finished.emit()

    def finish_immediately(self) -> None:
        """Stop all animations cleanly (used by headless selftest and teardown)."""
        if self._closed:
            return
        self._closed = True
        self._stop_all()
        self.hide()
        self.finished.emit()

    def _stop_all(self) -> None:
        for timer in self._timers:
            try:
                timer.stop()
            except Exception:
                pass
        for anim in self._anims:
            try:
                anim.stop()
            except Exception:
                pass

    # ------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:  # noqa: N802
        if self._bg_alpha <= 0.005:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        bg = QColor(theme.ARC_BLACK)
        bg.setAlphaF(max(0.0, min(1.0, self._bg_alpha)))
        painter.fillRect(self.rect(), bg)

        cx = self.width() / 2.0
        cy = self.height() / 2.0

        # 1. Centered white logo tile
        tile_opacity = self._tile_alpha * self._content_alpha * self._bg_alpha
        if tile_opacity > 0.01:
            size = 120.0 * self._tile_scale
            rect = QRectF(cx - size / 2.0, cy - size / 2.0, size, size)
            painter.save()
            painter.setOpacity(tile_opacity)
            if not self._tile_pixmap.isNull():
                painter.drawPixmap(rect.toRect(), self._tile_pixmap)
            else:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.ARC_WHITE))
                painter.drawRoundedRect(rect, 28.0, 28.0)
            painter.restore()

        # 2. Small arrow+tray loader icon + right-growing 2px track
        icon_opacity = self._icon_alpha * self._content_alpha * self._bg_alpha
        if icon_opacity > 0.01:
            painter.save()
            painter.setOpacity(icon_opacity)
            icon_h = 26.0
            if not self._loader_pixmap.isNull() and self._loader_pixmap.height() > 0:
                aspect = self._loader_pixmap.width() / float(self._loader_pixmap.height())
                icon_w = icon_h * aspect
                icon_rect = QRectF(
                    cx + self._icon_shift_x - icon_w / 2.0,
                    cy - icon_h / 2.0,
                    icon_w,
                    icon_h,
                )
                painter.drawPixmap(icon_rect.toRect(), self._loader_pixmap)
            else:
                painter.setPen(QColor(theme.ARC_WHITE))
                painter.drawRect(QRectF(cx + self._icon_shift_x - 12.0, cy - 12.0, 24.0, 24.0))

            # Track starts directly to the right of the shifted icon and grows 0 -> 128px.
            if self._track_fraction > 0.01:
                max_w = 128.0
                track_w = max_w * self._track_fraction
                track_left = cx + 22.0 - max_w / 2.0  # -42px from center (8px right of icon right edge)
                track_rect = QRectF(track_left, cy - 1.0, track_w, 2.0)

                track_path = QPainterPath()
                track_path.addRoundedRect(track_rect, 1.0, 1.0)
                painter.fillPath(track_path, QColor(theme.ARC_BORDER_STRONG))

                fill_w = track_w * max(0.0, min(1.0, self._line_fill))
                if fill_w > 0.5:
                    fill_rect = QRectF(track_left, cy - 1.0, fill_w, 2.0)
                    fill_path = QPainterPath()
                    fill_path.addRoundedRect(fill_rect, 1.0, 1.0)
                    painter.fillPath(fill_path, QColor(theme.ARC_WHITE))

                now = time.monotonic()
                if (
                    self._track_fraction > 0.35
                    and not self._ready
                    and self._target_progress < 0.99
                    and (now - self._last_stage_at) > 0.65
                ):
                    painter.save()
                    painter.setClipPath(track_path)
                    grad = QLinearGradient(track_left, cy, track_left + track_w, cy)
                    band = self._sweep_phase * 1.4 - 0.2
                    white_soft = QColor(theme.ARC_WHITE)
                    white_soft.setAlphaF(0.65)
                    clear = QColor(0, 0, 0, 0)
                    grad.setColorAt(max(0.0, min(1.0, band - 0.18)), clear)
                    grad.setColorAt(max(0.0, min(1.0, band)), white_soft)
                    grad.setColorAt(max(0.0, min(1.0, band + 0.18)), clear)
                    painter.fillRect(track_rect, grad)
                    painter.restore()

            painter.restore()


class HomeSkeleton(QWidget):
    """Monochrome shimmering placeholder matching HomePage's exact layout."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._phase = 0.0
        self._shimmer = QVariantAnimation(self)
        self._shimmer.setStartValue(0.0)
        self._shimmer.setEndValue(1.0)
        self._shimmer.setDuration(1200)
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
        painter.fillRect(self.rect(), QColor(theme.ARC_BLACK))

        pad = 32.0
        avail = max(240.0, self.width() - pad * 2.0)
        col_w = avail if self.width() < 900 else min(780.0, avail)
        x0 = (self.width() - col_w) / 2.0
        y = 28.0

        span = max(320.0, col_w)
        shift = -span * 0.45 + self._phase * (span * 1.9)
        shimmer = QLinearGradient(x0 + shift - 160.0, y, x0 + shift + 160.0, y + 140.0)
        shimmer.setColorAt(0.0, QColor(theme.ARC_RAISED))
        shimmer.setColorAt(0.5, QColor("#282828"))
        shimmer.setColorAt(1.0, QColor(theme.ARC_RAISED))

        surface = QColor(theme.ARC_SURFACE)

        def draw_bone(rx: float, ry: float, rw: float, rh: float, radius: float = 8.0) -> None:
            path = QPainterPath()
            path.addRoundedRect(QRectF(rx, ry, rw, rh), radius, radius)
            painter.fillPath(path, shimmer)

        def draw_card(rx: float, ry: float, rw: float, rh: float, radius: float = 16.0) -> None:
            path = QPainterPath()
            path.addRoundedRect(QRectF(rx, ry, rw, rh), radius, radius)
            painter.fillPath(path, surface)

        # Header row: 44x44 tile + 2 label bars + status pill
        draw_bone(x0, y, 44.0, 44.0, 14.0)
        draw_bone(x0 + 56.0, y + 6.0, 58.0, 15.0, 6.0)
        draw_bone(x0 + 56.0, y + 27.0, 134.0, 11.0, 5.0)
        draw_bone(x0 + col_w - 72.0, y + 8.0, 72.0, 28.0, 14.0)
        y += 68.0

        # Hero title + subtitle
        draw_bone(x0 + 2.0, y, min(280.0, col_w * 0.48), 26.0, 8.0)
        draw_bone(x0 + 2.0, y + 36.0, min(196.0, col_w * 0.34), 14.0, 6.0)
        y += 72.0

        # Input shell + Analyze button
        draw_card(x0, y, col_w, 54.0, 16.0)
        draw_bone(x0 + 18.0, y + 19.0, min(260.0, col_w * 0.45), 16.0, 6.0)
        y += 72.0
        draw_bone(x0, y, col_w, 50.0, 15.0)
        y += 74.0

        # Section header ("Recent Downloads" + "See Library")
        draw_bone(x0, y, 148.0, 16.0, 6.0)
        draw_bone(x0 + col_w - 76.0, y, 76.0, 14.0, 6.0)
        y += 32.0

        # 3 Recent Downloads skeleton cards
        for _ in range(3):
            if y + 72.0 > self.height() - 16.0:
                break
            draw_card(x0, y, col_w, 72.0, 16.0)
            draw_bone(x0 + 14.0, y + 14.0, 44.0, 44.0, 10.0)
            draw_bone(x0 + 72.0, y + 18.0, min(280.0, col_w * 0.46), 14.0, 6.0)
            draw_bone(x0 + 72.0, y + 40.0, min(170.0, col_w * 0.28), 11.0, 5.0)
            draw_bone(x0 + col_w - 86.0, y + 19.0, 72.0, 34.0, 12.0)
            y += 84.0

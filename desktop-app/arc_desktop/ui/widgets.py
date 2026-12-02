"""Reusable widgets: the desktop equivalents of the APK's Compose components.

Compose                     ->  Qt
Card(containerColor=Surface) ->  Card
FilterChip                   ->  Chip / ChipBar
ClaudeThinkingCard           ->  ThinkingCard
JobRow / Activity card       ->  JobCard
EmptyState                   ->  EmptyState
SectionHeader                ->  SectionHeader
AsyncImage (Coil)            ->  AsyncImage
"""

from __future__ import annotations

from typing import Iterable, Optional

from PySide6.QtCore import Qt, QUrl, Signal, QRectF, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QFontMetrics, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QProgressBar,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from .. import theme
from . import icons


# --------------------------------------------------------------------- helpers
def card(orientation: str = "vertical", spacing: int = 14, margins: int = 16,
         object_name: str = "Card") -> tuple[QFrame, "QBoxLayout"]:
    frame = QFrame()
    frame.setObjectName(object_name)
    layout = QVBoxLayout(frame) if orientation == "vertical" else QHBoxLayout(frame)
    layout.setContentsMargins(margins, margins, margins, margins)
    layout.setSpacing(spacing)
    return frame, layout


def label(text: str, object_name: str = "", word_wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if object_name:
        widget.setObjectName(object_name)
    widget.setWordWrap(word_wrap)
    widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return widget


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    return line


class SectionHeader(QWidget):
    def __init__(self, title: str, action_text: str = "", parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        self.title_label = label(title, "SectionHeader")
        layout.addWidget(self.title_label)
        layout.addStretch(1)
        self.action_button: Optional[QPushButton] = None
        if action_text:
            self.action_button = QPushButton(action_text)
            self.action_button.setObjectName("Ghost")
            self.action_button.setCursor(Qt.PointingHandCursor)
            layout.addWidget(self.action_button)

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    @property
    def clicked(self):
        return self.action_button.clicked if self.action_button else None


class StatusPill(QWidget):
    """Small outlined monochrome status token matching the APK badge pill."""

    def __init__(self, text: str = "Ready", parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 5, 13, 5)
        layout.setSpacing(7)
        self.dot = QLabel()
        self.dot.setFixedSize(7, 7)
        self._dot_opacity = QGraphicsOpacityEffect(self.dot)
        self._dot_opacity.setOpacity(1.0)
        self.dot.setGraphicsEffect(self._dot_opacity)
        self._pulse_anim = QPropertyAnimation(self._dot_opacity, b"opacity", self)
        self._pulse_anim.setDuration(750)
        self._pulse_anim.setStartValue(0.25)
        self._pulse_anim.setEndValue(1.0)
        self._pulse_anim.setEasingCurve(QEasingCurve.InOutSine)
        self._pulse_anim.setLoopCount(-1)
        self._pulse_forward = True
        self._pulse_anim.finished.connect(self._invert_pulse)
        self.text_label = QLabel(text)
        self.text_label.setStyleSheet(
            f"color: {theme.ARC_WHITE}; font-size: 12px; font-weight: 600;"
        )
        layout.addWidget(self.dot)
        layout.addWidget(self.text_label)
        self.set_style(theme.ARC_MUTED)

    def _invert_pulse(self) -> None:
        pass

    def set_style(self, color: str) -> None:
        self.dot.setStyleSheet(f"background-color: {color}; border-radius: 3.5px;")
        self.setStyleSheet(
            f"StatusPill {{ background-color: transparent;"
            f" border: 1px solid {theme.ARC_BORDER_SUBTLE}; border-radius: 14px; }}"
        )

    def set_pulsing(self, active: bool) -> None:
        if active:
            if self._pulse_anim.state() != QPropertyAnimation.Running:
                self._pulse_anim.setKeyValueAt(0.0, 1.0)
                self._pulse_anim.setKeyValueAt(0.5, 0.25)
                self._pulse_anim.setKeyValueAt(1.0, 1.0)
                self._pulse_anim.start()
        else:
            if self._pulse_anim.state() == QPropertyAnimation.Running:
                self._pulse_anim.stop()
            self._dot_opacity.setOpacity(1.0)

    def set_text(self, text: str, color: Optional[str] = None, pulsing: Optional[bool] = None) -> None:
        self.text_label.setText(text)
        if color:
            self.set_style(color)
        if pulsing is not None:
            self.set_pulsing(pulsing)


class ChipBar(QWidget):
    """Horizontally scrollable row of selectable chips (seasons, episodes, audio)."""

    selected = Signal(str)

    def __init__(self, parent=None, wrap: bool = False) -> None:
        super().__init__(parent)
        self._buttons: list[QPushButton] = []
        self._wrap = wrap
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        if wrap:
            self._container = QWidget()
            self._layout = _ChipRowLayout(self._container, 8)
            outer.addWidget(self._container)
        else:
            self._scroll = QScrollArea()
            self._scroll.setWidgetResizable(True)
            self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self._scroll.setFixedHeight(44)
            self._container = QWidget()
            self._layout = QHBoxLayout(self._container)
            self._layout.setContentsMargins(0, 2, 0, 8)
            self._layout.setSpacing(8)
            self._scroll.setWidget(self._container)
            outer.addWidget(self._scroll)

    def set_items(self, items: Iterable[str], current: str = "", max_items: int = 400) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._buttons.clear()
        for index, text in enumerate(items):
            if index >= max_items:
                break
            button = QPushButton(str(text))
            button.setObjectName("Chip")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setChecked(str(text) == str(current))
            button.clicked.connect(lambda _=False, value=str(text): self.selected.emit(value))
            self._layout.addWidget(button)
            self._buttons.append(button)
        if not self._wrap:
            self._layout.addStretch(1)

    def set_current(self, current: str) -> None:
        for button in self._buttons:
            button.setChecked(button.text() == str(current))

    def count(self) -> int:
        return len(self._buttons)


class _ChipRowLayout(QHBoxLayout):
    """Chips laid out left to right for long season/episode lists."""

    def __init__(self, parent=None, spacing: int = 8) -> None:
        super().__init__(parent)
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)
        self.addStretch(1)


class AsyncImage(QWidget):
    """Loads a remote poster without blocking the UI, Coil-style.

    Falls back to a monochrome glyph tile, exactly like the APK's MediaGlyph when
    a result has no poster.
    """

    ready = Signal()

    _manager: Optional[QNetworkAccessManager] = None
    _cache: dict[str, QPixmap] = {}

    def __init__(self, width: int = 64, height: int = 88, parent=None) -> None:
        super().__init__(parent)
        self._width = width
        self._height = height
        self._url = ""
        self._pixmap: Optional[QPixmap] = None
        self.setFixedSize(width, height)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._label = QLabel()
        self._label.setFixedSize(width, height)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setStyleSheet(
            f"background-color: #1E1E1E; border-radius: 10px; color: {theme.ARC_SUBTLE}; font-size: 18px;"
        )
        self._label.setText("\u25B6")
        layout.addWidget(self._label)

    @classmethod
    def _network(cls) -> QNetworkAccessManager:
        if cls._manager is None:
            cls._manager = QNetworkAccessManager()
        return cls._manager

    def set_url(self, url: str) -> None:
        url = (url or "").strip()
        if url == self._url:
            return
        self._url = url
        if not url:
            self._show_placeholder()
            self.ready.emit()
            return
        cached = self._cache.get(url)
        if cached is not None and not cached.isNull():
            self._apply(cached)
            self.ready.emit()
            return
        if not url.startswith(("http://", "https://")):
            self._show_placeholder()
            self.ready.emit()
            return
        try:
            request = QNetworkRequest(QUrl(url))
            request.setAttribute(QNetworkRequest.CacheLoadControlAttribute,
                                 QNetworkRequest.PreferCache)
            reply = self._network().get(request)
            reply.finished.connect(lambda r=reply: self._finished(r))
        except Exception:
            self._show_placeholder()
            self.ready.emit()

    def _finished(self, reply: QNetworkReply) -> None:
        try:
            if reply.error() != QNetworkReply.NoError:
                self._show_placeholder()
                return
            data = reply.readAll()
            pixmap = QPixmap()
            if not pixmap.loadFromData(bytes(data)):
                self._show_placeholder()
                return
            scaled = pixmap.scaled(self._width * 2, self._height * 2,
                                   Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            self._cache[self._url] = scaled
            if len(self._cache) > 120:
                for key in list(self._cache)[:40]:
                    self._cache.pop(key, None)
            self._apply(scaled)
        except Exception:
            self._show_placeholder()
        finally:
            self.ready.emit()
            reply.deleteLater()

    def _apply(self, pixmap: QPixmap) -> None:
        scaled = pixmap.scaled(self._width * 2, self._height * 2,
                               Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        self._pixmap = scaled
        self.update()
        self._label.setPixmap(self._cropped())
        self._label.setStyleSheet("border-radius: 10px;")

    def _cropped(self) -> QPixmap:
        if self._pixmap is None:
            return QPixmap()
        source = self._pixmap
        x = max(0, (source.width() - self._width * 2) // 2)
        y = max(0, (source.height() - self._height * 2) // 2)
        region = QRectF(x, y, min(source.width(), self._width * 2), min(source.height(), self._height * 2))
        cropped = source.copy(region.toRect())
        return cropped.scaled(self._width, self._height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    def _show_placeholder(self) -> None:
        self._pixmap = None
        self._label.setPixmap(QPixmap())
        self._label.setText("\u25B6")
        self._label.setStyleSheet(
            f"background-color: #1E1E1E; border-radius: 10px; color: {theme.ARC_SUBTLE}; font-size: 18px;"
        )


class EmptyState(QFrame):
    def __init__(self, title: str, detail: str, glyph: str = "link", parent=None,
                 icon_name: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 28, 24, 28)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignCenter)

        key = icon_name or ("link" if glyph in ("\u2197", "link", "") else glyph)
        tile = QLabel()
        tile.setFixedSize(52, 52)
        tile.setAlignment(Qt.AlignCenter)
        tile.setPixmap(icons.pixmap(key, theme.ARC_WHITE, 22))
        tile.setStyleSheet(
            f"background-color: {theme.ARC_RAISED}; border: 1px solid {theme.ARC_BORDER_SUBTLE};"
            f" border-radius: 15px;"
        )
        wrapper = QHBoxLayout()
        wrapper.addStretch(1)
        wrapper.addWidget(tile)
        wrapper.addStretch(1)
        layout.addLayout(wrapper)
        layout.addSpacing(4)

        title_label = label(title, "SectionHeader")
        title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_label)
        detail_label = label(detail, "Meta", word_wrap=True)
        detail_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(detail_label)


class ThinkingCard(QFrame):
    """The ClaudeThinkingCard HUD: elapsed seconds, steps, and the sanitised trace.

    Shows real engine output only. dl.py's sanitize_app_logs() has already
    stripped internal hostnames, and errors are surfaced verbatim.
    """

    copy_logs = Signal()
    retry_clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._expanded = False
        self._steps: list[str] = []
        self._logs = ""
        self._is_error = False
        self._running = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(2, 2, 2, 2)
        header_layout.setSpacing(10)

        self.icon_tile = QLabel("\u25CB")
        self.icon_tile.setFixedSize(26, 26)
        self.icon_tile.setAlignment(Qt.AlignCenter)
        self.icon_tile.setStyleSheet(
            f"background-color: {theme.ARC_RAISED}; border: 1px solid {theme.ARC_BORDER_SUBTLE};"
            f" border-radius: 13px; color: {theme.ARC_WHITE}; font-size: 12px;"
        )
        header_layout.addWidget(self.icon_tile)

        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(2)
        self.title_label = label("Ready", "SectionHeader")
        self.title_label.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {theme.ARC_WHITE};")
        self.detail_label = label("", "Meta")
        text_column.addWidget(self.title_label)
        text_column.addWidget(self.detail_label)
        header_layout.addLayout(text_column, 1)

        self.retry_button = QPushButton("Retry")
        self.retry_button.setObjectName("Primary")
        self.retry_button.setCursor(Qt.PointingHandCursor)
        self.retry_button.setStyleSheet("padding: 5px 12px; font-size: 12px; font-weight: 600; border-radius: 10px;")
        self.retry_button.clicked.connect(lambda: self.retry_clicked.emit())
        self.retry_button.setVisible(False)
        header_layout.addWidget(self.retry_button)

        self.toggle_button = QPushButton("Details \u25BE")
        self.toggle_button.setObjectName("Ghost")
        self.toggle_button.setCursor(Qt.PointingHandCursor)
        self.toggle_button.clicked.connect(self.toggle)
        header_layout.addWidget(self.toggle_button)
        root.addWidget(header)

        self.body = QWidget()
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(8)

        self.log_box = QFrame()
        self.log_box.setObjectName("LogBox")
        log_layout = QVBoxLayout(self.log_box)
        log_layout.setContentsMargins(12, 11, 12, 11)
        log_layout.setSpacing(7)

        log_header = QHBoxLayout()
        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(f"background-color: {theme.ARC_SUCCESS}; border-radius: 4px;")
        self.log_dot = dot
        log_header.addWidget(dot)
        caption = QLabel("Execution Process Trace")
        caption.setStyleSheet(
            f"color: {theme.ARC_MUTED}; font-family: {theme.MONO_FAMILY};"
            f" font-size: 12px; font-weight: 600;"
        )
        log_header.addWidget(caption)
        log_header.addStretch(1)
        self.copy_button = QPushButton("Copy")
        self.copy_button.setObjectName("Ghost")
        self.copy_button.setCursor(Qt.PointingHandCursor)
        self.copy_button.clicked.connect(lambda: self.copy_logs.emit())
        log_header.addWidget(self.copy_button)
        log_layout.addLayout(log_header)

        self.steps_label = QLabel("")
        self.steps_label.setObjectName("LogStep")
        self.steps_label.setWordWrap(True)
        self.steps_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        log_layout.addWidget(self.steps_label)

        self.logs_label = QLabel("")
        self.logs_label.setObjectName("LogText")
        self.logs_label.setWordWrap(True)
        self.logs_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.logs_label.setMaximumHeight(260)
        log_layout.addWidget(self.logs_label)

        body_layout.addWidget(self.log_box)
        self.body.setVisible(False)
        root.addWidget(self.body)
        self.setVisible(False)

    # ------------------------------------------------------------------ state
    def start(self, action: str, live_step: str = "") -> None:
        self._running = True
        self._steps = []
        self._logs = ""
        self._is_error = False
        self._expanded = False
        self.body.setVisible(False)
        self.toggle_button.setText("Details \u25BE")
        self.retry_button.setVisible(False)
        self.title_label.setText(live_step or action or "Searching catalog...")
        self.detail_label.setText("0.0s")
        self.icon_tile.setText("\u25CC")
        self.icon_tile.setStyleSheet(
            f"background-color: {theme.ARC_RAISED}; border: 1px solid {theme.ARC_BORDER_SUBTLE};"
            f" border-radius: 13px; color: {theme.ARC_MUTED}; font-size: 13px; font-weight: 700;"
        )
        self.log_dot.setStyleSheet(f"background-color: {theme.ARC_MUTED}; border-radius: 4px;")
        self._render()
        self.setVisible(True)

    def tick(self, elapsed_seconds: float, live_step: str = "") -> None:
        if not self._running:
            return
        if live_step:
            self.title_label.setText(live_step)
        self.detail_label.setText(f"{elapsed_seconds:.1f}s")

    def finish(self, action: str, duration_seconds: float, steps: list[str],
               logs: str = "", is_error: bool = False) -> None:
        self._running = False
        self._steps = list(steps or [])
        self._logs = logs or ""
        self._is_error = bool(is_error)
        accent = theme.ARC_ERROR if is_error else theme.ARC_SUCCESS
        self.retry_button.setVisible(bool(is_error))
        if is_error:
            self.title_label.setText(f"Failed in {duration_seconds:.1f}s")
            self.detail_label.setText(action or "Request failed")
            self.icon_tile.setText("\u2715")
            self.icon_tile.setStyleSheet(
                f"background-color: #2A1616; border: 1px solid #4A2424; border-radius: 13px;"
                f" color: {theme.ARC_ERROR}; font-size: 12px; font-weight: 700;"
            )
        else:
            step_word = "step" if len(self._steps) == 1 else "steps"
            self.title_label.setText(
                f"Completed in {duration_seconds:.1f}s \u00b7 {len(self._steps)} {step_word}"
            )
            self.detail_label.setText(action)
            self.icon_tile.setText("\u2713")
            self.icon_tile.setStyleSheet(
                f"background-color: #16281A; border: 1px solid #26482D; border-radius: 13px;"
                f" color: {theme.ARC_SUCCESS}; font-size: 12px; font-weight: 700;"
            )
        self.log_dot.setStyleSheet(f"background-color: {accent}; border-radius: 4px;")
        self.copy_button.setVisible(bool(self._logs.strip()))
        self._render()
        self.setVisible(True)

    def toggle(self) -> None:
        self._expanded = not self._expanded
        self.body.setVisible(self._expanded)
        self.toggle_button.setText("Hide \u25B4" if self._expanded else "Details \u25BE")

    def _render(self) -> None:
        if self._steps:
            self.steps_label.setText("\n".join(f">  {step}" for step in self._steps))
            self.steps_label.setVisible(True)
        else:
            self.steps_label.setVisible(False)
        if self._logs.strip():
            trimmed = self._logs.strip()
            if len(trimmed) > 6000:
                trimmed = "\u2026" + trimmed[-6000:]
            self.logs_label.setText(f"--- Process Log Output ---\n{trimmed}")
            self.logs_label.setVisible(True)
        else:
            self.logs_label.setVisible(False)

    def logs(self) -> str:
        return self._logs


class JobCard(QFrame):
    """One row of the Activity tab, matching the APK's job card."""

    pause_clicked = Signal(str)
    resume_clicked = Signal(str)
    cancel_clicked = Signal(str)
    dismiss_clicked = Signal(str)
    open_clicked = Signal(str)
    logs_clicked = Signal(str)
    retry_clicked = Signal(str)

    def __init__(self, job: dict, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("CardRaised")
        self.job_id = str(job.get("id", ""))
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 13, 14, 13)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.poster = AsyncImage(48, 64)
        self.poster.set_url(str(job.get("poster", "")))
        top.addWidget(self.poster)

        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        self.title_label = QLabel(str(job.get("title", "Download")))
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.title_label.setMinimumWidth(0)
        self.detail_label = label(str(job.get("detail", "")), "Meta")
        self.detail_label.setWordWrap(True)
        column.addWidget(self.title_label)
        column.addWidget(self.detail_label)
        column.addStretch(1)
        top.addLayout(column, 1)

        self.status_pill = StatusPill(str(job.get("status", "Downloading")))
        top.addWidget(self.status_pill, 0, Qt.AlignTop)
        root.addLayout(top)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        root.addWidget(self.progress)

        stats = QHBoxLayout()
        stats.setContentsMargins(0, 0, 0, 0)
        self.percent_label = label("0.0%", "Meta")
        self.speed_label = label("--", "Meta")
        stats.addWidget(self.percent_label)
        stats.addStretch(1)
        stats.addWidget(self.speed_label)
        root.addLayout(stats)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        actions.addStretch(1)
        self.open_button = self._button("Open", self.open_clicked)
        self.retry_button = self._button("Retry", self.retry_clicked)
        self.logs_button = self._button("Copy Logs", self.logs_clicked)
        self.pause_button = self._button("Pause", self.pause_clicked)
        self.resume_button = self._button("Resume", self.resume_clicked)
        self.cancel_button = self._button("Cancel", self.cancel_clicked)
        self.dismiss_button = self._button("Dismiss", self.dismiss_clicked)
        for button in (self.open_button, self.retry_button, self.logs_button,
                       self.pause_button, self.resume_button, self.cancel_button,
                       self.dismiss_button):
            actions.addWidget(button)
        root.addLayout(actions)
        self.update(job)

    def _button(self, text: str, signal) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("Ghost")
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda _=False: signal.emit(self.job_id))
        return button

    def update(self, job: dict) -> None:
        status = str(job.get("status", "Downloading"))
        try:
            percent = float(job.get("progress", 0.0))
        except (TypeError, ValueError):
            percent = 0.0
        percent = max(0.0, min(100.0, percent))
        speed = str(job.get("speed", "--"))
        eta = str(job.get("eta", "--")).replace("ETA", "").strip() or "--"
        downloaded = str(job.get("downloaded", "--"))
        total = str(job.get("total", "--"))

        is_muxing = status in ("Muxing", "Mixing media", "Merging", "Processing")
        is_finalizing = status == "Finalizing"
        is_queued = status in ("Queued", "Fetching")
        connecting = (
            (is_queued or status == "Downloading")
            and not is_muxing and not is_finalizing
            and percent <= 0.5
            and (speed in ("--", "", "Connecting...") or downloaded in ("0 MB", "--")
                 or downloaded.startswith("Starting"))
        )

        self.title_label.setText(str(job.get("title", "Download")))
        detail = str(job.get("detail", ""))
        source = str(job.get("source", ""))
        if source and source.lower() not in ("netmirror", "stream", "catalog", "direct file", "arc"):
            detail = f"{detail} \u00b7 {source}" if detail else source
        if status == "Failed":
            err_msg = str(job.get("error_log") or "").strip().splitlines()
            if err_msg and err_msg[-1] and err_msg[-1] not in detail:
                detail = f"{detail} \u2014 {err_msg[-1][:140]}" if detail else err_msg[-1][:140]
        self.detail_label.setText(detail)

        if is_muxing:
            pill_label = "Mixing media"
            pill_color = theme.ARC_WHITE
        elif is_finalizing:
            pill_label = "Finalizing"
            pill_color = theme.ARC_WHITE
        elif connecting:
            pill_label = "Fetching"
            pill_color = theme.ARC_MUTED
        elif status == "Failed":
            pill_label = "Failed"
            pill_color = theme.ARC_ERROR
        elif status == "Complete":
            pill_label = "Complete"
            pill_color = theme.ARC_SUCCESS
        elif status == "Downloading":
            pill_label = "Downloading"
            pill_color = theme.ARC_WHITE
        else:
            pill_label = status
            pill_color = theme.ARC_MUTED

        self.status_pill.set_text(pill_label, pill_color)
        self.progress.setObjectName("Failed" if status == "Failed" else "Progress")
        if connecting or (is_muxing and (percent <= 0.5 or percent >= 99.0)):
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 1000)
            self.progress.setValue(int(percent * 10))
        self.progress.style().unpolish(self.progress)
        self.progress.style().polish(self.progress)

        if connecting:
            self.percent_label.setText("Connecting & resolving stream...")
            self.speed_label.setText("Fetching...")
        elif is_muxing:
            if 1.0 <= percent < 99.0:
                self.percent_label.setText(f"Mixing media \u00b7 {percent:.0f}%")
            else:
                self.percent_label.setText("Mixing media \u00b7 Merging video & audio...")
            self.speed_label.setText(speed if speed not in ("--", "") else "Muxing")
        elif is_finalizing:
            self.percent_label.setText("100.0%  \u00b7  Finalizing output...")
            self.speed_label.setText("Saving")
        elif status == "Paused":
            size_text = downloaded if total in ("--", "", "Done") else f"{downloaded} / {total}"
            self.percent_label.setText(f"{percent:.1f}%  \u00b7  {size_text}")
            self.speed_label.setText("Paused")
        else:
            size_text = downloaded if total in ("--", "", "Done") else f"{downloaded} / {total}"
            self.percent_label.setText(f"{percent:.1f}%  \u00b7  {size_text}")
            self.speed_label.setText(speed if eta in ("--", "") else f"{speed}  \u00b7  ETA {eta}")

        done = status == "Complete" and str(job.get("path", "")).strip() != ""
        has_err = status == "Failed" and bool(str(job.get("error_log") or job.get("detail") or "").strip())
        self.open_button.setVisible(done)
        self.retry_button.setVisible(status == "Failed" and bool(job.get("payload")))
        self.logs_button.setVisible(has_err)
        self.pause_button.setVisible(status == "Downloading")
        self.resume_button.setVisible(status == "Paused")
        self.cancel_button.setVisible(
            status in ("Downloading", "Paused", "Muxing", "Mixing media",
                       "Merging", "Fetching", "Queued", "Processing", "Finalizing")
        )
        self.dismiss_button.setVisible(status in ("Failed", "Cancelled", "Complete"))


class LibraryCard(QFrame):
    """A finished file in the Library tab."""

    open_clicked = Signal(str)
    folder_clicked = Signal(str)
    delete_clicked = Signal(str)

    def __init__(self, entry: dict, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("CardRaised")
        self.path = str(entry.get("path", ""))
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 13, 14, 13)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.poster = AsyncImage(48, 64)
        self.poster.set_url(str(entry.get("poster", "")))
        top.addWidget(self.poster)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        self._full_title = str(entry.get("title", "File"))
        self.title_label = QLabel(self._full_title)
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.title_label.setWordWrap(False)
        self.title_label.setMinimumWidth(0)
        self.meta_label = label(str(entry.get("detail", "")), "Meta")
        column.addWidget(self.title_label)
        column.addWidget(self.meta_label)
        column.addStretch(1)
        top.addLayout(column, 1)
        root.addLayout(top)

        self.path_label = label(self.path, "MetaDim")
        self.path_label.setMinimumWidth(0)
        self.path_label.setWordWrap(False)
        self.path_label.setToolTip(self.path)
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.path_label)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        actions.addStretch(1)
        self.open_button = QPushButton("Play")
        self.open_button.setObjectName("Primary")
        self.open_button.setCursor(Qt.PointingHandCursor)
        self.open_button.setStyleSheet("padding: 4px 8px; font-size: 12px;")
        self.open_button.clicked.connect(lambda: self.open_clicked.emit(self.path))
        self.folder_button = QPushButton("Folder")
        self.folder_button.setObjectName("Ghost")
        self.folder_button.setCursor(Qt.PointingHandCursor)
        self.folder_button.clicked.connect(lambda: self.folder_clicked.emit(self.path))
        self.delete_button = QPushButton("Delete")
        self.delete_button.setObjectName("Ghost")
        self.delete_button.setCursor(Qt.PointingHandCursor)
        self.delete_button.clicked.connect(lambda: self.delete_clicked.emit(self.path))
        # Fixed width and height keep the primary Play action on the same
        # baseline and x-position as Folder/Delete in every Library row.
        for button in (self.open_button, self.folder_button, self.delete_button):
            button.setFixedSize(72, 34)
        actions.addWidget(self.open_button)
        actions.addWidget(self.folder_button)
        actions.addWidget(self.delete_button)
        root.addLayout(actions)

    def refresh(self, entry: dict) -> None:
        from ..store import human_size
        size = human_size(entry.get("size_bytes"))
        detail = str(entry.get("detail", ""))
        self.meta_label.setText(f"{detail} \u00b7 {size}" if size != "--" else detail)
        self._full_title = str(entry.get("title", "File"))
        self.path = str(entry.get("path", self.path) or "")
        self.path_label.setToolTip(self.path)
        self._apply_elision()
        p = self.path.lower()
        is_media = p.endswith((".mp4", ".mkv", ".webm", ".avi", ".mov", ".ts", ".m3u8", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".wav", ".opus"))
        self.open_button.setText("Play" if is_media or not p else "Open")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_elision()

    def _apply_elision(self) -> None:
        title_txt = getattr(self, "_full_title", self.title_label.text())
        tw = self.title_label.width()
        if tw > 40:
            self.title_label.setText(
                QFontMetrics(self.title_label.font()).elidedText(title_txt, Qt.ElideRight, tw)
            )
        else:
            self.title_label.setText(title_txt)
        pw = self.path_label.width()
        if pw > 40:
            self.path_label.setText(
                QFontMetrics(self.path_label.font()).elidedText(self.path, Qt.ElideMiddle, pw)
            )
        else:
            self.path_label.setText(self.path)


class Toast(QWidget):
    """The APK's bottom-left snackbar, as a frameless overlay."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            f"QWidget#Toast {{ background-color: #F2141414; border: 1px solid {theme.ARC_BORDER_STRONG};"
            f" border-radius: 20px; }}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 18, 10)
        layout.setSpacing(10)
        dot = QLabel()
        dot.setFixedSize(6, 6)
        dot.setStyleSheet(f"background-color: {theme.ARC_WHITE}; border-radius: 3px;")
        self.text_label = QLabel("")
        self.text_label.setStyleSheet(f"color: {theme.ARC_WHITE}; font-size: 12px; font-weight: 500;")
        layout.addWidget(dot)
        layout.addWidget(self.text_label)
        self.hide()

    def show_message(self, text: str) -> None:
        self.text_label.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            self.move(18, max(12, parent.height() - self.height() - 18))
        self.raise_()
        self.show()

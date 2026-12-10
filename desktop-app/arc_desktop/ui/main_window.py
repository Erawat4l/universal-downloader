"""MainWindow: state, job queue and the 400 ms progress poll.

Mirrors MainActivity.kt's behaviour - same statuses, same thinking-card timing,
same poll interval - but persists jobs so the Library survives a restart.

The engine's machine interface (run_app_json_request) returns
{"ok", "action", "result", "logs"}; it reports no duration and no steps, so both
are derived here exactly as handleEngineResult() does on Android.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal, QUrl, QSize, QPoint, QRect, QRectF, QProcess, QParallelAnimationGroup, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QColor, QDesktopServices, QDragEnterEvent, QDropEvent, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap, QPolygon, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget, QGraphicsOpacityEffect,
)

from .. import __version__, theme
from ..engine_bridge import EngineBridge
from ..models import match_quality_key, resolve_track_for_quality, sort_quality_labels
from ..store import Store, human_size
from . import icons
from .dialogs import (
    AboutFeaturesDialog, AudioSelectDialog, GoogleYouTubeDialog,
    SeriesDownloadDialog, StreamingPlayerDialog, TelegramLoginDialog,
)
from .pages import (
    AUDIO_QUALITIES, ActivityPage, AnalysisPage, HomePage, LibraryPage,
    SearchPage, SettingsPage, VIDEO_QUALITY_DEFAULTS, prioritize_audio_choices,
)
from .player import ArcPlayerDialog
from .splash import SplashOverlay
from .widgets import Toast, app_icon_path, apply_windows_dark_titlebar

POLL_INTERVAL_MS = 400          # same cadence as the APK's LaunchedEffect(jobs)
THINK_TICK_MS = 350             # same cadence as the animated thinking dots
NAV_ITEMS = [("Home", "Analyze links"), ("Activity", "Live progress"),
             ("Library", "Your files"), ("Settings", "Preferences")]
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".ts", ".m4v", ".mpd"}


class _WorkerSignals(QWidget):
    """Cross-thread bridge: engine callbacks arrive on worker threads."""

    done = Signal(dict, str, str)   # response, job_id, action label
    engine_booted = Signal(object)  # initialized EngineBridge on startup thread


def _nav_icon(name: str) -> QIcon:
    """Monochrome vector icons matching the APK bottom nav tabs."""
    return icons.nav_icon(name)


class _NavRailButton(QPushButton):
    """Slim icon-above-label navigation rail item matching the Android bottom nav."""

    def __init__(self, label_text: str, hint: str, parent=None) -> None:
        super().__init__(label_text, parent)
        self._label_text = label_text
        self._nav_icon = _nav_icon(label_text)
        self._badge_count = 0
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(hint)
        self.setFixedSize(72, 58)

    def set_badge_count(self, count: int) -> None:
        val = max(0, int(count))
        if val != self._badge_count:
            self._badge_count = val
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect()
        checked = self.isChecked()
        hovered = self.underMouse() and self.isEnabled()

        if checked:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.ARC_WHITE))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 16.0, 16.0)
        elif hovered:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.ARC_RAISED))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 16.0, 16.0)

        mode = QIcon.Active if (hovered and not checked) else QIcon.Normal
        state = QIcon.On if checked else QIcon.Off
        pix = self._nav_icon.pixmap(QSize(20, 20), mode, state)
        icon_x = (rect.width() - 20) // 2
        painter.drawPixmap(icon_x, 9, pix)

        text_color = QColor(theme.ARC_BLACK if checked else (theme.ARC_WHITE if hovered else theme.ARC_MUTED))
        painter.setPen(text_color)
        font = QFont(self.font())
        font.setPixelSize(11)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.drawText(QRect(2, 32, rect.width() - 4, 20), Qt.AlignCenter, self._label_text)

        if self._badge_count > 0:
            badge_txt = "9+" if self._badge_count > 9 else str(self._badge_count)
            bw = 18 if len(badge_txt) == 1 else 24
            bx = rect.width() - bw - 6
            by = 5
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.ARC_BLACK if checked else theme.ARC_WHITE))
            painter.drawRoundedRect(QRectF(bx, by, bw, 16), 8.0, 8.0)
            painter.setPen(QColor(theme.ARC_WHITE if checked else theme.ARC_BLACK))
            bfont = QFont(font)
            bfont.setPixelSize(10)
            bfont.setWeight(QFont.Bold)
            painter.setFont(bfont)
            painter.drawText(QRect(bx, by, bw, 16), Qt.AlignCenter, badge_txt)


class MainWindow(QMainWindow):
    def __init__(
        self,
        bridge: Optional[EngineBridge],
        store: Store,
        defer_engine: bool = False,
    ) -> None:
        super().__init__()
        self.bridge = bridge
        self.store = store
        self._defer_engine = bool(defer_engine)
        self._startup_warning_pending = False
        self.setWindowTitle("Arc \u2014 Universal Downloader")
        icon_file = app_icon_path()
        if icon_file:
            self.setWindowIcon(QIcon(icon_file))
        self.setMinimumSize(900, 600)
        self.setAcceptDrops(True)
        self._restore_window_geometry()
        apply_windows_dark_titlebar(self)

        self.jobs: dict[str, dict] = {}
        self.results: list[dict] = []
        self.target: dict = {}
        self.analysis_url: str = ""
        self.selected_quality: str = "Best Available"
        self.selected_audio_lang: str = ""
        self.selected_sub_lang: str = ""
        self.audio_languages: list[str] = []
        self.audio_urls: dict[str, str] = {}
        self.audio_only: bool = False
        self.current_query: str = ""
        self.download_scope: str = "episode"
        self._think_started_at: float = 0.0
        self._installer_processes: dict[str, tuple[QProcess, list[str], str]] = {}
        self._search_cache: dict[str, list[dict]] = {}
        self._target_cache: dict[str, dict] = {}
        self._episode_cache: dict[str, dict] = {}
        self._active_search_job_id: str = ""
        self._active_resolve_job_id: str = ""
        self._cancelled_request_ids: set[str] = set()
        self._last_resolve_payload: dict = {}

        self.signals = _WorkerSignals(self)
        self.signals.done.connect(self._on_engine_result)
        self.signals.engine_booted.connect(self._on_engine_booted)

        self._build_ui()
        self.splash_overlay = SplashOverlay(self)
        self.splash_overlay.finished.connect(self._on_splash_finished)
        self.splash_overlay.setGeometry(self.rect())
        if self._defer_engine:
            self.splash_overlay.setVisible(True)
            self.splash_overlay.raise_()
            self.splash_overlay.set_progress(0.3)
        else:
            self.splash_overlay.finish_immediately()

        self._start_polling()
        if not self._defer_engine:
            self._refresh_library()

    def begin_async_startup(self, engine_path: Optional[Path] = None) -> None:
        """Load EngineBridge on a worker thread while keeping the SplashOverlay responsive."""
        if not self._defer_engine:
            return
        self.splash_overlay.set_progress(0.3)

        def _worker() -> None:
            try:
                loaded = EngineBridge(engine_path)
            except Exception as exc:
                loaded = exc
            self.signals.engine_booted.emit(loaded)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_engine_booted(self, loaded: object) -> None:
        if isinstance(loaded, Exception):
            self._startup_warning_pending = True
            self._startup_error_text = str(loaded)
        else:
            self.bridge = loaded  # type: ignore[assignment]
            if self.bridge is not None:
                self.settings_page.set_environment(self.bridge.environment())
                if not self.bridge.ready:
                    self._startup_warning_pending = True
                    self._startup_error_text = self.bridge.load_error or "dl.py not found."
        self.splash_overlay.set_progress(0.7)
        self._refresh_library()
        self.splash_overlay.set_progress(1.0)
        self.splash_overlay.mark_ready()

    def _on_splash_finished(self) -> None:
        self.home_page.finish_skeleton()
        if self._startup_warning_pending:
            self._startup_warning_pending = False
            msg = getattr(self, "_startup_error_text", "") or "dl.py not found."
            QMessageBox.warning(self, "Engine unavailable", msg)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        overlay = getattr(self, "splash_overlay", None)
        if overlay is not None and overlay.isVisible():
            overlay.setGeometry(self.rect())
            overlay.raise_()

    # -------------------------------------------------------------- structure
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("RootPane")
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_nav_rail())

        self.pages = QStackedWidget()
        self.home_page = HomePage()
        self.search_page = SearchPage()
        self.analysis_page = AnalysisPage()
        self.activity_page = ActivityPage()
        self.library_page = LibraryPage()
        self.settings_page = SettingsPage()
        for page in (self.home_page, self.search_page, self.analysis_page,
                     self.activity_page, self.library_page, self.settings_page):
            self.pages.addWidget(page)
        outer.addWidget(self.pages, 1)
        self.setCentralWidget(root)

        self.toast = Toast(self)
        self._wire_signals()
        self._wire_shortcuts()
        self._home_context_page = self.home_page
        self._select_nav(0)

    def _wire_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+1"), self, activated=lambda: self._select_nav(0))
        QShortcut(QKeySequence("Ctrl+2"), self, activated=lambda: self._select_nav(1))
        QShortcut(QKeySequence("Ctrl+3"), self, activated=lambda: self._select_nav(2))
        QShortcut(QKeySequence("Ctrl+4"), self, activated=lambda: self._select_nav(3))
        QShortcut(QKeySequence("Ctrl+V"), self, activated=self._shortcut_paste)
        QShortcut(QKeySequence("Alt+Left"), self, activated=self._shortcut_back)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self._shortcut_back)

    def _shortcut_paste(self) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QPlainTextEdit)):
            if focused is self.home_page.input_field:
                focused.paste()
            else:
                focused.paste()
            return
        if self.pages.currentWidget() is self.home_page:
            text = (QApplication.clipboard().text() or "").strip()
            if text:
                self.home_page.set_input(text)
                self.home_page.input_field.setFocus()

    def _shortcut_back(self) -> None:
        cur = self.pages.currentWidget()
        if cur is self.analysis_page:
            self._back_from_analysis()
        elif cur is self.search_page:
            self._back_from_search()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_windows_dark_titlebar(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime is not None and (mime.hasUrls() or mime.hasText()):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        mime = event.mimeData()
        if mime is None:
            return
        dropped = ""
        if mime.hasUrls():
            urls = mime.urls()
            if urls:
                local = urls[0].toLocalFile()
                dropped = local or urls[0].toString()
        elif mime.hasText():
            dropped = mime.text()
        dropped = (dropped or "").strip().strip('"')
        if dropped:
            self._home_context_page = self.home_page
            self._select_nav(0)
            self.home_page.set_input(dropped)
            self.home_page.input_field.setFocus()
            event.acceptProposedAction()

    def _restore_window_geometry(self) -> None:
        w = int(self.store.get("window_w", 0) or 0)
        h = int(self.store.get("window_h", 0) or 0)
        x = self.store.get("window_x", None)
        y = self.store.get("window_y", None)
        if w >= 900 and h >= 600:
            self.resize(w, h)
        else:
            self.resize(1180, 780)
        screen = QApplication.primaryScreen()
        if x is not None and y is not None and screen is not None:
            try:
                ix, iy = int(x), int(y)
                geom = QRect(ix, iy, self.width(), self.height())
                visible_on_any = any(
                    scr.availableGeometry().intersects(geom)
                    for scr in QApplication.screens()
                )
                if visible_on_any:
                    self.move(ix, iy)
                    return
            except (TypeError, ValueError):
                pass
        if screen is not None:
            avail = screen.availableGeometry()
            self.move(
                avail.x() + max(0, (avail.width() - self.width()) // 2),
                avail.y() + max(0, (avail.height() - self.height()) // 2),
            )

    def _build_nav_rail(self) -> QWidget:
        rail = QWidget()
        rail.setObjectName("NavRail")
        rail.setFixedWidth(92)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(10, 22, 10, 22)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignHCenter | Qt.AlignTop)

        self.nav_buttons: list[QPushButton] = []
        for index, (label_text, hint) in enumerate(NAV_ITEMS):
            button = _NavRailButton(label_text, hint)
            button.clicked.connect(lambda _=False, i=index: self._select_nav(i))
            layout.addWidget(button, 0, Qt.AlignHCenter)
            self.nav_buttons.append(button)
        layout.addStretch(1)
        return rail

    # ---------------------------------------------------------------- wiring
    def _wire_signals(self) -> None:
        home = self.home_page
        home.analyze_requested.connect(self.analyze_input)
        home.pick_torrent_requested.connect(self.analyze_input)
        home.library_requested.connect(lambda: self._select_nav(2))

        search = self.search_page
        search.hit_selected.connect(self.on_search_hit)
        search.back_requested.connect(self._back_from_search)
        search.copy_logs.connect(self._copy_logs)
        search.retry_requested.connect(self._retry_search)

        analysis = self.analysis_page
        analysis.download_requested.connect(self.start_download)
        analysis.stream_requested.connect(self.start_stream)
        analysis.copy_link_requested.connect(self.copy_direct_link)
        analysis.back_requested.connect(self._back_from_analysis)
        analysis.retry_requested.connect(self._retry_analysis)
        analysis.copy_logs.connect(self._copy_logs)
        analysis.quality_changed.connect(self.on_quality_changed)
        analysis.audio_only_changed.connect(self.on_audio_only_changed)
        analysis.season_selected.connect(self.on_season_selected)
        analysis.episode_selected.connect(self.on_episode_selected)
        analysis.audio_track_selected.connect(self.on_audio_track_selected)
        analysis.subtitle_selected.connect(self.on_subtitle_selected)
        analysis.playlist_item_selected.connect(self.on_playlist_item_selected)

        activity = self.activity_page
        activity.pause_requested.connect(self.pause_job)
        activity.resume_requested.connect(self.resume_job)
        activity.cancel_requested.connect(self.cancel_job)
        activity.dismiss_requested.connect(self.dismiss_job)
        activity.open_requested.connect(self.open_path)
        activity.copy_logs_requested.connect(self.copy_job_logs)
        activity.retry_requested.connect(self.retry_job)

        library = self.library_page
        library.open_requested.connect(self.open_path)
        library.folder_requested.connect(self.reveal_path)
        library.delete_requested.connect(self.delete_file)
        library.refresh_requested.connect(self._refresh_library)

        settings = self.settings_page
        settings.browse_requested.connect(self.browse_download_folder)
        settings.video_quality_changed.connect(
            lambda value: self.store.set("default_video_quality", value))
        settings.audio_quality_changed.connect(
            lambda value: self.store.set("default_audio_quality", value))
        settings.notifications_changed.connect(
            lambda value: self.store.set("notifications", value))
        settings.prefer_vlc_changed.connect(
            lambda value: self.store.set("prefer_vlc", value))
        settings.player_dialog_requested.connect(self.open_player_dialog)
        settings.telegram_auth_requested.connect(self.open_telegram_login)
        settings.telegram_logout_requested.connect(self.logout_telegram)
        settings.telegram_saved.connect(self.save_telegram_credentials)
        settings.telegram_test_requested.connect(self.test_telegram)
        settings.google_login_requested.connect(self.open_google_auth_dialog)
        settings.google_disconnect_requested.connect(self.disconnect_google_account)
        settings.about_requested.connect(self.open_about_dialog)
        settings.scan_requested.connect(self._refresh_library)
        settings.install_requested.connect(self.install_accelerator)

        settings.set_defaults(
            str(self.store.get("default_video_quality", "Ask each time")),
            str(self.store.get("default_audio_quality", "Ask each time")),
            bool(self.store.get("notifications", True)),
            bool(self.store.get("prefer_vlc", True)),
        )
        settings.set_streaming_player_name(self._player_display_name())
        settings.set_download_path(self.download_dir())
        settings.set_telegram(
            str(self.store.get("telegram_api_id", "")),
            str(self.store.get("telegram_api_hash", "")),
            str(self.store.get("telegram_session", "")),
            str(self.store.get("telegram_user", "")),
            str(self.store.get("telegram_phone", "")),
        )
        g_email = str(self.store.get("google_account_email", "") or "")
        g_cookies = str(self.store.get("google_cookies", "") or "")
        settings.set_google_account(g_email, bool(g_cookies.strip()))
        if self.bridge is not None:
            settings.set_environment(self.bridge.environment())

    # -------------------------------------------------------------- shortcuts
    def download_dir(self) -> str:
        configured = str(self.store.get("download_path", "") or "").strip()
        if configured:
            try:
                Path(configured).mkdir(parents=True, exist_ok=True)
                return configured
            except Exception:
                pass
        from .. import platform_adapter
        fallback = platform_adapter.default_download_dir()
        self.store.set("download_path", fallback)
        return fallback

    def cache_dir(self) -> str:
        folder = Path(self.download_dir()) / ".arc-cache"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            return str(folder)
        except Exception:
            return str(Path(self.download_dir()))

    def _show_page(self, destination: QWidget) -> None:
        """Switch pages with a 160ms fade and subtle 8px slide-up like the APK."""
        if self.pages.currentWidget() is destination:
            return
        prev_anim = getattr(self, "_page_animation", None)
        if prev_anim is not None:
            prev_anim.stop()
        self.pages.setCurrentWidget(destination)
        destination.move(0, 8)
        effect = QGraphicsOpacityEffect(destination)
        destination.setGraphicsEffect(effect)
        effect.setOpacity(0.0)

        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(160)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.OutCubic)

        slide = QPropertyAnimation(destination, b"pos", self)
        slide.setDuration(160)
        slide.setStartValue(QPoint(0, 8))
        slide.setEndValue(QPoint(0, 0))
        slide.setEasingCurve(QEasingCurve.OutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(fade)
        group.addAnimation(slide)
        group.finished.connect(lambda: destination.move(0, 0))
        group.start()
        self._page_animation = group

    def _select_nav(self, index: int) -> None:
        for position, button in enumerate(self.nav_buttons):
            button.setChecked(position == index)
        if index == 0:
            current = self.pages.currentWidget()
            if current in (self.activity_page, self.library_page, self.settings_page):
                destination = self._home_context_page
            elif current is self._home_context_page and current is not self.home_page:
                destination = self.home_page
            else:
                destination = self.home_page
            self._show_page(destination)
            self._home_context_page = destination
        elif index == 1:
            self._show_page(self.activity_page)
            self._render_jobs()
        elif index == 2:
            self._show_page(self.library_page)
            self._refresh_library()
        else:
            self._show_page(self.settings_page)
            if self.bridge is not None:
                self.settings_page.set_environment(self.bridge.environment())

    def _back_from_search(self) -> None:
        if self._active_search_job_id:
            self._cancelled_request_ids.add(self._active_search_job_id)
            self._active_search_job_id = ""
        self._think_started_at = 0.0
        self.search_page.thinking._running = False
        self._home_context_page = self.home_page
        self._sync_home_status()
        self._select_nav(0)

    def _back_from_analysis(self) -> None:
        if self._active_resolve_job_id:
            self._cancelled_request_ids.add(self._active_resolve_job_id)
            self._active_resolve_job_id = ""
        self._think_started_at = 0.0
        self.analysis_page.thinking._running = False
        self._sync_home_status()
        if self.results:
            self._home_context_page = self.search_page
            self._show_page(self.search_page)
        else:
            self._home_context_page = self.home_page
            self._select_nav(0)

    def _retry_search(self) -> None:
        if not self.current_query.strip():
            return
        self._search_cache.pop(self.current_query.strip().lower(), None)
        self.start_search(self.current_query)

    def _retry_analysis(self) -> None:
        if self.analysis_url:
            for k in list(self._target_cache):
                if k == self.analysis_url or k.startswith(f"{self.analysis_url}#"):
                    self._target_cache.pop(k, None)
            self.start_analysis(self.analysis_url)

    def set_status(self, text: str) -> None:
        return None

    def notify(self, message: str) -> None:
        self.toast.show_message(message)
        QTimer.singleShot(3400, self.toast.hide)

    def _player_display_name(self) -> str:
        key = str(self.store.get("streaming_player", "arc_player") or "arc_player")
        return {
            "arc_player": "ARC Player (Built-in)",
            "vlc": "VLC Media Player",
            "system_chooser": "System Default Handler",
        }.get(key, "ARC Player (Built-in)")

    def _sync_home_status(self) -> None:
        running = sum(
            1 for j in self.jobs.values()
            if str(j.get("status")) not in ("Complete", "Failed", "Cancelled", "Paused")
        )
        if len(self.nav_buttons) > 1 and hasattr(self.nav_buttons[1], "set_badge_count"):
            self.nav_buttons[1].set_badge_count(running)
        if running > 0:
            self.home_page.set_status_pill(f"Downloading {running}", theme.ARC_WHITE, pulsing=True)
        elif self._active_resolve_job_id:
            self.home_page.set_status_pill("Analyzing...", theme.ARC_WHITE, pulsing=True)
        elif self._active_search_job_id:
            self.home_page.set_status_pill("Searching...", theme.ARC_WHITE, pulsing=True)
        else:
            self.home_page.set_status_pill("Ready", theme.ARC_MUTED, pulsing=False)

    # ============================================================ ANALYZE FLOW
    def analyze_input(self, raw_input: str) -> None:
        text = (raw_input or "").strip().strip('"')
        if not text:
            return
        lower = text.lower()
        looks_like_link = (
            lower.startswith(
                ("http://", "https://", "magnet:", "ftp://", "t.me/",
                 "telegram.me/", "telegram.dog/", "igl:")
            )
            or (lower.endswith(".torrent") and os.path.isfile(text))
        )
        if not looks_like_link:
            self.start_search(text)
            return
        self.results = []
        self.start_analysis(text)

    def start_search(self, query: str) -> None:
        if self._active_search_job_id:
            self._cancelled_request_ids.add(self._active_search_job_id)
        if self._active_resolve_job_id:
            self._cancelled_request_ids.add(self._active_resolve_job_id)
            self._active_resolve_job_id = ""
        self._home_context_page = self.search_page
        self.current_query = query
        cached = self._search_cache.get(query.strip().lower())
        self.home_page.set_input(query)
        self._show_page(self.search_page)
        if cached is not None:
            self._active_search_job_id = ""
            self.results = list(cached)
            self.search_page.set_results(query, self.results)
            self.set_status(f"{len(self.results)} result(s) for \u201c{query}\u201d")
            self._sync_home_status()
            return
        self.results = []
        self.search_page.set_query(query, True)
        self.set_status(f"Searching \u201c{query}\u201d...")
        self._begin_thinking(self.search_page.thinking, "Searching catalog")
        self._active_search_job_id = self._submit(
            {"action": "search", "query": query, "platform": "netmirror"},
            f"Search: \u201c{query}\u201d",
        )
        self._sync_home_status()

    def start_analysis(self, url: str) -> None:
        if self._active_resolve_job_id:
            self._cancelled_request_ids.add(self._active_resolve_job_id)
        self._home_context_page = self.analysis_page
        self.analysis_url = url
        self.audio_only = False
        self.selected_sub_lang = ""
        cached = self._target_cache.get(f"{url}#{self.selected_audio_lang.lower()}") or self._target_cache.get(url)
        if cached is not None:
            self._active_resolve_job_id = ""
            self.target = dict(cached)
            self._show_page(self.analysis_page)
            self._apply_target(self.target)
            self.set_status(f"Ready: {self.target.get('title', '')}")
            self._sync_home_status()
            return
        self.target = {}
        self.audio_languages = []
        self.audio_urls = {}
        self.selected_audio_lang = ""
        self._show_page(self.analysis_page)
        self.analysis_page.set_loading(True)
        self.analysis_page.name_label.setText(url if len(url) < 90 else url[:87] + "\u2026")
        self.analysis_page.detail_label.setText("Resolving...")
        self.set_status("Resolving media...")
        self._begin_thinking(self.analysis_page.thinking, "Resolving stream")
        payload = self._resolve_payload(url, self._default_quality())
        self._last_resolve_payload = dict(payload)
        self._active_resolve_job_id = self._submit(payload, "Resolve media")
        self._sync_home_status()

    def _resolve_payload(self, url: str, quality: str) -> dict:
        eff_q = "Best" if "ask" in (quality or "").lower() else quality
        payload: dict = {"action": "resolve", "url": url, "quality": eff_q}
        season, episode = self._season_episode_from_text(url)
        if season:
            payload["season"] = season
        if episode:
            payload["episode"] = episode
        if self.selected_audio_lang:
            payload["audio_lang"] = self.selected_audio_lang
        g_cookies = str(self.store.get("google_cookies", "") or "").strip()
        if g_cookies:
            payload["cookie"] = g_cookies
        telegram = self._telegram_config()
        if telegram:
            payload["telegram"] = telegram
        return payload

    def on_search_hit(self, hit: dict, url: str, language: str) -> None:
        sorted_audios = prioritize_audio_choices(list(hit.get("audios") or []))
        self.audio_languages = [str(a.get("language", "")) for a in sorted_audios if str(a.get("language", ""))]
        self.audio_urls = {str(a.get("language", "")): str(a.get("url", ""))
                           for a in sorted_audios if str(a.get("language", ""))}
        self.selected_audio_lang = language or (self.audio_languages[0] if self.audio_languages else "")
        chosen = url or self.audio_urls.get(self.selected_audio_lang, "") or str(hit.get("url", ""))
        if not chosen:
            self.notify("That result has no playable link.")
            return
        if self._active_resolve_job_id:
            self._cancelled_request_ids.add(self._active_resolve_job_id)
        self._home_context_page = self.analysis_page
        self.analysis_url = chosen
        self.audio_only = False
        self.selected_sub_lang = ""
        prov_list = hit.get("providers") or []
        prov_str = " \u00b7 ".join(str(p).strip() for p in prov_list if str(p).strip()) if isinstance(prov_list, list) else str(prov_list or "")
        yr_str = str(hit.get("year") or "").strip()
        self.target = {
            "target_url": chosen,
            "title": str(hit.get("title", "")),
            "poster": str(hit.get("poster", "")),
            "year": "" if yr_str == "0" else yr_str,
            "providers": prov_str,
            "source": str(hit.get("source") or hit.get("type") or ""),
            "audio_languages": list(self.audio_languages),
            "selected_audio_lang": self.selected_audio_lang,
            "selected_sub_lang": "",
        }
        cache_key = f"{chosen}#{self.selected_audio_lang.lower()}"
        cached = self._target_cache.get(cache_key) or self._target_cache.get(chosen)
        self._show_page(self.analysis_page)
        if cached is not None:
            self._active_resolve_job_id = ""
            self.target = dict(cached)
            self._apply_target(self.target)
            self.set_status(f"Ready: {self.target.get('title', '')}")
            self._sync_home_status()
            return
        self.analysis_page.set_loading(True)
        self.analysis_page.name_label.setText(str(hit.get("title", "Resolving...")))
        self.analysis_page.poster.set_url(str(hit.get("poster", "")))
        self.set_status(f"Resolving \u201c{hit.get('title', '')}\u201d...")
        self._begin_thinking(self.analysis_page.thinking, "Resolving stream")
        payload = self._resolve_payload(chosen, self._default_quality())
        self._last_resolve_payload = dict(payload)
        self._active_resolve_job_id = self._submit(payload, "Resolve media")
        self._sync_home_status()

    # --------------------------------------------------------- engine plumbing
    def _submit(self, payload: dict, action_label: str, job_id: Optional[str] = None) -> str:
        payload = dict(payload)
        payload.setdefault("job_id", job_id or str(uuid.uuid4()))
        if self.bridge is None:
            self.notify("Engine is still starting...")
            return str(payload["job_id"])
        self.bridge.submit(payload,
                           lambda response, jid=payload["job_id"], lbl=action_label:
                           self.signals.done.emit(response, jid, lbl),
                           job_id=payload["job_id"])
        return str(payload["job_id"])

    def _begin_thinking(self, card, step: str) -> None:
        self._think_started_at = time.time()
        card.start("", step)

    def _elapsed(self) -> float:
        started = self._think_started_at or time.time()
        return max(0.4, time.time() - started)

    def _on_engine_result(self, response: dict, job_id: str, action_label: str) -> None:
        action = str(response.get("action", ""))
        ok = bool(response.get("ok", False))
        error = str(response.get("error", "")) or "The media engine encountered an issue."
        logs = str(response.get("logs", ""))
        duration = self._elapsed()

        # capabilities/progress/cancel answer outside the standard envelope.
        if not action:
            if "capabilities" in response:
                self.settings_page.set_environment(self.bridge.environment())
                return

        if action == "search" or action_label.startswith("Search"):
            if job_id in self._cancelled_request_ids or (
                self._active_search_job_id and job_id != self._active_search_job_id
            ):
                self._cancelled_request_ids.discard(job_id)
                return
            self._active_search_job_id = ""
            self._finish_thinking(
                self.search_page.thinking, action_label, duration, logs,
                self._steps_for("search", ok, error,
                                [f"Catalogs queried and releases analyzed",
                                 f"[OK] Found {len(self._search_hits(response))} titles ready"],
                                [f"Media engine activated",
                                 f"Search query: \u201c{self.current_query}\u201d"]),
                not ok)
            hits = self._search_hits(response)
            self.results = hits
            self.search_page.set_results(self.current_query, hits)
            self._sync_home_status()
            if ok:
                if self.current_query.strip():
                    self._search_cache[self.current_query.strip().lower()] = list(hits)
                self.set_status(f"{len(hits)} result(s) for \u201c{self.current_query}\u201d")
            else:
                self.set_status(error)
                self.notify(error)
            return

        if action == "resolve" or action_label == "Resolve media":
            if job_id in self._cancelled_request_ids or (
                self._active_resolve_job_id and job_id != self._active_resolve_job_id
            ):
                self._cancelled_request_ids.discard(job_id)
                return
            self._active_resolve_job_id = ""
            self._sync_home_status()
            if not ok:
                self._finish_thinking(
                    self.analysis_page.thinking, action_label, duration, logs,
                    self._steps_for("resolve", False, error, [], []), True)
                self.analysis_page.set_busy(False)
                self.analysis_page.set_error(error)
                self._home_context_page = self.search_page if self.results else self.home_page
                self.set_status(error)
                self.notify(error)
                return
            target = self._normalize_target(dict(response.get("result") or {}))
            self.target = target
            self._apply_target(target)
            t_key = str(target.get("target_url") or self.analysis_url).strip()
            if t_key:
                lang_key = str(target.get("selected_audio_lang") or "").lower().strip()
                if lang_key:
                    self._target_cache[f"{t_key}#{lang_key}"] = dict(target)
                self._target_cache[t_key] = dict(target)
                ep_key = f"{t_key}_S{target.get('selected_season', 1)}_E{target.get('selected_episode', 1)}"
                self._episode_cache[ep_key] = dict(target)
            self._finish_thinking(
                self.analysis_page.thinking, action_label, duration, logs,
                self._steps_for("resolve", True, "",
                                [f"Link analyzed: {target.get('source', 'Media')}",
                                 f"[OK] {len(target.get('available_qualities') or [])} quality option(s) ready",
                                 f"[OK] {target.get('title', 'Media')}"], []),
                False)
            self.set_status(f"Ready: {target.get('title', '')}")
            return

        if action == "download" or action_label.startswith("Download"):
            self._handle_download_result(job_id, response, ok, error, logs, duration)
            return

        if action == "telegram_check":
            self.settings_page.set_telegram_busy(False)
            result = dict(response.get("result") or {})
            if ok and result.get("ok"):
                self.settings_page.set_telegram_result(
                    True, "Session accepted. Private channels are unlocked.")
                self.notify("Telegram connected")
            else:
                detail = str(result.get("error", "")) or error
                self.settings_page.set_telegram_result(False, detail)
            return

        if action == "stream_proxy":
            proxy = str((response.get("result") or {}).get("proxy_url", ""))
            self._launch_player(proxy or self.analysis_url,
                                str(self.target.get("title", "")), logs)
            return

        if action == "igl":
            self.set_status("IGL catalog loaded")
            return

        self.set_status(error if not ok else f"{action_label} finished")

    @staticmethod
    def _search_hits(response: dict) -> list[dict]:
        result = response.get("result") or {}
        hits = result.get("results") or result.get("hits") or []
        return [dict(h) for h in hits] if isinstance(hits, list) else []

    @staticmethod
    def _steps_for(kind: str, ok: bool, error: str,
                   success_extra: list[str], prefix: list[str]) -> list[str]:
        """Client-side step list, mirroring handleEngineResult() on Android."""
        steps = prefix or ["Media engine initialized", f"Executed task: {kind}"]
        if not ok:
            return ["Media engine initialized", f"Executed task: {kind}",
                    f"[ERROR] Execution failed: {error}"]
        return steps + success_extra

    def _finish_thinking(self, thinking, action_label: str, duration: float,
                         logs: str, steps: list[str], is_error: bool) -> None:
        if thinking is None:
            return
        thinking.finish(action_label, duration, steps, logs, is_error)

    # --------------------------------------------------------- target mapping
    def _normalize_target(self, data: dict) -> dict:
        """Engine resolve result -> the view model AnalysisPage consumes."""
        is_series = bool(data.get("is_series"))
        is_playlist = bool(data.get("is_playlist"))
        direct_url = str(data.get("direct_url", "") or data.get("url", "") or "")
        proxy_url = str(data.get("proxy_url", "") or "")
        stream_url = str(data.get("stream_url", "") or "") or proxy_url or direct_url

        qualities = [str(q) for q in (data.get("qualities") or []) if str(q).strip()]
        qualities = self._sort_qualities(qualities)

        quality_urls = {}
        raw_urls = data.get("quality_urls") or {}
        if isinstance(raw_urls, dict):
            for key, value in raw_urls.items():
                if isinstance(value, dict):
                    quality_urls[str(key)] = str(value.get("url", ""))
                else:
                    quality_urls[str(key)] = str(value)

        headers = data.get("stream_headers") or data.get("headers") or {}
        if not isinstance(headers, dict):
            headers = {}

        seasons = []
        for index, season in enumerate(data.get("seasons") or []):
            if not isinstance(season, dict):
                continue
            try:
                seasons.append({"season": int(season.get("season", index + 1)),
                                "episodes": int(season.get("episodes", 1) or 1)})
            except (TypeError, ValueError):
                seasons.append({"season": index + 1, "episodes": 1})

        entries = [dict(e) for e in (data.get("entries") or []) if isinstance(e, dict)]

        can_stream = bool(data.get("can_stream", True))
        media_type = str(data.get("media_type", "video" if can_stream else "file"))

        previous = self.target or {}
        raw_qt = data.get("quality_tracks") or {}
        quality_tracks: dict[str, dict] = {}
        if isinstance(raw_qt, dict):
            for k, v in raw_qt.items():
                if isinstance(v, dict):
                    quality_tracks[str(k)] = dict(v)

        audio_choices_raw = data.get("audio_choices") or data.get("audios") or []
        audio_tracks_list: list[dict] = []
        seen_langs: set[str] = set()
        if isinstance(audio_choices_raw, list):
            for a_item in audio_choices_raw:
                if not isinstance(a_item, dict):
                    continue
                lang = str(a_item.get("language") or "").strip()
                if lang and lang.lower() not in seen_langs:
                    seen_langs.add(lang.lower())
                    u = str(a_item.get("url") or previous.get("target_url") or "")
                    audio_tracks_list.append({"language": lang, "url": u})
                    if u:
                        self.audio_urls[lang] = u
        for lang in (self.audio_languages or []):
            if lang and lang.lower() not in seen_langs:
                seen_langs.add(lang.lower())
                audio_tracks_list.append({"language": lang, "url": self.audio_urls.get(lang, "")})
        sorted_audio = prioritize_audio_choices(audio_tracks_list)
        audio_langs = [str(a["language"]) for a in sorted_audio]
        audio_track_urls = {str(k): str(v) for k, v in (data.get("audio_track_urls") or {}).items()} if isinstance(data.get("audio_track_urls"), dict) else {}
        audio_track_formats = {str(k): str(v) for k, v in (data.get("audio_track_formats") or {}).items()} if isinstance(data.get("audio_track_formats"), dict) else {}

        eff_audio_lang = (
            self.selected_audio_lang
            or str(data.get("selected_audio_lang") or "")
            or (audio_langs[0] if audio_langs else "")
        )
        self.audio_languages = audio_langs
        if eff_audio_lang:
            self.selected_audio_lang = eff_audio_lang

        prov_raw = data.get("providers")
        if isinstance(prov_raw, list):
            prov_str = " \u00b7 ".join(str(p).strip() for p in prov_raw if str(p).strip())
        else:
            prov_str = str(prov_raw or previous.get("providers") or "").strip()
        year_val = str(data.get("year") or previous.get("year") or "").strip()
        if year_val == "0":
            year_val = ""
        sub_tracks = [
            dict(t) for t in (data.get("subtitle_tracks") or [])
            if isinstance(t, dict) and not t.get("auto")
        ]
        if not sub_tracks and previous.get("subtitle_tracks"):
            sub_tracks = [dict(t) for t in previous.get("subtitle_tracks", []) if not t.get("auto")]

        return {
            "url": str(data.get("target_url", "") or previous.get("target_url", "") or direct_url),
            "target_url": str(data.get("target_url", "") or previous.get("target_url", "")),
            "direct_stream_url": direct_url,
            "proxy_url": proxy_url,
            "stream_url": stream_url,
            "title": str(data.get("title", "") or previous.get("title", "")),
            "source": str(data.get("source", "") or ("TV Series" if is_series
                                                     else "Playlist" if is_playlist else "Media")),
            "poster": str(data.get("poster", "") or previous.get("poster", "")),
            "available_qualities": qualities,
            "quality_urls": quality_urls,
            "quality_tracks": quality_tracks,
            "video_url": str(data.get("video_url", "") or ""),
            "audio_url": str(data.get("audio_url", "") or ""),
            "fallback_url": str(data.get("fallback_url", "") or ""),
            "video_format": str(data.get("video_format", "") or ""),
            "audio_format": str(data.get("audio_format", "") or ""),
            "fallback_format": str(data.get("fallback_format", "") or ""),
            "stream_headers": {str(k): str(v) for k, v in headers.items()},
            "is_series": is_series,
            "is_playlist": is_playlist,
            "seasons": seasons,
            "selected_season": int(data.get("season") or data.get("selected_season")
                                   or previous.get("selected_season") or 1),
            "selected_episode": int(data.get("episode") or data.get("selected_episode")
                                    or previous.get("selected_episode") or 1),
            "entries": entries,
            "total_count": int(data.get("total_count") or len(entries) or 0),
            "can_stream": can_stream,
            "media_type": media_type,
            "audio_tracks": sorted_audio,
            "audio_languages": audio_langs,
            "audio_track_urls": audio_track_urls or dict(previous.get("audio_track_urls") or {}),
            "audio_track_formats": audio_track_formats or dict(previous.get("audio_track_formats") or {}),
            "selected_audio_lang": eff_audio_lang,
            "subtitle_tracks": sub_tracks,
            "selected_sub_lang": self.selected_sub_lang,
            "torrent_sources": data.get("torrent_sources") or {},
            "quality": str(data.get("quality", "")),
            "year": year_val,
            "providers": prov_str,
        }

    def _sort_qualities(self, qualities: list[str]) -> list[str]:
        """Rank quality options descending just like MainActivity.kt."""
        return sort_quality_labels(qualities)

    def _apply_target(self, target: dict) -> None:
        requested = self._default_quality()
        preferred = self._pick_quality(requested, target)
        self.selected_quality = preferred
        spec = resolve_track_for_quality(
            preferred,
            target.get("quality_tracks") or {},
            target.get("quality_urls") or {},
            str(target.get("direct_stream_url") or ""),
            target,
        )
        if spec.get("url"):
            target["direct_stream_url"] = spec["url"]
            if not target.get("proxy_url"):
                target["stream_url"] = spec["url"]
        for k in ("video_url", "audio_url", "fallback_url", "video_format", "audio_format", "fallback_format"):
            target[k] = spec.get(k, "") or target.get(k, "")
        self.analysis_page.set_busy(False)
        self.analysis_page.set_target(target, preferred, self.audio_only)
        self._update_location_hint()

    def _pick_quality(self, requested: str, target: dict) -> str:
        if self.audio_only:
            if requested and requested != "Ask each time":
                match = match_quality_key(requested, AUDIO_QUALITIES)
                if match:
                    return str(match)
            return AUDIO_QUALITIES[0]
        keys = [str(k) for k in (target.get("available_qualities") or [])]
        if not keys:
            return requested if requested != "Ask each time" else "Best Available"
        if requested and requested != "Ask each time":
            match = match_quality_key(requested, keys)
            if match:
                return str(match)
        return keys[0]

    def _update_location_hint(self) -> None:
        self.analysis_page.set_size_hint(f"Saves to {self.download_dir()}")

    def _default_quality(self) -> str:
        if self.audio_only:
            configured = str(self.store.get("default_audio_quality", "Ask each time"))
            if configured == "Ask each time":
                return "Ask each time"
            return configured if configured in AUDIO_QUALITIES else "Best Audio (320kbps)"
        configured = str(self.store.get("default_video_quality", "Ask each time"))
        if configured == "Ask each time":
            return "Ask each time"
        return configured if configured in VIDEO_QUALITY_DEFAULTS else "Best Available"

    # ------------------------------------------------------- analysis actions
    def on_quality_changed(self, quality: str) -> None:
        if not quality or quality == self.selected_quality:
            return
        self.selected_quality = quality
        self.target["selected_quality"] = quality
        spec = resolve_track_for_quality(
            quality,
            self.target.get("quality_tracks") or {},
            self.target.get("quality_urls") or {},
            str(self.target.get("direct_stream_url") or ""),
        )
        if spec.get("url"):
            self.target["direct_stream_url"] = spec["url"]
            if not self.target.get("proxy_url"):
                self.target["stream_url"] = spec["url"]
        for k in ("video_url", "audio_url", "fallback_url", "video_format", "audio_format", "fallback_format"):
            self.target[k] = spec.get(k, "")
        self.analysis_page.set_target(self.target, quality, self.audio_only)
        self._update_location_hint()

    def on_audio_only_changed(self, audio_only: bool) -> None:
        if audio_only == self.audio_only:
            return
        self.audio_only = audio_only
        self.analysis_page.set_audio_only(audio_only)
        preferred = self._pick_quality(self._default_quality(), self.target)
        self.selected_quality = preferred
        spec = resolve_track_for_quality(
            preferred,
            self.target.get("quality_tracks") or {},
            self.target.get("quality_urls") or {},
            str(self.target.get("direct_stream_url") or ""),
        )
        if spec.get("url"):
            self.target["direct_stream_url"] = spec["url"]
            if not self.target.get("proxy_url"):
                self.target["stream_url"] = spec["url"]
        for k in ("video_url", "audio_url", "fallback_url", "video_format", "audio_format", "fallback_format"):
            self.target[k] = spec.get(k, "")
        self.analysis_page.set_target(self.target, preferred, audio_only)
        self._update_location_hint()

    def on_season_selected(self, season: int) -> None:
        self.target["selected_season"] = season
        self.target["selected_episode"] = 1
        t_url = str(self.target.get("target_url") or self.target.get("url") or self.analysis_url)
        cached = self._episode_cache.get(f"{t_url}_S{season}_E1")
        if cached is not None:
            self.target = dict(cached)
            self._apply_target(self.target)
            return
        self._re_resolve("season", season)

    def on_episode_selected(self, episode: int) -> None:
        season = int(self.target.get("selected_season") or 1)
        self.target["selected_episode"] = episode
        t_url = str(self.target.get("target_url") or self.target.get("url") or self.analysis_url)
        cached = self._episode_cache.get(f"{t_url}_S{season}_E{episode}")
        if cached is not None:
            self.target = dict(cached)
            self._apply_target(self.target)
            return
        self._re_resolve("episode", episode)

    def on_audio_track_selected(self, language: str) -> None:
        if not language:
            return
        self.selected_audio_lang = language
        self.target["selected_audio_lang"] = language
        mapped_audio_url = str((self.target.get("audio_track_urls") or {}).get(language) or "")
        if mapped_audio_url and self.target.get("video_url"):
            self.target["audio_url"] = mapped_audio_url
            self.target["title"] = _with_language_suffix(_clean_language_suffix(self.target.get("title", "")), language)
            self.analysis_page.set_target(self.target, self.selected_quality, self.audio_only)
            self._update_location_hint()
            self.notify(f"Audio: {language}")
            return

        new_url = self.audio_urls.get(language) or str(self.target.get("target_url") or self.target.get("url") or self.analysis_url)
        if not new_url:
            return
        if self._active_resolve_job_id:
            self._cancelled_request_ids.add(self._active_resolve_job_id)
        self.analysis_page.set_busy(True)
        self.set_status(f"Switching audio to {language}...")
        self._begin_thinking(self.analysis_page.thinking, f"Resolving {language} audio")
        payload = self._resolve_payload(new_url, self.selected_quality)
        payload["audio_lang"] = language
        if self.target.get("is_series"):
            payload["season"] = int(self.target.get("selected_season") or 1)
            payload["episode"] = int(self.target.get("selected_episode") or 1)
        self._active_resolve_job_id = self._submit(payload, "Resolve media")
        self._sync_home_status()

    def on_subtitle_selected(self, label_choice: str) -> None:
        if not self.target:
            return
        if not label_choice or label_choice.lower() == "off":
            self.selected_sub_lang = ""
            self.target["selected_sub_lang"] = ""
            return
        matched = next(
            (t for t in (self.target.get("subtitle_tracks") or [])
             if not t.get("auto") and (
                 str(t.get("label") or "").lower() == label_choice.lower()
                 or str(t.get("lang") or "").lower() == label_choice.lower()
             )),
            None,
        )
        lang_code = str((matched or {}).get("lang") or label_choice)
        self.selected_sub_lang = lang_code
        self.target["selected_sub_lang"] = lang_code

    def _re_resolve(self, scope: str, value: int) -> None:
        url = str(self.target.get("target_url") or self.target.get("url") or self.analysis_url)
        if not url:
            return
        if self._active_resolve_job_id:
            self._cancelled_request_ids.add(self._active_resolve_job_id)
        self.analysis_page.set_busy(True)
        self.set_status(f"Switching {scope} to {value}...")
        self._begin_thinking(self.analysis_page.thinking, f"Fetching {scope} {value}")
        payload = self._resolve_payload(url, self.selected_quality)
        for other in ("season", "episode"):
            current = self.target.get(f"selected_{other}")
            if current and other != scope:
                payload[other] = int(current)
        self._active_resolve_job_id = self._submit(payload, "Resolve media")
        self._sync_home_status()

    def on_playlist_item_selected(self, entry: dict) -> None:
        url = str(entry.get("url", ""))
        if not url:
            return
        self.audio_languages = []
        self.audio_urls = {}
        self.selected_audio_lang = ""
        self.analysis_url = url
        self.start_analysis(url)

    # ------------------------------------------------------------- downloading
    def start_download(self) -> None:
        if not self.target:
            self.notify("Nothing to download yet.")
            return
        if self.target.get("is_series"):
            dlg = SeriesDownloadDialog(
                _clean_show_title(str(self.target.get("title") or "TV Series")),
                int(self.target.get("selected_season") or 1),
                int(self.target.get("selected_episode") or 1),
                self,
            )
            if dlg.exec() != SeriesDownloadDialog.Accepted or not dlg.chosen_scope:
                return
            self.download_scope = dlg.chosen_scope
        else:
            self.download_scope = "episode"

        tracks = self.target.get("audio_tracks") or []
        if len(tracks) > 1 and not self.selected_audio_lang:
            adlg = AudioSelectDialog(tracks, self.selected_audio_lang, self)
            if adlg.exec() != AudioSelectDialog.Accepted or not adlg.selected_track:
                return
            self.on_audio_track_selected(str(adlg.selected_track.get("language") or ""))
            return

        payload = self._download_payload()
        job = self._create_job(payload)
        job["payload"] = dict(payload)
        self.jobs[job["id"]] = job
        payload["job_id"] = job["id"]
        self._render_jobs()
        self._select_nav(1)
        self.set_status(f"Downloading {job['title']}...")
        self.notify(f"Download queued: {job['title']}")
        self._submit(payload, f"Download: {job['title']}", job_id=job["id"])

    def _download_payload(self) -> dict:
        target = self.target
        is_audio = self.audio_only
        out_dir = self.download_dir()
        if self.bridge and self.bridge.dl is not None:
            try:
                self.bridge.dl.DEFAULT_DIR = out_dir
            except Exception:
                pass
        engine_url = str(target.get("target_url") or target.get("url") or self.analysis_url)
        quality = "audio" if is_audio else (
            "Best" if "ask" in self.selected_quality.lower() else self.selected_quality)

        custom_title = None
        if target.get("is_series"):
            s_num = int(target.get("selected_season") or 1)
            base_show = _clean_show_title(str(target.get("title") or "Series"))
            if self.download_scope == "season":
                custom_title = f"{base_show} Season {s_num}"
            elif self.download_scope == "series":
                custom_title = f"{base_show} Complete Series"

        payload: dict = {
            "action": "download",
            "url": engine_url,
            "scope": self.download_scope,
            "title": custom_title or _final_title(target, is_audio, self.selected_audio_lang),
            "quality": quality,
            "audio_only": is_audio,
            "target_dir": out_dir,
            "cache_dir": self.cache_dir(),
        }
        if self.selected_audio_lang:
            payload["audio_lang"] = self.selected_audio_lang
        if not is_audio and self.selected_sub_lang and self.selected_sub_lang.lower() != "off":
            sub_match = next(
                (t for t in (target.get("subtitle_tracks") or [])
                 if not t.get("auto") and (
                     str(t.get("lang") or "").lower() == self.selected_sub_lang.lower()
                     or str(t.get("label") or "").lower() == self.selected_sub_lang.lower()
                 )),
                None,
            )
            if sub_match and sub_match.get("url"):
                payload["subtitle_lang"] = str(sub_match.get("lang") or self.selected_sub_lang)
                payload["subtitle_url"] = str(sub_match.get("url") or "")
                payload["subtitle_ext"] = str(sub_match.get("ext") or "srt")

        is_batch = self.download_scope in ("season", "series")
        if not is_batch and "youtube" not in engine_url.lower() and "youtu.be" not in engine_url.lower():
            q_mapped = str((target.get("quality_urls") or {}).get(self.selected_quality) or "")
            direct = q_mapped or str(target.get("direct_stream_url") or engine_url)
            if direct and "127.0.0.1" not in direct and direct != engine_url and "googlevideo.com" not in direct:
                payload["stream_url"] = direct

        headers = dict(target.get("stream_headers") or {})
        if headers:
            payload["headers"] = headers
        if target.get("is_series"):
            payload["season"] = int(target.get("selected_season") or 1)
            payload["episode"] = int(target.get("selected_episode") or 1)

        g_cookies = str(self.store.get("google_cookies", "") or "").strip()
        if g_cookies:
            payload["cookie"] = g_cookies

        telegram = self._telegram_config()
        if telegram:
            payload["telegram"] = telegram
        return payload

    def _telegram_config(self) -> dict:
        api_id = str(self.store.get("telegram_api_id", "") or "").strip()
        api_hash = str(self.store.get("telegram_api_hash", "") or "").strip()
        session = str(self.store.get("telegram_session", "") or "").strip()
        if session:
            return {"api_id": api_id, "api_hash": api_hash, "session": _pad_base64(session)}
        return {}

    def _create_job(self, payload: dict) -> dict:
        title = str(payload.get("title") or "Download")
        is_audio = bool(payload.get("audio_only"))
        return {
            "id": str(uuid.uuid4()),
            "title": title,
            "detail": (f"{payload.get('quality', '')} \u00b7 Audio" if is_audio
                       else f"{payload.get('quality', '')} \u00b7 Video"),
            "source": str(self.target.get("source", "")),
            "poster": str(self.target.get("poster", "")),
            "status": "Downloading",
            "progress": 0.0,
            "speed": "Connecting...",
            "eta": "--",
            "downloaded": "Starting...",
            "total": "--",
            "path": "",
            "started_at": time.time(),
        }

    def _handle_download_result(self, job_id: str, response: dict, ok: bool,
                                error: str, logs: str, duration: float) -> None:
        job = self.jobs.get(job_id)
        if job is None:
            return
        result = dict(response.get("result") or {})
        cancelled = bool(result.get("cancelled")) or job.get("status") == "Cancelled"
        if cancelled:
            job["status"] = "Cancelled"
            job["speed"] = "--"
            self.notify(f"Cancelled: {job['title']}")
            self._render_jobs()
            return
        if not ok:
            job["status"] = "Failed"
            job["detail"] = error
            job["error_log"] = logs or error
            job["speed"] = "--"
            self.notify(f"Failed: {job['title']}")
            self.set_status(error)
            self._render_jobs()
            return

        raw_path = str(result.get("path") or job.get("path") or "").strip()
        started_at = float(job.get("started_at") or 0.0)
        verified_paths: list[str] = []
        if raw_path:
            rp = Path(raw_path)
            if rp.is_file() and rp.stat().st_size > 0:
                verified_paths.append(str(rp))
            elif rp.is_dir():
                scanned = self.store.scan_folder(str(rp), limit=200)
                recent = [e["path"] for e in scanned if (e.get("finished_at") or 0) >= started_at - 15]
                verified_paths.extend(recent or [e["path"] for e in scanned])

        if not verified_paths:
            # Fallback scan in download_dir for files created/modified during this job
            scanned_root = self.store.scan_folder(self.download_dir(), limit=50)
            for entry in scanned_root:
                ep = str(entry.get("path") or "")
                mtime = float(entry.get("finished_at") or 0)
                if ep and mtime >= max(0.0, started_at - 5.0):
                    verified_paths.append(ep)
                    break

        if not verified_paths:
            err_detail = error if error != "The media engine encountered an issue." else ""
            msg = err_detail or "Download finished without creating an output file."
            job["status"] = "Failed"
            job["detail"] = msg
            job["error_log"] = logs or msg
            job["speed"] = "--"
            self.notify(f"Output file missing: {job['title']}")
            self.set_status(msg)
            self._render_jobs()
            return

        primary_path = verified_paths[0]
        job["status"] = "Complete"
        job["path"] = primary_path
        job["progress"] = 100.0
        job["speed"] = "Done"
        job["eta"] = "--"
        job["downloaded"] = "Done"
        job["total"] = "Done"
        job["quality"] = str(result.get("quality", job.get("detail", "")))
        for vp in verified_paths:
            p_obj = Path(vp)
            rec = {
                "title": job.get("title", p_obj.stem) if len(verified_paths) == 1 else p_obj.stem,
                "path": vp,
                "source": job.get("source", ""),
                "detail": job.get("detail", ""),
                "poster": job.get("poster", ""),
            }
            if len(verified_paths) > 1:
                rec["paths"] = list(verified_paths)
            self.store.add_history(rec)
        if self.store.get("notifications", True):
            self.notify(f"Downloaded: {Path(primary_path).name}")
        if self.store.get("open_folder_when_done", False) and primary_path:
            from ..platform_adapter import reveal_in_folder
            reveal_in_folder(primary_path)
        self.set_status(f"Saved {Path(primary_path).name}")
        self._render_jobs(refresh_library=True)

    def start_stream(self) -> None:
        if not self.target:
            self.notify("No stream link to play.")
            return
        spec = resolve_track_for_quality(
            self.selected_quality,
            self.target.get("quality_tracks") or {},
            self.target.get("quality_urls") or {},
            str(self.target.get("direct_stream_url") or self.target.get("stream_url") or self.target.get("proxy_url") or ""),
            self.target,
        )
        eff_url = str(spec.get("url") or self.target.get("proxy_url") or self.target.get("stream_url") or "")
        if not eff_url and not (spec.get("video_url") and spec.get("audio_url")):
            self.notify("No stream link to play.")
            return

        display_title = (
            f"{_clean_show_title(str(self.target.get('title') or 'Stream'))} "
            f"S{self.target.get('selected_season', 1)}E{self.target.get('selected_episode', 1)}"
            if self.target.get("is_series")
            else str(self.target.get("title") or "Stream")
        )
        player_key = str(self.store.get("streaming_player", "arc_player") or "arc_player")
        if player_key == "arc_player":
            player_target = {
                "url": eff_url,
                "headers": dict(self.target.get("stream_headers") or {}),
                "title": display_title,
                "video_url": spec.get("video_url", ""),
                "audio_url": spec.get("audio_url", ""),
                "fallback_url": spec.get("fallback_url", ""),
                "video_format": spec.get("video_format", ""),
                "audio_format": spec.get("audio_format", ""),
                "fallback_format": spec.get("fallback_format", ""),
                "is_audio_only": self.audio_only,
                "current_quality": self.selected_quality,
                "available_qualities": list(self.target.get("available_qualities") or []),
                "quality_tracks": dict(self.target.get("quality_tracks") or {}),
                "quality_urls": dict(self.target.get("quality_urls") or {}),
                "target_url": str(self.target.get("target_url") or self.analysis_url),
                "audio_tracks": list(self.target.get("audio_tracks") or []),
                "audio_track_urls": dict(self.target.get("audio_track_urls") or {}),
                "audio_track_formats": dict(self.target.get("audio_track_formats") or {}),
                "selected_audio_lang": self.selected_audio_lang,
                "subtitle_tracks": list(self.target.get("subtitle_tracks") or []),
                "selected_sub_lang": self.selected_sub_lang,
                "is_series": bool(self.target.get("is_series")),
                "selected_season": int(self.target.get("selected_season") or 1),
                "selected_episode": int(self.target.get("selected_episode") or 1),
            }
            dlg = ArcPlayerDialog(self.bridge, player_target, self)
            dlg.exec()
            return

        if "127.0.0.1" in eff_url or (spec.get("video_url") and spec.get("audio_url")):
            from ..platform_adapter import play_stream
            v_target = str(spec.get("video_url") or eff_url)
            a_target = str(spec.get("audio_url") or "")
            ok, msg = play_stream(
                v_target,
                v_target,
                display_title,
                audio_url=a_target,
                headers=self.target.get("stream_headers") or {},
                prefer_vlc=(player_key == "vlc"),
            )
            self.set_status(msg)
            self.notify(msg)
            return

        self.set_status("Starting local stream proxy...")
        self._begin_thinking(self.analysis_page.thinking, "Starting local proxy")
        self._submit({"action": "stream_proxy", "url": eff_url,
                      "headers": self.target.get("stream_headers") or {}}, "Stream")

    def _launch_player(self, url: str, title: str, logs: str = "") -> None:
        from ..platform_adapter import play_stream
        player_key = str(self.store.get("streaming_player", "arc_player") or "arc_player")
        prefer_vlc = bool(self.store.get("prefer_vlc", True)) or player_key == "vlc"
        ok, message = play_stream(url, url, title, prefer_vlc=prefer_vlc)
        self._finish_thinking(
            self.analysis_page.thinking, "Stream", self._elapsed(), logs,
            self._steps_for("stream_proxy", ok, message, ["Player launched"], []), not ok)
        self.set_status(message)
        self.notify(message)

    def copy_direct_link(self) -> None:
        url = str(self.target.get("stream_url", ""))
        if not url:
            self.notify("No direct link available.")
            return
        QApplication.clipboard().setText(url)
        self.notify("Direct link copied")

    # ------------------------------------------------------------ job control
    def pause_job(self, job_id: str) -> None:
        self.bridge.pause(job_id)
        self._set_job_status(job_id, "Paused")
        self.notify("Download paused")

    def resume_job(self, job_id: str) -> None:
        self.bridge.resume(job_id)
        self._set_job_status(job_id, "Downloading")
        self.notify("Download resumed")

    def cancel_job(self, job_id: str) -> None:
        self.bridge.cancel(job_id)
        self._set_job_status(job_id, "Cancelled")
        self.notify("Download cancelled")

    def dismiss_job(self, job_id: str) -> None:
        self.jobs.pop(job_id, None)
        self._render_jobs()

    def retry_job(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job or not job.get("payload"):
            return
        payload = dict(job["payload"])
        new_id = str(uuid.uuid4())
        payload["job_id"] = new_id
        job["id"] = new_id
        job["status"] = "Downloading"
        job["progress"] = 0.0
        job["speed"] = "Connecting..."
        job["downloaded"] = "Starting..."
        job["error_log"] = ""
        job["started_at"] = time.time()
        self.jobs.pop(job_id, None)
        self.jobs[new_id] = job
        self._render_jobs()
        self._submit(payload, f"Download: {job['title']}", job_id=new_id)
        self.notify(f"Retrying: {job['title']}")

    def _set_job_status(self, job_id: str, status: str) -> None:
        job = self.jobs.get(job_id)
        if job:
            job["status"] = status
            job["speed"] = "--" if status in ("Paused", "Cancelled") else job.get("speed", "--")
            self._render_jobs()

    def _render_jobs(self, refresh_library: bool = False) -> None:
        ordered = sorted(self.jobs.values(), key=lambda j: j.get("started_at", 0), reverse=True)
        self.activity_page.set_jobs(ordered)
        self._sync_home_status()
        if refresh_library:
            self._refresh_library()

    def copy_job_logs(self, job_id: str) -> None:
        job = self.jobs.get(job_id) or {}
        text = str(job.get("error_log") or job.get("detail") or "")
        if text:
            QApplication.clipboard().setText(text)
            self.notify("Error logs copied")

    def _library_entries(self) -> list[dict]:
        entries = self.store.history()
        seen = {str(e.get("path")) for e in entries}
        for extra in self.store.scan_folder(self.download_dir()):
            if str(extra.get("path")) not in seen:
                entries.append(extra)
        entries.sort(key=lambda e: e.get("finished_at", 0) or 0, reverse=True)
        return entries

    def _discover_local_episodes(self, file_path: Path) -> tuple[list[dict], int]:
        import re as _re
        media_exts = VIDEO_EXTENSIONS | {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".wav", ".opus"}
        target_str = str(file_path.resolve())
        recorded: list[str] = []
        for entry in self.store.history(only_existing=True):
            e_paths = entry.get("paths")
            if isinstance(e_paths, list) and len(e_paths) > 1:
                resolved_list = [str(Path(x).resolve()) for x in e_paths if x and Path(x).is_file()]
                if target_str in resolved_list or str(entry.get("path") or "") == str(file_path):
                    recorded = resolved_list
                    break

        siblings: list[str] = []
        parent = file_path.parent
        dl_root = str(Path(self.download_dir()).resolve())
        generic_dirs = {"", "download", "downloads", "movies", "music", "videos", "arc"}
        if parent.is_dir() and str(parent.resolve()) != dl_root and parent.name.strip().lower() not in generic_dirs:
            def _nat_key(p: Path) -> list:
                return [int(c) if c.isdigit() else c.lower() for c in _re.split(r"(\d+)", p.name)]

            if _re.match(r"^Season\s*\d+$", parent.name.strip(), flags=_re.IGNORECASE):
                root = parent.parent
                if root.is_dir() and str(root.resolve()) != dl_root and root.name.strip().lower() not in generic_dirs:
                    s_dirs = sorted(
                        [d for d in root.iterdir() if d.is_dir() and _re.match(r"^Season\s*\d+$", d.name.strip(), flags=_re.IGNORECASE)],
                        key=_nat_key,
                    ) or [parent]
                else:
                    s_dirs = [parent]
                for s_dir in s_dirs:
                    siblings.extend(
                        str(f.resolve())
                        for f in sorted((x for x in s_dir.iterdir() if x.is_file() and x.suffix.lower() in media_exts), key=_nat_key)
                    )
            else:
                siblings = [
                    str(f.resolve())
                    for f in sorted((x for x in parent.iterdir() if x.is_file() and x.suffix.lower() in media_exts), key=_nat_key)
                ]

        ordered = recorded if (len(recorded) > 1 and len(siblings) <= len(recorded)) else siblings
        if len(ordered) <= 1:
            return [], 0
        if target_str not in ordered:
            ordered = ordered + [target_str]
        items: list[dict] = []
        for idx, ep in enumerate(ordered):
            ep_file = Path(ep)
            clean_lbl = _re.sub(r"\s*\[[^\]]+\]\s*$", "", ep_file.stem).strip() or ep_file.stem
            items.append({
                "id": ep,
                "title": clean_lbl,
                "url": ep,
                "is_local": True,
                "index": idx,
            })
        cur_idx = next((i for i, it in enumerate(items) if it["url"] == target_str), 0)
        return items, cur_idx

    def open_path(self, path: str) -> None:
        if not path:
            return
        from ..platform_adapter import open_path as open_with_os
        p = Path(path)
        if not p.exists():
            self.notify("That file is no longer on disk.")
            self.store.remove_history(path)
            self._refresh_library()
            return
        ext = p.suffix.lower()
        is_audio = ext in {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".wav", ".opus"}
        is_media = is_audio or ext in VIDEO_EXTENSIONS
        player_key = str(self.store.get("streaming_player", "arc_player") or "arc_player")
        if is_media and player_key == "arc_player":
            ep_entries, ep_idx = self._discover_local_episodes(p)
            dlg = ArcPlayerDialog(
                self.bridge,
                {
                    "url": str(p),
                    "title": p.stem,
                    "is_audio_only": is_audio,
                    "download_file_path": str(p),
                    "is_playlist": len(ep_entries) > 1,
                    "playlist_entries": ep_entries,
                    "selected_playlist_index": ep_idx,
                },
                self,
            )
            dlg.exec()
            return
        if not open_with_os(path):
            self.notify("Could not open that file.")

    def reveal_path(self, path: str) -> None:
        from ..platform_adapter import reveal_in_folder, open_path as open_with_os
        if path and Path(path).exists():
            reveal_in_folder(path)
        else:
            open_with_os(self.download_dir())

    def delete_file(self, path: str) -> None:
        if not path or not Path(path).exists():
            self.store.remove_history(path)
            self._refresh_library()
            return
        answer = QMessageBox.question(
            self, "Delete file", f"Delete this file from disk?\n\n{path}",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            Path(path).unlink()
            self.store.remove_history(path)
            self.notify("File deleted")
        except Exception as error:
            self.notify(f"Could not delete: {error}")
        self._refresh_library()

    # ---------------------------------------------------------------- library
    def _refresh_library(self) -> None:
        entries = self._library_entries()
        self.library_page.set_entries(entries, self.download_dir())
        self.home_page.set_recent(entries, self.open_path, self.reveal_path, self.delete_file)

    # ---------------------------------------------------------------- settings
    def browse_download_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", self.download_dir())
        if not folder:
            return
        self.store.set("download_path", folder)
        self.settings_page.set_download_path(folder)
        self._refresh_library()
        self.notify(f"Downloads now save to {folder}")

    def install_accelerator(self, key: str) -> None:
        packages = {
            "aria2c": ("aria2.aria2", "aria2c"),
            "ffmpeg": ("Gyan.FFmpeg", "FFmpeg"),
            "vlc": ("VideoLAN.VLC", "VLC"),
        }
        key = key.lower()
        package = packages.get(key)
        if package is None or key in self._installer_processes:
            return
        package_id, display = package
        if sys.platform != "win32":
            self.settings_page.set_installer_state(key, "Windows only", error=True)
            self.notify("Windows package installers are unavailable in Winlator/Linux.")
            return

        process = QProcess(self)
        process.setProcessChannelMode(QProcess.MergedChannels)
        output: list[str] = []
        process.readyReadStandardOutput.connect(
            lambda p=process, out=output: out.append(bytes(p.readAllStandardOutput()).decode("utf-8", "replace")))
        process.finished.connect(
            lambda code, _status, k=key, p=process: self._installer_finished(k, p, code))
        process.errorOccurred.connect(
            lambda _error, k=key, p=process: self._installer_failed(k, p))
        self._installer_processes[key] = (process, output, display)
        self.settings_page.set_installer_state(key, "Installing…", busy=True)
        process.start("winget", [
            "install", "--id", package_id, "--exact", "--silent",
            "--accept-source-agreements", "--accept-package-agreements",
        ])

    def _installer_finished(self, key: str, process: QProcess, exit_code: int) -> None:
        entry = self._installer_processes.pop(key, None)
        if entry is None:
            return
        _, output, display = entry
        environment = self.bridge.environment()
        self.settings_page.set_environment(environment)
        installed = bool(environment.get("vlc")) if key == "vlc" else bool(
            (environment.get("accelerators", {}) or {}).get(key))
        if exit_code == 0 and installed:
            self.notify(f"{display} installed.")
        else:
            detail = " ".join("".join(output).split())[-180:]
            status = "Install failed" + (f": {detail}" if detail else ".")
            self.settings_page.set_installer_state(key, status, error=True)
            self.notify(status)
        process.deleteLater()

    def _installer_failed(self, key: str, process: QProcess) -> None:
        entry = self._installer_processes.pop(key, None)
        if entry is None:
            return
        _, _output, display = entry
        self.settings_page.set_installer_state(
            key, "winget missing (Windows App Installer required)", error=True)
        self.notify(f"Could not install {display}: winget is not available in this environment.")
        process.deleteLater()

    def save_telegram_credentials(self, api_id: str, api_hash: str, session: str) -> None:
        padded = _pad_base64(session) if session else ""
        self.store.update({"telegram_api_id": api_id, "telegram_api_hash": api_hash,
                           "telegram_session": padded})
        self.settings_page.set_telegram(
            api_id, api_hash, session,
            str(self.store.get("telegram_user", "")),
            str(self.store.get("telegram_phone", "")),
        )
        self.notify("Telegram credentials saved")

    def open_player_dialog(self) -> None:
        from ..platform_adapter import find_vlc
        cur = str(self.store.get("streaming_player", "arc_player") or "arc_player")
        dlg = StreamingPlayerDialog(cur, find_vlc() or "", self)
        if dlg.exec() == StreamingPlayerDialog.Accepted:
            self.store.set("streaming_player", dlg.chosen_key)
            self.store.set("prefer_vlc", dlg.chosen_key == "vlc")
            self.settings_page.set_streaming_player_name(self._player_display_name())
            self.notify(f"Streaming player: {self._player_display_name()}")

    def open_telegram_login(self) -> None:
        dlg = TelegramLoginDialog(
            self.bridge,
            str(self.store.get("telegram_api_id", "")),
            str(self.store.get("telegram_api_hash", "")),
            str(self.store.get("telegram_session", "")),
            self,
        )
        if dlg.exec() == TelegramLoginDialog.Accepted and dlg.result_creds:
            c = dlg.result_creds
            self.store.update({
                "telegram_api_id": c.get("api_id", ""),
                "telegram_api_hash": c.get("api_hash", ""),
                "telegram_session": _pad_base64(c.get("session", "")),
                "telegram_user": c.get("user", ""),
                "telegram_phone": c.get("phone", ""),
            })
            self.settings_page.set_telegram(
                c.get("api_id", ""),
                c.get("api_hash", ""),
                c.get("session", ""),
                c.get("user", ""),
                c.get("phone", ""),
            )
            self.notify(f"Telegram connected: {c.get('user') or 'Account'}")

    def logout_telegram(self) -> None:
        api_id = str(self.store.get("telegram_api_id", ""))
        api_hash = str(self.store.get("telegram_api_hash", ""))
        sess = str(self.store.get("telegram_session", ""))
        self.bridge.submit(
            {"action": "telegram_logout", "api_id": api_id, "api_hash": api_hash, "session": sess},
            lambda _res: None,
        )
        self.store.update({
            "telegram_session": "",
            "telegram_user": "",
            "telegram_phone": "",
        })
        self.settings_page.set_telegram(api_id, api_hash, "", "", "")
        self.notify("Telegram signed out")

    def open_google_auth_dialog(self) -> None:
        dlg = GoogleYouTubeDialog(
            str(self.store.get("google_account_email", "")),
            str(self.store.get("google_cookies", "")),
            self,
        )
        if dlg.exec() == GoogleYouTubeDialog.Accepted:
            self.store.update({
                "google_account_email": dlg.result_email,
                "google_cookies": dlg.result_cookies,
            })
            has_c = bool(dlg.result_cookies.strip())
            self.settings_page.set_google_account(dlg.result_email, has_c)
            self.notify("YouTube cookies updated" if has_c else "YouTube cookies cleared")

    def disconnect_google_account(self) -> None:
        self.store.update({"google_account_email": "", "google_cookies": ""})
        self.settings_page.set_google_account("", False)
        self.notify("Google account disconnected")

    def open_about_dialog(self) -> None:
        AboutFeaturesDialog(__version__, self).exec()

    def test_telegram(self, api_id: str, api_hash: str, session: str) -> None:
        if not (api_id and api_hash and session):
            self.settings_page.set_telegram_result(
                False, "Fill in API ID, API hash and session first.")
            return
        self.settings_page.set_telegram_busy(True)
        clean_sess = re.sub(r'\s+', '', session)
        self._submit({"action": "telegram_check", "api_id": api_id, "api_hash": api_hash,
                      "session": _pad_base64(clean_sess)}, "Check Telegram session")

    # ------------------------------------------------------------------ polls
    def _start_polling(self) -> None:
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(POLL_INTERVAL_MS)
        self.poll_timer.timeout.connect(self._poll_progress)
        self.poll_timer.start()

        self.think_timer = QTimer(self)
        self.think_timer.setInterval(THINK_TICK_MS)
        self.think_timer.timeout.connect(self._tick_thinking)
        self.think_timer.start()

    def _active_jobs(self) -> list[str]:
        return [job_id for job_id, job in self.jobs.items()
                if str(job.get("status")) not in ("Complete", "Failed", "Cancelled")]

    def _poll_progress(self) -> None:
        active = self._active_jobs()
        if not active or self.bridge is None or self.bridge.dl is None:
            return
        try:
            snapshots = self.bridge.progress()
        except Exception:
            return
        if not snapshots:
            return
        changed = False
        for job_id in active:
            job = self.jobs.get(job_id)
            if job is None:
                continue
            snapshot = snapshots.get(job_id)
            if not isinstance(snapshot, dict):
                continue
            try:
                percent = float(snapshot.get("percent", 0.0) or 0.0)
            except (TypeError, ValueError):
                percent = 0.0
            raw_status = str(snapshot.get("status", "") or "").strip()
            # Never flip to Complete inside the poll loop before _handle_download_result
            # verifies the output file on disk and records it into Library history.
            status = "Finalizing" if raw_status == "Complete" else raw_status
            values = {
                "progress": 100.0 if status == "Finalizing" else percent,
                "speed": str(snapshot.get("speed", "--") or "--"),
                "eta": str(snapshot.get("eta", "--") or "--"),
                "downloaded": str(snapshot.get("downloaded_str", "--") or "--"),
                "total": str(snapshot.get("total_str", "--") or "--"),
            }
            path = str(snapshot.get("path", "") or "")
            if path:
                values["path"] = path
            current = {key: job.get(key) for key in values}
            if current != values:
                job.update(values)
                changed = True
            cur_status = str(job.get("status"))
            if status and status != cur_status and cur_status not in (
                    "Cancelled", "Failed", "Complete"):
                if not (cur_status == "Paused" and status == "Downloading"):
                    job["status"] = status
                    changed = True
        if changed:
            self._render_jobs(refresh_library=False)

    def _tick_thinking(self) -> None:
        if not self._think_started_at:
            return
        elapsed = time.time() - self._think_started_at
        for page in (self.search_page, self.analysis_page):
            thinking = getattr(page, "thinking", None)
            if thinking is not None and thinking.isVisible() and getattr(thinking, "_running", False):
                live_step = thinking.title_label.text()
                thinking.tick(elapsed, live_step)

    def _copy_logs(self) -> None:
        for page in (self.search_page, self.analysis_page):
            thinking = getattr(page, "thinking", None)
            if thinking is not None and thinking.isVisible():
                QApplication.clipboard().setText(thinking.logs())
                self.notify("Log output copied")
                return

    # ------------------------------------------------------------------- misc
    @staticmethod
    def _season_episode_from_text(text: str) -> tuple[Optional[int], Optional[int]]:
        import re
        season = episode = None
        match = re.search(r"[?&]season=(\d+)", text, re.IGNORECASE)
        if match:
            season = int(match.group(1))
        match = re.search(r"[?&]episode=(\d+)", text, re.IGNORECASE)
        if match:
            episode = int(match.group(1))
        if season is None:
            match = re.search(r"\bs(\d{1,2})\s*e(\d{1,3})\b", text, re.IGNORECASE)
            if match:
                season, episode = int(match.group(1)), int(match.group(2))
        return season, episode

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if not self.isMaximized() and not self.isMinimized():
            self.store.update(
                {
                    "window_w": self.width(),
                    "window_h": self.height(),
                    "window_x": self.x(),
                    "window_y": self.y(),
                },
                persist=False,
            )
        for job_id, job in list(self.jobs.items()):
            if str(job.get("status")) in ("Downloading", "Paused", "Queued"):
                if self.bridge is not None:
                    self.bridge.cancel(job_id)
        overlay = getattr(self, "splash_overlay", None)
        if overlay is not None:
            overlay.finish_immediately()
        self.poll_timer.stop()
        self.think_timer.stop()
        self.store.save()
        super().closeEvent(event)


def _final_title(target: dict, is_audio: bool, language: str) -> str:
    title = str(target.get("title") or "download").strip()
    if target.get("is_series"):
        season = int(target.get("selected_season") or 1)
        episode = int(target.get("selected_episode") or 1)
        base = _clean_show_title(title)
        title = f"{base} S{season:02d}E{episode:02d}"
    if language and language.lower() not in title.lower():
        title = f"{title} [{language}]"
    if is_audio and not title.lower().endswith((".mp3", ".m4a", ".flac", ".wav", ".opus")):
        title = f"{title}.mp3"
    return title


def _clean_show_title(raw: str) -> str:
    import re
    text = re.sub(r"[\s\-_]+S\d+(-S\d+)?(\s*E\d+)?.*", "", raw or "", flags=re.IGNORECASE)
    text = re.sub(r"[\s\-_]+Season\s*\d+(-S\d+)?.*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[\s\-_]+Complete\s*Series.*", "", text, flags=re.IGNORECASE)
    return text.strip() or (raw or "")


def _clean_language_suffix(raw: str) -> str:
    return re.sub(r"\s+\[[A-Za-z0-9 _-]+\]$", "", str(raw or "")).strip()


def _with_language_suffix(title: str, language: str) -> str:
    title = str(title or "")
    language = str(language or "")
    if not language or language.lower() in title.lower():
        return title
    return f"{title} [{language}]"


def _pad_base64(session: str) -> str:
    """Pyrogram sessions are base64; a copy/paste often drops the trailing '='."""
    session = (session or "").strip()
    if not session or len(session) % 4 == 0:
        return session
    try:
        base64.b64decode(session + "=" * (-len(session) % 4), validate=False)
        return session + "=" * (-len(session) % 4)
    except (binascii.Error, ValueError):
        return session

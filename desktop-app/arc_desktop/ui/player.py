"""Built-in ARC Cinema Media Player dialog using QtMultimedia (FFmpeg backend).

Mirrors MainActivity.kt's ArcPlayerScreen:
- Handles local files, progressive streams, HLS .m3u8 (via proxy), and split
  YouTube DASH (video_url + audio_url) using synced primary + slave players.
- Quality switcher preserving exact playback position (resumeSeekMs).
- Audio track switcher (instant direct swap or engine re-resolve) preserving position.
- YouTube build 79 stability: never auto-switch quality on buffer/error; keeps spinner
  until loaded or changed manually.
- Non-YouTube proxy/fallback recovery for referer-locked CDNs.
- Playback speed (0.5x - 2.0x), volume/mute, aspect-ratio mode, +/-10s seek, fullscreen.
"""

from __future__ import annotations

import bisect
import html
import re
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSlider, QVBoxLayout, QWidget,
)

from .. import theme
from ..models import resolve_track_for_quality
from . import icons
from .widgets import ChipBar, app_icon_path, apply_windows_dark_titlebar


_TIMECODE_RE = re.compile(
    r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})\s*-->\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})"
)
_TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]+\}")


def _to_ms(h: Optional[str], m: str, s: str, ms: str) -> int:
    hours = int(h or 0)
    minutes = int(m)
    seconds = int(s)
    millis = int(ms.ljust(3, "0")[:3])
    return ((hours * 3600) + (minutes * 60) + seconds) * 1000 + millis


def _parse_subtitles_text(raw: str) -> list[tuple[int, int, str]]:
    """Parse SRT or WebVTT content into sorted (start_ms, end_ms, text) cues."""
    if not raw:
        return []
    text = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues: list[tuple[int, int, str]] = []
    blocks = re.split(r"\n{2,}", text.strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        match = None
        body_start = 0
        for idx, line in enumerate(lines[:3]):
            m = _TIMECODE_RE.search(line)
            if m:
                match = m
                body_start = idx + 1
                break
        if not match or body_start >= len(lines):
            continue
        start_ms = _to_ms(match.group(1), match.group(2), match.group(3), match.group(4))
        end_ms = _to_ms(match.group(5), match.group(6), match.group(7), match.group(8))
        cue_body = "\n".join(lines[body_start:])
        cue_body = html.unescape(_TAG_RE.sub("", cue_body)).strip()
        if cue_body and end_ms >= start_ms:
            cues.append((start_ms, end_ms, cue_body))
    cues.sort(key=lambda c: (c[0], c[1]))
    return cues


def _format_ms(ms: int) -> str:
    if ms <= 0:
        return "0:00"
    total_sec = ms // 1000
    h = total_sec // 3600
    m = (total_sec % 3600) // 60
    s = total_sec % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


class _PlayerSignals(QWidget):
    proxy_ready = Signal(int, str)
    audio_resolved = Signal(int, dict, str)
    subtitles_loaded = Signal(int, str, object)


class ArcPlayerDialog(QDialog):
    """Built-in in-app Cinema Player dialog for Windows."""

    def __init__(self, bridge, target: dict, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self.target = dict(target or {})
        self.setWindowTitle(f"ARC Player — {self.target.get('title') or 'Stream'}")
        icon_path = app_icon_path()
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))
        self.resize(1040, 620)
        self.setMinimumSize(640, 400)
        self.setMouseTracking(True)
        self.setStyleSheet(f"QDialog {{ background-color: {theme.ARC_BLACK}; }}")
        apply_windows_dark_titlebar(self)

        self._signals = _PlayerSignals(self)
        self._signals.proxy_ready.connect(self._on_proxy_ready)
        self._signals.audio_resolved.connect(self._on_audio_resolved)
        self._signals.subtitles_loaded.connect(self._on_subtitles_loaded)

        self._selected_quality = str(self.target.get("current_quality") or "Best Available")
        self._selected_audio_lang = str(self.target.get("selected_audio_lang") or "")
        self._selected_sub_lang = str(self.target.get("selected_sub_lang") or "")
        self._selected_sub_chip = "Off"
        self._override_audio_url = ""
        self._using_fallback = False
        self._lazy_proxy_url = ""
        self._load_generation = 0
        self._sub_generation = 0
        self._resume_seek_ms = 0
        self._user_scrubbing = False
        self._duration_ms = 0
        self._has_audio_slave = False
        self._speed = 1.0
        self._closing = False
        self._hud_visible = True
        self._locked = False
        self._settings_open = False
        self._last_mouse_pos = QPoint(-1, -1)
        self._sub_cues: list[tuple[int, int, str]] = []
        self._sub_starts: list[int] = []
        self._last_cue_text = ""

        self._selectable_qualities = self._compute_qualities()
        self._audio_options = self._compute_audio_options()
        self._subtitle_options = self._compute_subtitle_options()
        self._playlist_entries = [
            e for e in (self.target.get("playlist_entries") or [])
            if isinstance(e, dict) and str(e.get("url") or "").strip()
        ]
        self._selected_playlist_index = max(
            0,
            min(int(self.target.get("selected_playlist_index") or 0), max(0, len(self._playlist_entries) - 1)),
        )
        self._episode_chip_map: dict[str, tuple[int, dict]] = {}
        if not self._selected_audio_lang and self._audio_options:
            self._selected_audio_lang = self._audio_options[0]["language"]

        self._audio_output = QAudioOutput(self)
        self._audio_output.setVolume(1.0)
        self._slave_audio_output = QAudioOutput(self)
        self._slave_audio_output.setVolume(1.0)
        self._muted_video_audio = QAudioOutput(self)
        self._muted_video_audio.setMuted(True)

        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio_output)

        self._slave_audio = QMediaPlayer(self)
        self._slave_audio.setAudioOutput(self._slave_audio_output)

        self._build_ui()
        self._player.setVideoOutput(self.video_widget)
        self._wire_player_events()
        self._wire_shortcuts()

        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(250)
        self._sync_timer.timeout.connect(self._sync_slave_tick)
        self._sync_timer.start()

        self._stall_timer = QTimer(self)
        self._stall_timer.setSingleShot(True)
        self._stall_timer.timeout.connect(self._on_stall_timeout)

        self._hud_timer = QTimer(self)
        self._hud_timer.setSingleShot(True)
        self._hud_timer.setInterval(3000)
        self._hud_timer.timeout.connect(self._on_hud_timeout)
        self._hud_timer.start()

        self._unlock_timer = QTimer(self)
        self._unlock_timer.setSingleShot(True)
        self._unlock_timer.setInterval(3000)
        self._unlock_timer.timeout.connect(lambda: self._unlock_pill.setVisible(False))

        self._load_active_source()
        if self._selected_sub_lang and self._selected_sub_lang.lower() != "off":
            self._activate_subtitle_by_key(self._selected_sub_lang)

    def _compute_subtitle_options(self) -> list[dict]:
        """Collect uploaded/manual subtitle tracks and sibling local .srt/.vtt files.

        Never exposes auto-generated captions (auto=True) because they fail to load.
        """
        tracks: list[dict] = []
        seen_urls: set[str] = set()
        for t in (self.target.get("subtitle_tracks") or []):
            if not isinstance(t, dict) or t.get("auto"):
                continue
            url = str(t.get("url") or "").strip()
            lang = str(t.get("lang") or "").strip()
            label = str(t.get("label") or lang or "Subtitles").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            tracks.append({"lang": lang or label, "label": label, "url": url, "is_local": False})

        local_path = str(self.target.get("download_file_path") or "").strip()
        if local_path:
            lp = Path(local_path)
            if lp.parent.is_dir():
                stem = lp.stem
                for cand in sorted(lp.parent.iterdir()):
                    if not cand.is_file():
                        continue
                    if cand.suffix.lower() not in (".srt", ".vtt"):
                        continue
                    if not cand.stem.startswith(stem):
                        continue
                    curl = str(cand)
                    if curl in seen_urls:
                        continue
                    seen_urls.add(curl)
                    suffix_part = cand.stem[len(stem):].lstrip(".-_ ")
                    lbl = f"Local ({suffix_part.upper()})" if suffix_part else f"Local {cand.suffix.upper().lstrip('.')}"
                    tracks.append({"lang": suffix_part or "local", "label": lbl, "url": curl, "is_local": True})
        return tracks

    def _compute_qualities(self) -> list[str]:
        raw = [str(q) for q in (self.target.get("available_qualities") or []) if str(q).strip()]
        if not raw or self.target.get("is_audio_only"):
            return raw
        video_only = [q for q in raw if "audio" not in q.lower()]
        return video_only or raw

    def _compute_audio_options(self) -> list[dict]:
        combined: list[dict] = []
        seen: set[str] = set()
        for t in (self.target.get("audio_tracks") or []):
            lang = str(t.get("language", "")).strip()
            if lang and lang.lower() not in seen:
                seen.add(lang.lower())
                combined.append({"language": lang, "url": str(t.get("url", ""))})
        for lang_key, mapped_url in (self.target.get("audio_track_urls") or {}).items():
            k = str(lang_key).strip()
            if k and k.lower() not in seen:
                seen.add(k.lower())
                combined.append({"language": k, "url": str(self.target.get("target_url") or mapped_url)})
        return combined

    def _hud_icon_btn(self, icon_name: str, tooltip: str, size: int = 38, icon_size: int = 17) -> QPushButton:
        btn = QPushButton()
        btn.setIcon(icons.icon(icon_name, theme.ARC_WHITE, icon_size))
        btn.setIconSize(QSize(icon_size, icon_size))
        btn.setFixedSize(size, size)
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.PointingHandCursor)
        radius = size // 2
        btn.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: rgba(17, 17, 17, 224);"
            f"  color: {theme.ARC_WHITE};"
            f"  border: 1px solid {theme.ARC_BORDER_STRONG};"
            f"  border-radius: {radius}px;"
            f"  padding: 0px;"
            f"}}"
            f"QPushButton:hover {{ background-color: {theme.ARC_RAISED}; border-color: {theme.ARC_MUTED}; }}"
        )
        return btn

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Video viewport (or centered card for audio-only) + overlaid HUD
        viewport = QWidget()
        viewport.setMouseTracking(True)
        viewport.setStyleSheet(f"background-color: {theme.ARC_BLACK};")
        viewport.installEventFilter(self)
        vp_layout = QVBoxLayout(viewport)
        vp_layout.setContentsMargins(0, 0, 0, 0)
        vp_layout.setSpacing(0)

        self.video_widget = QVideoWidget()
        self.video_widget.setMouseTracking(True)
        self.video_widget.setAspectRatioMode(Qt.KeepAspectRatio)
        self.video_widget.installEventFilter(self)
        vp_layout.addWidget(self.video_widget, 1)

        self._audio_banner: Optional[QWidget] = None
        if self.target.get("is_audio_only"):
            banner_wrap = QWidget()
            banner_wrap.setMouseTracking(True)
            banner_wrap.setStyleSheet(f"background-color: {theme.ARC_BLACK};")
            bw_layout = QVBoxLayout(banner_wrap)
            bw_layout.setAlignment(Qt.AlignCenter)
            bw_layout.setSpacing(10)
            audio_ico = QLabel()
            audio_ico.setAlignment(Qt.AlignCenter)
            audio_ico.setPixmap(icons.pixmap("volume", theme.ARC_WHITE, 34))
            audio_banner = QLabel(str(self.target.get("title") or "Playing audio"))
            audio_banner.setAlignment(Qt.AlignCenter)
            audio_banner.setWordWrap(True)
            audio_banner.setMaximumWidth(520)
            audio_banner.setStyleSheet(
                f"color: {theme.ARC_WHITE}; font-size: 15px; font-weight: 700;"
            )
            audio_sub = QLabel("Audio Stream")
            audio_sub.setAlignment(Qt.AlignCenter)
            audio_sub.setStyleSheet(f"color: {theme.ARC_MUTED}; font-size: 12px; font-weight: 500;")
            bw_layout.addWidget(audio_ico)
            bw_layout.addWidget(audio_banner)
            bw_layout.addWidget(audio_sub)
            vp_layout.addWidget(banner_wrap, 1)
            banner_wrap.installEventFilter(self)
            self._audio_banner = banner_wrap
            self.video_widget.setVisible(False)

        self._viewport = viewport
        root.addWidget(viewport, 1)

        # Error banner (outside viewport overlays so Retry stays reachable)
        self.error_banner = QWidget()
        self.error_banner.setVisible(False)
        self.error_banner.setStyleSheet(
            f"background-color: {theme.ARC_SURFACE}; border-top: 1px solid {theme.ARC_BORDER_STRONG};"
        )
        err_layout = QHBoxLayout(self.error_banner)
        err_layout.setContentsMargins(16, 10, 16, 10)
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {theme.ARC_ERROR}; font-size: 12px; font-weight: 600;")
        retry_btn = QPushButton("Retry")
        retry_btn.setObjectName("Chip")
        retry_btn.setIcon(icons.icon("refresh", theme.ARC_WHITE, 14))
        retry_btn.setCursor(Qt.PointingHandCursor)
        retry_btn.clicked.connect(self._retry_playback)
        err_layout.addWidget(self.error_label, 1)
        err_layout.addWidget(retry_btn)
        root.addWidget(self.error_banner)

        # Subtitle overlay inside viewport
        self.sub_overlay = QLabel(viewport)
        self.sub_overlay.setAlignment(Qt.AlignCenter)
        self.sub_overlay.setWordWrap(True)
        self.sub_overlay.setVisible(False)
        self.sub_overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.sub_overlay.setStyleSheet(
            f"background-color: rgba(5, 5, 5, 210); color: {theme.ARC_WHITE};"
            f" border: 1px solid {theme.ARC_BORDER_SUBTLE}; border-radius: 10px;"
            f" padding: 6px 14px; font-size: 15px; font-weight: 700;"
        )

        # Overlaid Top HUD: Back, Title Pill, Lock, Settings, Fullscreen
        self._top_hud = QWidget(viewport)
        self._top_hud.setAttribute(Qt.WA_TranslucentBackground, True)
        self._top_hud.setStyleSheet("background: transparent;")
        top_layout = QHBoxLayout(self._top_hud)
        top_layout.setContentsMargins(16, 14, 16, 8)
        top_layout.setSpacing(10)

        self.back_btn = self._hud_icon_btn("back", "Close player (Esc)", size=38, icon_size=18)
        self.back_btn.clicked.connect(self.close)
        top_layout.addWidget(self.back_btn)

        title_pill = QFrame()
        title_pill.setMaximumWidth(520)
        title_pill.setStyleSheet(
            f"QFrame {{"
            f"  background-color: rgba(17, 17, 17, 224);"
            f"  border: 1px solid {theme.ARC_BORDER_STRONG};"
            f"  border-radius: 19px;"
            f"}}"
        )
        tp_layout = QHBoxLayout(title_pill)
        tp_layout.setContentsMargins(14, 6, 10, 6)
        tp_layout.setSpacing(10)
        self.title_label = QLabel(str(self.target.get("title") or "ARC Player"))
        self.title_label.setMinimumWidth(60)
        self.title_label.setStyleSheet(
            f"background: transparent; border: none; color: {theme.ARC_WHITE};"
            f" font-size: 13px; font-weight: 600;"
        )
        self.status_badge = QLabel("Buffering...")
        self.status_badge.setStyleSheet(
            f"background-color: {theme.ARC_RAISED}; color: {theme.ARC_MUTED};"
            f" border: 1px solid {theme.ARC_BORDER_SUBTLE}; border-radius: 10px;"
            f" padding: 3px 9px; font-size: 12px; font-weight: 600;"
        )
        tp_layout.addWidget(self.title_label, 1)
        tp_layout.addWidget(self.status_badge)
        top_layout.addWidget(title_pill, 1)

        top_layout.addStretch(1)

        self.lock_btn = self._hud_icon_btn("lock", "Lock controls", size=38, icon_size=17)
        self.lock_btn.clicked.connect(self._toggle_lock)
        top_layout.addWidget(self.lock_btn)

        self.settings_btn = self._hud_icon_btn("settings", "Player settings", size=38, icon_size=17)
        self.settings_btn.clicked.connect(self._toggle_settings_sheet)
        top_layout.addWidget(self.settings_btn)

        self.fullscreen_btn = self._hud_icon_btn("fullscreen", "Fullscreen (F)", size=38, icon_size=17)
        self.fullscreen_btn.clicked.connect(self._toggle_fullscreen)
        top_layout.addWidget(self.fullscreen_btn)

        # Overlaid Center Transport HUD (-10s, Play/Pause, +10s)
        self._center_hud = QWidget(viewport)
        self._center_hud.setAttribute(Qt.WA_TranslucentBackground, True)
        self._center_hud.setStyleSheet("background: transparent;")
        c_layout = QHBoxLayout(self._center_hud)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(22)

        self.rewind_btn = self._hud_icon_btn("rewind10", "Rewind 10s (Left)", size=48, icon_size=22)
        self.rewind_btn.setFocusPolicy(Qt.NoFocus)
        self.rewind_btn.clicked.connect(lambda: (self._seek_relative(-10_000), self._wake_hud()))

        self.play_btn = QPushButton()
        self.play_btn.setFocusPolicy(Qt.NoFocus)
        self.play_btn.setFixedSize(64, 64)
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.setToolTip("Play / Pause (Space)")
        self.play_btn.setIcon(icons.icon("pause", theme.ARC_BLACK, 26))
        self.play_btn.setIconSize(QSize(26, 26))
        self.play_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {theme.ARC_WHITE};"
            f"  color: {theme.ARC_BLACK};"
            f"  border: none;"
            f"  border-radius: 32px;"
            f"  padding: 0px;"
            f"}}"
            f"QPushButton:hover {{ background-color: #DCDCDC; }}"
        )
        self.play_btn.clicked.connect(lambda: (self._toggle_play(), self._wake_hud()))

        self.fwd_btn = self._hud_icon_btn("forward10", "Forward 10s (Right)", size=48, icon_size=22)
        self.fwd_btn.setFocusPolicy(Qt.NoFocus)
        self.fwd_btn.clicked.connect(lambda: (self._seek_relative(10_000), self._wake_hud()))

        c_layout.addWidget(self.rewind_btn)
        c_layout.addWidget(self.play_btn)
        c_layout.addWidget(self.fwd_btn)

        # Unlock pill (shown only when locked & tapped/moved)
        self._unlock_pill = QPushButton("  Unlock controls", viewport)
        self._unlock_pill.setIcon(icons.icon("unlock", theme.ARC_BLACK, 16))
        self._unlock_pill.setIconSize(QSize(16, 16))
        self._unlock_pill.setCursor(Qt.PointingHandCursor)
        self._unlock_pill.setVisible(False)
        self._unlock_pill.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {theme.ARC_WHITE};"
            f"  color: {theme.ARC_BLACK};"
            f"  border: none;"
            f"  border-radius: 18px;"
            f"  padding: 8px 16px;"
            f"  font-size: 13px;"
            f"  font-weight: 600;"
            f"}}"
            f"QPushButton:hover {{ background-color: #DCDCDC; }}"
        )
        self._unlock_pill.clicked.connect(self._toggle_lock)

        # Overlaid Bottom Seek Bar
        self._bottom_hud = QFrame(viewport)
        self._bottom_hud.setStyleSheet(
            f"QFrame {{"
            f"  background-color: rgba(17, 17, 17, 228);"
            f"  border: 1px solid {theme.ARC_BORDER_STRONG};"
            f"  border-radius: 16px;"
            f"}}"
        )
        b_layout = QHBoxLayout(self._bottom_hud)
        b_layout.setContentsMargins(16, 10, 16, 10)
        b_layout.setSpacing(12)

        slider_qss = (
            f"QSlider {{ background: transparent; }}"
            f"QSlider::groove:horizontal {{"
            f"  background: {theme.ARC_BORDER_STRONG}; height: 4px; border-radius: 2px;"
            f"}}"
            f"QSlider::sub-page:horizontal {{"
            f"  background: {theme.ARC_WHITE}; height: 4px; border-radius: 2px;"
            f"}}"
            f"QSlider::handle:horizontal {{"
            f"  background: {theme.ARC_WHITE}; width: 14px; height: 14px;"
            f"  margin: -5px 0; border-radius: 7px;"
            f"}}"
        )

        self.pos_label = QLabel("0:00")
        self.pos_label.setStyleSheet(
            f"background: transparent; border: none; color: {theme.ARC_MUTED};"
            f" font-family: {theme.MONO_FAMILY}; font-size: 12px; font-weight: 500;"
        )
        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setFocusPolicy(Qt.NoFocus)
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setCursor(Qt.PointingHandCursor)
        self.seek_slider.setStyleSheet(slider_qss)
        self.seek_slider.sliderPressed.connect(self._on_scrub_start)
        self.seek_slider.sliderReleased.connect(self._on_scrub_end)
        self.seek_slider.sliderMoved.connect(self._on_scrub_moved)
        self.dur_label = QLabel("0:00")
        self.dur_label.setStyleSheet(
            f"background: transparent; border: none; color: {theme.ARC_MUTED};"
            f" font-family: {theme.MONO_FAMILY}; font-size: 12px; font-weight: 500;"
        )

        self.mute_btn = QPushButton()
        self.mute_btn.setFixedSize(32, 32)
        self.mute_btn.setIcon(icons.icon("volume", theme.ARC_WHITE, 16))
        self.mute_btn.setIconSize(QSize(16, 16))
        self.mute_btn.setToolTip("Mute (M)")
        self.mute_btn.setCursor(Qt.PointingHandCursor)
        self.mute_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: 16px; padding: 0px; }}"
            f"QPushButton:hover {{ background-color: {theme.ARC_RAISED}; }}"
        )
        self.mute_btn.clicked.connect(lambda: (self._toggle_mute(), self._wake_hud()))

        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setFocusPolicy(Qt.NoFocus)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(100)
        self.vol_slider.setFixedWidth(84)
        self.vol_slider.setStyleSheet(slider_qss)
        self.vol_slider.valueChanged.connect(self._on_volume_changed)

        b_layout.addWidget(self.pos_label)
        b_layout.addWidget(self.seek_slider, 1)
        b_layout.addWidget(self.dur_label)
        b_layout.addWidget(self.mute_btn)
        b_layout.addWidget(self.vol_slider)

        # In-player Settings Sheet overlay (monochrome chip rows)
        self._settings_sheet = QFrame(viewport)
        self._settings_sheet.setVisible(False)
        self._settings_sheet.setStyleSheet(
            f"QFrame {{"
            f"  background-color: {theme.ARC_SURFACE};"
            f"  border: 1px solid {theme.ARC_BORDER_STRONG};"
            f"  border-radius: 18px;"
            f"}}"
        )
        sheet_root = QVBoxLayout(self._settings_sheet)
        sheet_root.setContentsMargins(18, 16, 18, 16)
        sheet_root.setSpacing(10)

        sh_head = QHBoxLayout()
        sh_title = QLabel("Player Settings")
        sh_title.setStyleSheet(
            f"background: transparent; border: none; color: {theme.ARC_WHITE};"
            f" font-size: 15px; font-weight: 700;"
        )
        sh_close = QPushButton()
        sh_close.setFixedSize(30, 30)
        sh_close.setIcon(icons.icon("close", theme.ARC_MUTED, 15))
        sh_close.setIconSize(QSize(15, 15))
        sh_close.setCursor(Qt.PointingHandCursor)
        sh_close.setStyleSheet(
            f"QPushButton {{ background: {theme.ARC_RAISED}; border: 1px solid {theme.ARC_BORDER_SUBTLE}; border-radius: 15px; padding: 0px; }}"
            f"QPushButton:hover {{ border-color: {theme.ARC_MUTED}; }}"
        )
        sh_close.clicked.connect(self._close_settings_sheet)
        sh_head.addWidget(sh_title, 1)
        sh_head.addWidget(sh_close)
        sheet_root.addLayout(sh_head)

        sh_scroll = QScrollArea()
        sh_scroll.setWidgetResizable(True)
        sh_scroll.setFrameShape(QFrame.NoFrame)
        sh_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        sh_body = QWidget()
        sh_body.setStyleSheet("background: transparent;")
        sh_col = QVBoxLayout(sh_body)
        sh_col.setContentsMargins(0, 4, 2, 4)
        sh_col.setSpacing(12)

        def _sec_label(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setStyleSheet(
                f"background: transparent; border: none; color: {theme.ARC_MUTED};"
                f" font-size: 12px; font-weight: 600;"
            )
            return lbl

        # Quality
        self._quality_lbl = _sec_label("Quality")
        self.quality_chips = ChipBar(wrap=True)
        if self._selectable_qualities:
            self.quality_chips.set_items(self._selectable_qualities, self._selected_quality)
        else:
            self._quality_lbl.setVisible(False)
            self.quality_chips.setVisible(False)
        self.quality_chips.selected.connect(self._on_quality_changed)
        sh_col.addWidget(self._quality_lbl)
        sh_col.addWidget(self.quality_chips)

        # Playback Speed
        sh_col.addWidget(_sec_label("Playback Speed"))
        self.speed_chips = ChipBar(wrap=True)
        self.speed_chips.set_items(["0.5x", "0.75x", "1.0x", "1.25x", "1.5x", "2.0x"], "1.0x")
        self.speed_chips.selected.connect(self._on_speed_changed)
        sh_col.addWidget(self.speed_chips)

        # Audio Track
        a_items = [a["language"] for a in self._audio_options]
        self._audio_lbl = _sec_label("Audio Track")
        self.audio_chips = ChipBar(wrap=True)
        if len(a_items) > 1:
            self.audio_chips.set_items(a_items, self._selected_audio_lang or a_items[0])
        else:
            self._audio_lbl.setVisible(False)
            self.audio_chips.setVisible(False)
        self.audio_chips.selected.connect(self._on_audio_changed)
        sh_col.addWidget(self._audio_lbl)
        sh_col.addWidget(self.audio_chips)

        # Subtitles (Off + languages + Load .srt/.vtt)
        self._sub_lbl = _sec_label("Subtitles")
        self.sub_chips = ChipBar(wrap=True)
        self._populate_sub_chips()
        if self.target.get("is_audio_only"):
            self._sub_lbl.setVisible(False)
            self.sub_chips.setVisible(False)
        self.sub_chips.selected.connect(self._on_sub_chip_selected)
        sh_col.addWidget(self._sub_lbl)
        sh_col.addWidget(self.sub_chips)

        # Aspect ratio
        self._aspect_lbl = _sec_label("Video Frame")
        self.aspect_chips = ChipBar(wrap=False)
        self.aspect_chips.set_items(["Fit", "Crop"], "Fit")
        if self.target.get("is_audio_only"):
            self._aspect_lbl.setVisible(False)
            self.aspect_chips.setVisible(False)
        self.aspect_chips.selected.connect(self._set_aspect_mode)
        sh_col.addWidget(self._aspect_lbl)
        sh_col.addWidget(self.aspect_chips)

        # Episodes (for downloaded seasons / playlists)
        self._episodes_lbl = _sec_label("Episodes")
        self.episode_chips = ChipBar(wrap=True)
        self._populate_episode_chips()
        self.episode_chips.selected.connect(self._on_episode_chip_selected)
        sh_col.addWidget(self._episodes_lbl)
        sh_col.addWidget(self.episode_chips)

        sh_col.addStretch(1)
        sh_scroll.setWidget(sh_body)
        sheet_root.addWidget(sh_scroll, 1)

    def _wire_player_events(self) -> None:
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self._on_duration_changed)
        self._player.playbackStateChanged.connect(self._on_playback_state_changed)
        self._player.mediaStatusChanged.connect(self._on_media_status_changed)
        self._player.errorOccurred.connect(self._on_player_error)

    def _wire_shortcuts(self) -> None:
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=lambda: (self._toggle_play(), self._wake_hud()))
        QShortcut(QKeySequence(Qt.Key_Left), self, activated=lambda: (self._seek_relative(-10_000), self._wake_hud()))
        QShortcut(QKeySequence(Qt.Key_Right), self, activated=lambda: (self._seek_relative(10_000), self._wake_hud()))
        QShortcut(QKeySequence(Qt.Key_F), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence(Qt.Key_M), self, activated=lambda: (self._toggle_mute(), self._wake_hud()))
        QShortcut(QKeySequence(Qt.Key_Up), self, activated=lambda: (self.vol_slider.setValue(min(100, self.vol_slider.value() + 10)), self._wake_hud()))
        QShortcut(QKeySequence(Qt.Key_Down), self, activated=lambda: (self.vol_slider.setValue(max(0, self.vol_slider.value() - 10)), self._wake_hud()))

    # -------------------------------------------------------- active track
    def _active_track(self) -> dict:
        qt = self.target.get("quality_tracks") or {}
        qu = self.target.get("quality_urls") or {}
        fb_spec = {
            "url": str(self.target.get("url") or ""),
            "video_url": str(self.target.get("video_url") or ""),
            "audio_url": str(self.target.get("audio_url") or ""),
            "fallback_url": str(self.target.get("fallback_url") or ""),
            "video_format": str(self.target.get("video_format") or ""),
            "audio_format": str(self.target.get("audio_format") or ""),
            "fallback_format": str(self.target.get("fallback_format") or ""),
        }
        spec = resolve_track_for_quality(
            self._selected_quality,
            qt,
            qu,
            str(self.target.get("url") or ""),
            fb_spec,
        )
        if self._override_audio_url and (spec.get("video_url") or self.target.get("is_audio_only")):
            spec["audio_url"] = self._override_audio_url
            if self.target.get("is_audio_only"):
                spec["url"] = self._override_audio_url
        return spec

    def _is_youtube(self, active: dict) -> bool:
        t_url = str(self.target.get("target_url") or "")
        primary = str(active.get("url") or self.target.get("url") or "")
        v_url = str(active.get("video_url") or "")
        return any("youtu" in s.lower() or "googlevideo.com" in s.lower() for s in (t_url, primary, v_url))

    def _load_active_source(self) -> None:
        self._load_generation += 1
        gen = self._load_generation
        self.error_banner.setVisible(False)
        self.status_badge.setText("Loading...")

        active = self._active_track()
        primary_url = str(active.get("url") or self.target.get("url") or "")
        fallback_url = self._lazy_proxy_url or str(
            active.get("fallback_url")
            or (primary_url if active.get("video_url") and primary_url != active.get("video_url") else "")
        )

        # If local file, play cleanly without proxy
        local_path = str(self.target.get("download_file_path") or "")
        if local_path and Path(local_path).is_file():
            self._play_single_url(QUrl.fromLocalFile(local_path))
            return

        has_split = (
            not self._using_fallback
            and not self.target.get("is_audio_only")
            and bool(active.get("video_url"))
            and bool(active.get("audio_url"))
        )
        if has_split:
            self._play_split_urls(str(active["video_url"]), str(active["audio_url"]))
            return

        single = (fallback_url or primary_url) if self._using_fallback else primary_url
        if not single:
            self._show_error("No playable stream URL.")
            return

        headers = dict(self.target.get("headers") or {})
        needs_proxy = (
            single.startswith(("http://", "https://"))
            and "127.0.0.1" not in single
            and (
                bool(headers)
                or "hakunaymatata" in single.lower()
                or "mzfi.me" in single.lower()
                or "netmirror" in single.lower()
            )
            and "googlevideo.com" not in single.lower()
        )
        if needs_proxy and self.bridge and self.bridge.ready:
            self.status_badge.setText("Starting proxy...")
            self.bridge.submit(
                {"action": "stream_proxy", "url": single, "headers": headers},
                lambda res, g=gen, orig=single: self._signals.proxy_ready.emit(
                    g, str(((res.get("result") or {}).get("proxy_url") or orig))
                ),
            )
            return

        self._play_single_url(QUrl(single))

    def _on_proxy_ready(self, gen: int, resolved_url: str) -> None:
        if self._closing or gen != self._load_generation:
            return
        self._play_single_url(QUrl(resolved_url))

    def _play_single_url(self, qurl: QUrl) -> None:
        self._has_audio_slave = False
        self._slave_audio.stop()
        self._slave_audio.setSource(QUrl())
        self._player.setAudioOutput(self._audio_output)
        self._player.setSource(qurl)
        self._player.setPlaybackRate(self._speed)
        if self._resume_seek_ms > 0:
            QTimer.singleShot(250, lambda pos=self._resume_seek_ms: self._apply_resume_seek(pos))
        self._player.play()
        self._arm_stall_watchdog()

    def _play_split_urls(self, video_url: str, audio_url: str) -> None:
        self._has_audio_slave = True
        self._player.setAudioOutput(self._muted_video_audio)
        self._slave_audio.setAudioOutput(self._slave_audio_output)
        self._player.setSource(QUrl(video_url))
        self._slave_audio.setSource(QUrl(audio_url))
        self._player.setPlaybackRate(self._speed)
        self._slave_audio.setPlaybackRate(self._speed)
        if self._resume_seek_ms > 0:
            QTimer.singleShot(300, lambda pos=self._resume_seek_ms: self._apply_resume_seek(pos))
        self._player.play()
        self._slave_audio.play()
        self._arm_stall_watchdog()

    def _apply_resume_seek(self, pos: int) -> None:
        if pos > 0:
            self._resume_seek_ms = 0
            self._player.setPosition(pos)
            if self._has_audio_slave:
                self._slave_audio.setPosition(pos)

    def _arm_stall_watchdog(self) -> None:
        active = self._active_track()
        if self._is_youtube(active) or self._using_fallback or self.target.get("is_audio_only"):
            self._stall_timer.stop()
            return
        self._stall_timer.start(7000)

    def _on_stall_timeout(self) -> None:
        if self._closing or self._player.position() > 0 or self.error_banner.isVisible():
            return
        active = self._active_track()
        if not self._is_youtube(active) and not self._using_fallback and (active.get("fallback_url") or self._lazy_proxy_url):
            self._using_fallback = True
            self._load_active_source()

    # -------------------------------------------------------- Qt callbacks
    def _on_position_changed(self, pos: int) -> None:
        if pos > 0:
            self._stall_timer.stop()
        if not self._user_scrubbing:
            self.seek_slider.setValue(pos)
            self.pos_label.setText(_format_ms(pos))
        self._update_subtitle_cue(pos)

    def _on_duration_changed(self, dur: int) -> None:
        self._duration_ms = max(0, dur)
        self.seek_slider.setRange(0, self._duration_ms)
        self.dur_label.setText(_format_ms(self._duration_ms))

    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        playing = state == QMediaPlayer.PlayingState
        self.play_btn.setIcon(icons.icon("pause" if playing else "play", theme.ARC_BLACK, 26))
        if self._has_audio_slave:
            if playing and self._slave_audio.playbackState() != QMediaPlayer.PlayingState:
                self._slave_audio.play()
            elif not playing and self._slave_audio.playbackState() == QMediaPlayer.PlayingState:
                self._slave_audio.pause()

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status in (QMediaPlayer.LoadingMedia, QMediaPlayer.BufferingMedia, QMediaPlayer.StalledMedia):
            self.status_badge.setText(f"Buffering ({self._selected_quality.split(' (')[0]})")
            if self._has_audio_slave and status == QMediaPlayer.BufferingMedia:
                self._slave_audio.pause()
        elif status in (QMediaPlayer.BufferedMedia, QMediaPlayer.LoadedMedia):
            self._stall_timer.stop()
            self.status_badge.setText(self._selected_quality.split(" (")[0])
            if self._has_audio_slave and self._player.playbackState() == QMediaPlayer.PlayingState:
                self._slave_audio.play()
        elif status == QMediaPlayer.EndOfMedia:
            self.status_badge.setText("Ended")
            self.play_btn.setIcon(icons.icon("play", theme.ARC_BLACK, 26))
            self._wake_hud()

    def _on_player_error(self, _error, error_string: str) -> None:
        active = self._active_track()
        if self._is_youtube(active):
            # Never auto-switch YouTube quality on error; keep buffering badge until changed manually.
            self.status_badge.setText(f"Buffering ({self._selected_quality.split(' (')[0]})...")
            return
        if not self._using_fallback and (active.get("fallback_url") or self._lazy_proxy_url):
            self._using_fallback = True
            self._load_active_source()
            return
        self._show_error(error_string or "Playback unavailable")

    def _sync_slave_tick(self) -> None:
        if not self._has_audio_slave or self._closing:
            return
        if self._player.playbackState() != QMediaPlayer.PlayingState:
            return
        diff = abs(self._slave_audio.position() - self._player.position())
        if diff > 160:
            self._slave_audio.setPosition(self._player.position())

    # -------------------------------------------------------- UI actions
    def _toggle_play(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlayingState:
            self._player.pause()
            if self._has_audio_slave:
                self._slave_audio.pause()
        else:
            if self._player.mediaStatus() == QMediaPlayer.EndOfMedia:
                self._player.setPosition(0)
                if self._has_audio_slave:
                    self._slave_audio.setPosition(0)
            self._player.play()
            if self._has_audio_slave:
                self._slave_audio.play()

    def _seek_relative(self, delta_ms: int) -> None:
        pos = max(0, self._player.position() + delta_ms)
        if self._duration_ms > 0:
            pos = min(pos, self._duration_ms)
        self._player.setPosition(pos)
        if self._has_audio_slave:
            self._slave_audio.setPosition(pos)

    def _on_scrub_start(self) -> None:
        self._user_scrubbing = True
        self._hud_timer.stop()

    def _on_scrub_moved(self, pos: int) -> None:
        self.pos_label.setText(_format_ms(pos))

    def _on_scrub_end(self) -> None:
        pos = self.seek_slider.value()
        self._user_scrubbing = False
        self._player.setPosition(pos)
        if self._has_audio_slave:
            self._slave_audio.setPosition(pos)
        self._wake_hud()

    def _on_volume_changed(self, value: int) -> None:
        vol = max(0.0, min(1.0, value / 100.0))
        self._audio_output.setVolume(vol)
        self._slave_audio_output.setVolume(vol)
        if value > 0 and self._audio_output.isMuted():
            self._audio_output.setMuted(False)
            self._slave_audio_output.setMuted(False)
            self.mute_btn.setIcon(icons.icon("volume", theme.ARC_WHITE, 16))
        self._wake_hud()

    def _toggle_mute(self) -> None:
        muted = not self._audio_output.isMuted()
        self._audio_output.setMuted(muted)
        self._slave_audio_output.setMuted(muted)
        self.mute_btn.setIcon(icons.icon("mute" if muted else "volume", theme.ARC_WHITE, 16))

    def _on_speed_changed(self, text: str) -> None:
        try:
            rate = float(text.rstrip("x"))
        except ValueError:
            rate = 1.0
        self._speed = rate
        self._player.setPlaybackRate(rate)
        if self._has_audio_slave:
            self._slave_audio.setPlaybackRate(rate)

    def _on_quality_changed(self, q_opt: str) -> None:
        if not q_opt or q_opt == self._selected_quality:
            return
        self._using_fallback = False
        self._lazy_proxy_url = ""
        self._resume_seek_ms = max(0, self._player.position())
        self._selected_quality = q_opt
        self._load_active_source()

    def _on_audio_changed(self, lang: str) -> None:
        if not lang or lang == self._selected_audio_lang:
            return
        cur_pos = max(0, self._player.position())
        direct_urls = self.target.get("audio_track_urls") or {}
        matched_url = next((v for k, v in direct_urls.items() if str(k).lower() == lang.lower()), "")
        active = self._active_track()
        if matched_url and (active.get("video_url") or self.target.get("is_audio_only")):
            self._resume_seek_ms = cur_pos
            self._selected_audio_lang = lang
            self._override_audio_url = str(matched_url)
            self._using_fallback = False
            self._load_active_source()
            return

        choice = next((a for a in self._audio_options if a["language"].lower() == lang.lower()), None)
        resolve_url = str((choice or {}).get("url") or self.target.get("target_url") or "")
        if not resolve_url or not self.bridge or not self.bridge.ready:
            return
        self.status_badge.setText(f"Switching audio: {lang}...")
        gen = self._load_generation
        self._resume_seek_ms = cur_pos
        payload = {
            "action": "resolve",
            "url": resolve_url,
            "audio_lang": lang,
            "quality": "Best Available" if "ask" in self._selected_quality.lower() else self._selected_quality,
        }
        if self.target.get("is_series"):
            payload["season"] = int(self.target.get("selected_season") or 1)
            payload["episode"] = int(self.target.get("selected_episode") or 1)
        self.bridge.submit(payload, lambda res, g=gen, lg=lang: self._signals.audio_resolved.emit(g, res, lg))

    def _on_audio_resolved(self, gen: int, res: dict, lang: str) -> None:
        if self._closing or gen != self._load_generation:
            return
        if not res.get("ok"):
            self._show_error(str(res.get("error") or f"Could not switch audio to {lang}"))
            return
        data = dict(res.get("result") or {})
        qu = dict(data.get("quality_urls") or {})
        qt = dict(data.get("quality_tracks") or {})
        direct = str(data.get("direct_url") or data.get("stream_url") or data.get("url") or "")
        spec = resolve_track_for_quality(self._selected_quality, qt, qu, direct, data)
        self._override_audio_url = ""
        self._using_fallback = False
        self._selected_audio_lang = lang
        if direct:
            self.target["url"] = spec.get("url") or direct
        self.target["video_url"] = spec.get("video_url", "")
        self.target["audio_url"] = spec.get("audio_url", "")
        self.target["fallback_url"] = spec.get("fallback_url", "")
        if qt:
            self.target["quality_tracks"] = qt
        if qu:
            self.target["quality_urls"] = qu
        if data.get("stream_headers") or data.get("headers"):
            self.target["headers"] = data.get("stream_headers") or data.get("headers")
        self._load_active_source()

    def _populate_episode_chips(self) -> None:
        self._episode_chip_map = {}
        if len(self._playlist_entries) <= 1:
            self._episodes_lbl.setVisible(False)
            self.episode_chips.setVisible(False)
            return
        labels: list[str] = []
        active_label = ""
        for idx, entry in enumerate(self._playlist_entries):
            raw_title = str(entry.get("title") or f"Episode {idx + 1}").strip()
            clean_title = re.sub(rf"^0?{idx + 1}\.\s*", "", raw_title).strip() or raw_title
            if len(clean_title) > 32:
                clean_title = clean_title[:29] + "..."
            chip_lbl = f"{idx + 1}. {clean_title}"
            labels.append(chip_lbl)
            self._episode_chip_map[chip_lbl] = (idx, entry)
            if idx == self._selected_playlist_index:
                active_label = chip_lbl
        self._episodes_lbl.setVisible(True)
        self.episode_chips.setVisible(True)
        self.episode_chips.set_items(labels, active_label or labels[0])

    def _on_episode_chip_selected(self, label: str) -> None:
        pair = self._episode_chip_map.get(label)
        if not pair:
            return
        idx, entry = pair
        ep_path = str(entry.get("url") or "").strip()
        if not ep_path:
            return
        ep_file = Path(ep_path)
        if not ep_file.is_file():
            return
        self._selected_playlist_index = idx
        is_audio = ep_file.suffix.lower() in {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".wav", ".opus"}
        ep_title = str(entry.get("title") or ep_file.stem)
        self.target["url"] = str(ep_file)
        self.target["download_file_path"] = str(ep_file)
        self.target["title"] = ep_title
        self.target["is_audio_only"] = is_audio
        self.setWindowTitle(f"ARC Player — {ep_title}")
        self.title_label.setText(ep_title)
        self._resume_seek_ms = 0
        self._sub_generation += 1
        self._sub_cues = []
        self._sub_starts = []
        self._last_cue_text = ""
        self.sub_overlay.setVisible(False)
        self._subtitle_options = self._compute_subtitle_options()
        self._populate_sub_chips()
        self._load_active_source()
        self._close_settings_sheet()

    def _set_aspect_mode(self, mode: str) -> None:
        if mode == "Crop":
            self.video_widget.setAspectRatioMode(Qt.KeepAspectRatioByExpanding)
        else:
            self.video_widget.setAspectRatioMode(Qt.KeepAspectRatio)

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.fullscreen_btn.setToolTip("Fullscreen (F)")
        else:
            self.showFullScreen()
            self.fullscreen_btn.setToolTip("Exit Fullscreen (F)")
        self._wake_hud()

    def _toggle_lock(self) -> None:
        self._locked = not self._locked
        if self._locked:
            self._settings_open = False
            self._settings_sheet.setVisible(False)
            self._hud_timer.stop()
            self._set_hud_visible(False)
            self._unlock_pill.setVisible(True)
            self._unlock_timer.start()
        else:
            self._unlock_timer.stop()
            self._unlock_pill.setVisible(False)
            self.lock_btn.setIcon(icons.icon("lock", theme.ARC_WHITE, 17))
            self._set_hud_visible(True)
            self._hud_timer.start()
        self._layout_overlays()

    def _toggle_settings_sheet(self) -> None:
        if self._locked:
            return
        self._settings_open = not self._settings_open
        self._settings_sheet.setVisible(self._settings_open)
        if self._settings_open:
            self._hud_timer.stop()
            self._set_hud_visible(True)
        else:
            self._hud_timer.start()
        self._layout_overlays()

    def _close_settings_sheet(self) -> None:
        if self._settings_open:
            self._settings_open = False
            self._settings_sheet.setVisible(False)
            self._hud_timer.start()
            self._layout_overlays()

    def _set_hud_visible(self, visible: bool) -> None:
        self._hud_visible = visible
        show = visible and not self._locked
        self._top_hud.setVisible(show)
        self._center_hud.setVisible(show and not self._settings_open)
        self._bottom_hud.setVisible(show)
        if show:
            self._layout_overlays()
        if self.sub_overlay.isVisible():
            self._reposition_subtitle_overlay()

    def _wake_hud(self) -> None:
        if self._locked:
            self._unlock_pill.setVisible(True)
            self._layout_overlays()
            self._unlock_timer.start()
            return
        if not self._hud_visible:
            self._set_hud_visible(True)
        if not self._user_scrubbing and not self._settings_open:
            self._hud_timer.start()

    def _on_hud_timeout(self) -> None:
        if self._closing or self._user_scrubbing or self._settings_open or self._locked:
            return
        self._set_hud_visible(False)

    def _retry_playback(self) -> None:
        self._using_fallback = False
        self._load_active_source()

    def _show_error(self, msg: str) -> None:
        self.error_label.setText(msg)
        self.error_banner.setVisible(True)
        self.status_badge.setText("Error")

    # -------------------------------------------------------- subtitles
    def _populate_sub_chips(self, select_label: str = "") -> None:
        items = ["Off", *[opt["label"] for opt in self._subtitle_options], "Load .srt/.vtt"]
        chosen = "Off"
        if select_label:
            for opt in self._subtitle_options:
                if (
                    opt["label"].lower() == select_label.lower()
                    or opt["lang"].lower() == select_label.lower()
                ):
                    chosen = opt["label"]
                    break
        self._selected_sub_chip = chosen
        self.sub_chips.set_items(items, chosen)

    def _activate_subtitle_by_key(self, key: str) -> None:
        for opt in self._subtitle_options:
            if opt["label"].lower() == key.lower() or opt["lang"].lower() == key.lower():
                self._selected_sub_chip = opt["label"]
                self.sub_chips.set_current(opt["label"])
                self._load_subtitle_source(opt["url"], opt["label"])
                return

    def _on_sub_chip_selected(self, label: str) -> None:
        if label == "Off":
            self._selected_sub_chip = "Off"
            self._sub_generation += 1
            self._sub_cues = []
            self._sub_starts = []
            self._last_cue_text = ""
            self.sub_overlay.setVisible(False)
            return
        if label == "Load .srt/.vtt":
            path, _ = QFileDialog.getOpenFileName(
                self, "Load Subtitle File", "", "Subtitle Files (*.srt *.vtt);;All Files (*)"
            )
            if path:
                lbl = Path(path).name
                self._subtitle_options.append(
                    {"lang": "local", "label": lbl, "url": path, "is_local": True}
                )
                self._populate_sub_chips(select_label=lbl)
                self._load_subtitle_source(path, lbl)
            else:
                self.sub_chips.set_current(self._selected_sub_chip)
            return
        for opt in self._subtitle_options:
            if opt["label"] == label:
                self._selected_sub_chip = label
                self._load_subtitle_source(opt["url"], opt["label"])
                return

    def _load_subtitle_source(self, source_url: str, label: str) -> None:
        self._sub_generation += 1
        gen = self._sub_generation
        p = Path(source_url)
        if p.is_file():
            try:
                raw = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                raw = ""
            self._on_subtitles_loaded(gen, label, _parse_subtitles_text(raw))
            return

        headers = dict(self.target.get("headers") or {})
        self.status_badge.setText(f"Loading CC: {label}...")

        def _worker() -> None:
            cues: list[tuple[int, int, str]] = []
            try:
                req = urllib.request.Request(
                    source_url,
                    headers={"User-Agent": headers.get("User-Agent", "Mozilla/5.0"), **headers},
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                cues = _parse_subtitles_text(raw)
            except Exception:
                cues = []
            self._signals.subtitles_loaded.emit(gen, label, cues)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_subtitles_loaded(self, gen: int, label: str, cues_obj: object) -> None:
        if self._closing or gen != self._sub_generation:
            return
        cues = list(cues_obj) if isinstance(cues_obj, list) else []
        self._sub_cues = cues
        self._sub_starts = [c[0] for c in cues]
        self._last_cue_text = ""
        if cues:
            self.status_badge.setText(f"{self._selected_quality.split(' (')[0]} · CC: {label}")
            self._update_subtitle_cue(self._player.position())
        else:
            self.sub_overlay.setVisible(False)
            self.status_badge.setText("Subtitle unavailable")

    def _update_subtitle_cue(self, pos_ms: int) -> None:
        if not self._sub_cues:
            if self.sub_overlay.isVisible():
                self.sub_overlay.setVisible(False)
            return
        idx = bisect.bisect_right(self._sub_starts, pos_ms) - 1
        cue_text = ""
        while idx >= 0:
            start_ms, end_ms, txt = self._sub_cues[idx]
            if start_ms <= pos_ms <= end_ms:
                cue_text = txt
                break
            if pos_ms - start_ms > 15_000:
                break
            idx -= 1
        if cue_text == self._last_cue_text and self.sub_overlay.isVisible() == bool(cue_text):
            return
        self._last_cue_text = cue_text
        if not cue_text:
            self.sub_overlay.setVisible(False)
            return
        self.sub_overlay.setText(cue_text)
        self._reposition_subtitle_overlay()
        self.sub_overlay.setVisible(True)
        self.sub_overlay.raise_()

    def _reposition_subtitle_overlay(self) -> None:
        vp = getattr(self, "_viewport", None)
        if vp is None or not self.sub_overlay.text():
            return
        max_w = max(240, int(vp.width() * 0.78))
        self.sub_overlay.setMaximumWidth(max_w)
        self.sub_overlay.adjustSize()
        w = min(max_w, self.sub_overlay.sizeHint().width() + 8)
        h = self.sub_overlay.sizeHint().height()
        x = max(12, (vp.width() - w) // 2)
        bottom_pad = (self._bottom_hud.height() + 26) if (self._hud_visible and not self._locked) else 24
        y = max(68, vp.height() - h - bottom_pad)
        self.sub_overlay.setGeometry(x, y, w, h)

    def _layout_overlays(self) -> None:
        vp = getattr(self, "_viewport", None)
        if vp is None:
            return
        w, h = vp.width(), vp.height()
        if w <= 0 or h <= 0:
            return

        top_h = 64
        self._top_hud.setGeometry(0, 0, w, top_h)

        bh_h = max(54, self._bottom_hud.sizeHint().height())
        self._bottom_hud.setGeometry(16, max(top_h + 8, h - bh_h - 14), max(280, w - 32), bh_h)

        cw = self._center_hud.sizeHint().width()
        ch = self._center_hud.sizeHint().height()
        self._center_hud.setGeometry((w - cw) // 2, (h - ch) // 2, cw, ch)
        self._center_hud.setVisible(self._hud_visible and not self._locked and not self._settings_open)

        self._unlock_pill.adjustSize()
        uw, uh = self._unlock_pill.width(), self._unlock_pill.height()
        self._unlock_pill.setGeometry((w - uw) // 2, max(20, h - uh - 26), uw, uh)

        if self._settings_open:
            sw = min(430, max(280, w - 32))
            sh = min(h - top_h - bh_h - 28, max(240, self._settings_sheet.sizeHint().height() + 40))
            sx = max(16, w - sw - 16)
            sy = max(top_h + 4, h - bh_h - sh - 22)
            self._settings_sheet.setGeometry(sx, sy, sw, sh)

        for overlay in (self._center_hud, self._top_hud, self._bottom_hud, self.sub_overlay, self._unlock_pill, self._settings_sheet):
            overlay.raise_()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_windows_dark_titlebar(self)
        self._layout_overlays()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._layout_overlays()
        if self.sub_overlay.isVisible():
            self._reposition_subtitle_overlay()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj in (self._viewport, self.video_widget, self._audio_banner):
            etype = event.type()
            if etype == QEvent.MouseMove:
                pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.pos()
                if (pos - self._last_mouse_pos).manhattanLength() >= 4:
                    self._last_mouse_pos = pos
                    if not self._locked and not self._settings_open:
                        self._wake_hud()
            elif etype == QEvent.MouseButtonPress:
                if self._settings_open:
                    self._close_settings_sheet()
                elif self._locked:
                    self._wake_hud()
                else:
                    self._set_hud_visible(not self._hud_visible)
                    if self._hud_visible:
                        self._hud_timer.start()
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key_Space:
            if not event.isAutoRepeat():
                self._toggle_play()
                self._wake_hud()
            return
        if key == Qt.Key_Left:
            self._seek_relative(-10_000)
            self._wake_hud()
            return
        if key == Qt.Key_Right:
            self._seek_relative(10_000)
            self._wake_hud()
            return
        if key == Qt.Key_Escape:
            if self._settings_open:
                self._close_settings_sheet()
                return
            if self.isFullScreen():
                self._toggle_fullscreen()
                return
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closing = True
        self._hud_timer.stop()
        self._unlock_timer.stop()
        self._sync_timer.stop()
        self._stall_timer.stop()
        self._player.stop()
        self._slave_audio.stop()
        super().closeEvent(event)

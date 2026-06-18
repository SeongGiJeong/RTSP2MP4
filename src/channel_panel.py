"""Single RTSP channel: preview, connect, record (CH1–CH4)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import threading
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .bitrate_chart import BitrateChart
from .bookmarks import Bookmark
from .preview_worker import PreviewWorker
from .paths import recording_day_dir, recordings_dir, save_channel_recordings_dir
from .recorder import Recorder
from .recording_settings_dialog import RecordingSettingsDialog
from .recording_settings import (
    format_recording_info_lines,
    load_channel_name_tag,
    load_scene_reference_enabled,
    load_scene_similarity_percent,
    sanitize_filename_tag,
    save_channel_name_tag,
)
from .scene_gate import (
    SceneGateHysteresis,
    load_reference_bgr,
    qimage_to_bgr,
    similarity_score,
)

PREVIEW_W = 384
PREVIEW_H = 200
PREVIEW_MIN_W = 120
PREVIEW_MIN_H = 48
PREVIEW_ASPECT_W = 16
PREVIEW_ASPECT_H = 9
CHART_COL_W = 128
CHART_MIN_W = 72
CONTROLS_MIN_W = 280
BODY_COL_GAP = 10
PANEL_MIN_W = PREVIEW_MIN_W + CONTROLS_MIN_W + CHART_COL_W + BODY_COL_GAP * 2
PANEL_TITLE_H = 28
PANEL_INNER_GAP = 4
BTN_W = 72
TITLE_TAG_MIN_W = 24
TITLE_TAG_MAX_W = 96
TITLE_ROW_GAP = 4
BTN_ROW_GAP = 4
RECORD_INFO_ROW_GAP = 2
LABEL_COL_W = 40

CHANNEL_CHROME_H = PANEL_TITLE_H + PANEL_INNER_GAP
SLOT_MIN_H = 150


class ChannelPanel(QWidget):
    """One channel: same behavior as the original single-stream UI."""

    recording_stopped = pyqtSignal(object)
    recording_start_ok = pyqtSignal(object)
    recording_start_failed = pyqtSignal(str)
    recording_chunk_started = pyqtSignal(object)
    activity_changed = pyqtSignal()

    THREAD_WAIT_MS_NORMAL = 2500
    THREAD_WAIT_MS_QUIT = 800
    SCENE_MATCH_STOP_DELAY_MS = 1500
    SCENE_CHECK_INTERVAL_SEC = 0.5
    PREVIEW_STALL_SEC = 25.0

    _TITLE_STYLE = "font-weight: bold; color: #000; font-size: 14px;"
    _RECORD_INFO_STYLE = "font-weight: normal; color: #000; font-size: 12px;"
    _STATUS_STYLE_IDLE = "font-weight: normal; color: #000;"
    _STATUS_STYLE_RECORDING = "font-weight: bold; color: #cc0000;"

    def __init__(self, channel_id: str, *, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.channel_id = channel_id
        self._enabled = channel_id == "CH1"
        self._bookmarks: list[Bookmark] = []

        self._video_worker: PreviewWorker | None = None
        self._retired_workers: list[PreviewWorker] = []
        self._recorder = Recorder()
        self._recorder.set_chunk_started_hook(self.recording_chunk_started.emit)
        self.recording_chunk_started.connect(self._on_recording_chunk_started)
        self.recording_stopped.connect(self._on_recording_stop_finished)
        self.recording_start_ok.connect(self._on_recording_start_ok)
        self.recording_start_failed.connect(self._on_recording_start_failed)

        self._recording_ui_active = False
        self._record_watch = QTimer(self)
        self._record_watch.setInterval(2000)
        self._record_watch.timeout.connect(self._on_recording_watchdog)
        self._connected = False
        self._current_url = ""
        self._chart_expanded = False
        self._header_host: QWidget | None = None
        self._header_controls_spacer: QWidget | None = None
        self._header_chart_spacer: QWidget | None = None
        self._body_host: QWidget | None = None
        self._controls_host: QWidget | None = None
        self._chart_host: QWidget | None = None
        self._path_btn: QPushButton | None = None
        self._settings_btn: QPushButton | None = None
        self._scene_similarity_percent = load_scene_similarity_percent(
            self.channel_id
        )
        self._scene_reference_enabled = load_scene_reference_enabled(
            self.channel_id
        )
        self._scene_hysteresis = SceneGateHysteresis(match_checks=2, unmatch_checks=1)
        self._scene_ref_bgr = load_reference_bgr(self.channel_id)
        self._last_scene_check = 0.0
        self._scene_gate_evaluated = False
        self._scene_auto_resume_armed = False
        self._scene_stop_timer = QTimer(self)
        self._scene_stop_timer.setSingleShot(True)
        self._scene_stop_timer.timeout.connect(self._on_scene_match_stop_timer)
        self._last_preview_frame_at = 0.0
        self._preview_watch = QTimer(self)
        self._preview_watch.setInterval(10000)
        self._preview_watch.timeout.connect(self._on_preview_watchdog)

        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        self._title_host = QWidget()
        title_row = QHBoxLayout(self._title_host)
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(TITLE_ROW_GAP)

        self._title = QLabel(self.channel_id)
        self._title.setStyleSheet(self._TITLE_STYLE)
        self._title.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        title_row.addWidget(self._title)

        self._title_tag_edit = QLineEdit()
        self._title_tag_edit.setPlaceholderText("파일명 태그")
        self._title_tag_edit.setText(load_channel_name_tag(self.channel_id))
        self._title_tag_edit.setMinimumWidth(TITLE_TAG_MIN_W)
        self._title_tag_edit.setMaximumWidth(TITLE_TAG_MAX_W)
        self._title_tag_edit.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._title_tag_edit.editingFinished.connect(self._on_title_tag_saved)
        title_row.addWidget(self._title_tag_edit)
        title_row.addStretch(1)

        self._title_host.setFixedHeight(PANEL_TITLE_H)

        self._header_host = QWidget()
        header_outer = QHBoxLayout(self._header_host)
        header_outer.setContentsMargins(0, 0, 0, 0)
        header_outer.setSpacing(BODY_COL_GAP)
        header_outer.addWidget(self._title_host)
        self._header_controls_spacer = QWidget()
        header_outer.addWidget(self._header_controls_spacer)
        self._header_chart_spacer = QWidget()
        header_outer.addWidget(self._header_chart_spacer)
        self._header_host.setFixedHeight(PANEL_TITLE_H)
        outer.addWidget(self._header_host)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(BODY_COL_GAP)

        self._preview = QLabel("저장된 주소를 선택한 뒤 [연결]을 누르세요.")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setFixedSize(PREVIEW_W, PREVIEW_H)
        self._preview.setStyleSheet(
            "QLabel { background: #1a1a2e; color: #aaa; border: 1px solid #333; }"
        )
        body.addWidget(self._preview)

        controls = QVBoxLayout()
        controls.setSpacing(6)

        addr_row = QHBoxLayout()
        addr_row.setSpacing(6)
        addr_prefix = QLabel("주소 :")
        addr_prefix.setFixedWidth(LABEL_COL_W)
        addr_prefix.setStyleSheet("color: #000;")
        addr_row.addWidget(addr_prefix)
        self._url_combo = QComboBox()
        self._url_combo.setEditable(True)
        self._url_combo.lineEdit().setPlaceholderText("목록 선택 또는 직접 입력")
        self._url_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._url_combo.setMinimumWidth(320)
        addr_row.addWidget(self._url_combo, stretch=1)
        controls.addLayout(addr_row)

        self._connect_btn = QPushButton("재연결")
        self._connect_btn.setFixedWidth(BTN_W)
        self._connect_btn.clicked.connect(self._on_connect)
        self._disconnect_btn = QPushButton("연결 중지")
        self._disconnect_btn.setFixedWidth(BTN_W)
        self._disconnect_btn.setEnabled(False)
        self._disconnect_btn.clicked.connect(self._on_disconnect)

        self._record_btn = QPushButton("녹화")
        self._record_btn.setFixedWidth(BTN_W)
        self._record_btn.setEnabled(False)
        self._record_btn.clicked.connect(self._on_record)
        self._stop_btn = QPushButton("중지")
        self._stop_btn.setFixedWidth(BTN_W)
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(lambda: self._on_stop_record(manual=True))

        self._settings_btn = QPushButton("녹화 설정")
        self._settings_btn.setFixedWidth(BTN_W)
        self._settings_btn.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._settings_btn.clicked.connect(self._on_recording_settings)
        self._path_btn = QPushButton("경로 편집")
        self._path_btn.setFixedWidth(BTN_W)
        self._path_btn.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._path_btn.clicked.connect(self._on_edit_recordings_path)

        self._mute_check = QCheckBox("음소거")
        self._mute_check.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._mute_check.toggled.connect(self._on_mute_toggled)

        self._button_panel = QWidget()
        self._button_panel.setFixedWidth(BTN_W * 2 + BTN_ROW_GAP)
        btn_grid = QGridLayout(self._button_panel)
        btn_grid.setContentsMargins(0, 0, 0, 0)
        btn_grid.setHorizontalSpacing(BTN_ROW_GAP)
        btn_grid.setVerticalSpacing(BTN_ROW_GAP)
        btn_grid.addWidget(self._connect_btn, 0, 0)
        btn_grid.addWidget(self._disconnect_btn, 0, 1)
        btn_grid.addWidget(self._record_btn, 1, 0)
        btn_grid.addWidget(self._stop_btn, 1, 1)
        btn_grid.addWidget(self._settings_btn, 2, 1)
        btn_grid.addWidget(self._path_btn, 3, 1)
        btn_grid.addWidget(
            self._mute_check,
            4,
            1,
            alignment=Qt.AlignmentFlag.AlignLeft,
        )

        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        status_prefix = QLabel("상태 :")
        status_prefix.setFixedWidth(LABEL_COL_W)
        status_prefix.setStyleSheet("color: #000;")
        status_row.addWidget(status_prefix)
        self._status = QLabel()
        self._status.setWordWrap(True)
        self._status.setStyleSheet(self._STATUS_STYLE_IDLE)
        status_row.addWidget(self._status, stretch=1)

        self._record_info_host = QWidget()
        record_info = QVBoxLayout(self._record_info_host)
        record_info.setContentsMargins(0, 0, 0, 0)
        record_info.setSpacing(RECORD_INFO_ROW_GAP)
        self._record_info_labels: list[QLabel] = []
        for _ in range(6):
            lbl = QLabel()
            lbl.setWordWrap(True)
            lbl.setStyleSheet(self._RECORD_INFO_STYLE)
            lbl.setAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
            )
            record_info.addWidget(lbl)
            self._record_info_labels.append(lbl)

        self._controls_left_host = QWidget()
        self._controls_left_host.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        left_col = QVBoxLayout(self._controls_left_host)
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(6)
        left_col.addLayout(status_row)
        left_col.addStretch(1)
        left_col.addWidget(
            self._record_info_host,
            alignment=Qt.AlignmentFlag.AlignBottom,
        )

        controls_body = QHBoxLayout()
        controls_body.setContentsMargins(0, 0, 0, 0)
        controls_body.setSpacing(BTN_ROW_GAP)
        controls_body.addWidget(self._controls_left_host, stretch=1)
        controls_body.addWidget(
            self._button_panel,
            alignment=Qt.AlignmentFlag.AlignTop,
        )
        controls.addLayout(controls_body, stretch=1)

        self._controls_host = QWidget()
        self._controls_host.setLayout(controls)
        self._controls_host.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Ignored,
        )
        body.addWidget(self._controls_host, stretch=1)

        chart_col = QVBoxLayout()
        chart_col.setSpacing(4)
        self._chart_toggle = QCheckBox("전송률[Mbps]")
        self._chart_toggle.setToolTip("최근 60초 수신 속도")
        self._chart_toggle.toggled.connect(self._on_chart_visibility)
        chart_col.addWidget(self._chart_toggle, alignment=Qt.AlignmentFlag.AlignTop)
        self._chart = BitrateChart()
        self._chart.setVisible(False)
        self._chart.setFixedSize(0, 0)
        chart_col.addWidget(self._chart, alignment=Qt.AlignmentFlag.AlignTop)
        chart_col.addStretch()
        self._chart_host = QWidget()
        self._chart_host.setFixedWidth(CHART_COL_W)
        self._chart_host.setLayout(chart_col)
        body.addWidget(self._chart_host)

        self._body_host = QWidget()
        self._body_host.setFixedHeight(PREVIEW_H)
        self._body_host.setLayout(body)
        outer.addWidget(self._body_host)
        self._refresh_recording_info_labels()

        self.setMinimumWidth(PANEL_MIN_W)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.height() >= SLOT_MIN_H:
            self._apply_block_geometry(self.width(), self.height())

    def _title_fixed_width(self) -> int:
        return self._title.sizeHint().width() + TITLE_ROW_GAP

    def _fit_title_tag_width(self, preview_w: int) -> None:
        """CH1·태그는 왼쪽, 음소거는 프리뷰 오른쪽 — 태그 너비만 조절."""
        tag_w = preview_w - self._title_fixed_width()
        tag_w = max(TITLE_TAG_MIN_W, min(TITLE_TAG_MAX_W, tag_w))
        self._title_tag_edit.setFixedWidth(tag_w)

    def _apply_block_geometry(self, w: int, h: int) -> None:
        if w < PANEL_MIN_W or h < SLOT_MIN_H:
            return
        title_h = PANEL_TITLE_H
        body_h = max(PREVIEW_MIN_H, h - title_h - PANEL_INNER_GAP)
        preview_h = body_h

        chart_w = max(CHART_MIN_W, min(CHART_COL_W, w // 7))
        content_w = max(1, w - BODY_COL_GAP * 2)
        ideal_preview_w = max(
            PREVIEW_MIN_W,
            int(preview_h * PREVIEW_ASPECT_W / PREVIEW_ASPECT_H),
        )

        # 프리뷰·컨트롤·차트 열 너비를 명시적으로 나눠 겹침 방지
        preview_w = min(ideal_preview_w, content_w - chart_w - CONTROLS_MIN_W)
        preview_w = max(PREVIEW_MIN_W, preview_w)
        controls_w = content_w - chart_w - preview_w
        if controls_w < CONTROLS_MIN_W:
            controls_w = CONTROLS_MIN_W
            preview_w = max(PREVIEW_MIN_W, content_w - chart_w - controls_w)
            controls_w = content_w - chart_w - preview_w

        btn_block_w = BTN_W * 2 + BTN_ROW_GAP
        combo_min = max(80, controls_w - btn_block_w - BTN_ROW_GAP - 6)
        self._url_combo.setMinimumWidth(min(320, combo_min))
        if self._button_panel is not None:
            self._button_panel.setFixedWidth(btn_block_w)

        if self._title_host is not None:
            self._title_host.setFixedWidth(preview_w)
            self._title_host.setFixedHeight(title_h)
            self._fit_title_tag_width(preview_w)
        if self._header_controls_spacer is not None:
            self._header_controls_spacer.setFixedWidth(max(1, controls_w))
        if self._header_chart_spacer is not None:
            self._header_chart_spacer.setFixedWidth(chart_w)
        if self._header_host is not None:
            self._header_host.setFixedHeight(title_h)
        self._preview.setFixedSize(preview_w, preview_h)
        if self._body_host is not None:
            self._body_host.setFixedHeight(body_h)
        if self._controls_host is not None:
            self._controls_host.setFixedWidth(max(1, controls_w))
            self._controls_host.setFixedHeight(body_h)
        if self._chart_host is not None:
            self._chart_host.setFixedWidth(chart_w)
        if self._chart_expanded:
            self._chart.setFixedSize(chart_w, preview_h)
        else:
            self._chart.setFixedSize(0, 0)

    def set_block_height(self, block_h: int, *, width: int | None = None) -> None:
        """채널 블록 전체 높이(전체화면 채널 영역의 1/4 슬롯)."""
        block_h = max(SLOT_MIN_H, block_h)
        self.setFixedHeight(block_h)
        w = width if width and width > 0 else self.width()
        if w > 0:
            self._apply_block_geometry(w, block_h)

    def is_enabled(self) -> bool:
        return self._enabled

    def set_channel_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.setVisible(enabled)
        if not enabled:
            self.setFixedHeight(0)
            self.setMinimumHeight(0)
            self.setMaximumHeight(0)
            self._reset_connection_idle_state()
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            sp = self.sizePolicy()
            sp.setVerticalPolicy(QSizePolicy.Policy.Fixed)
            self.setSizePolicy(sp)

    def set_bookmarks(self, bookmarks: list[Bookmark], *, select_url: str | None = None) -> None:
        self._bookmarks = bookmarks
        self._populate_url_combo(select_url=select_url)

    def reload_scene_from_settings(self) -> None:
        self._scene_similarity_percent = load_scene_similarity_percent(
            self.channel_id
        )
        self._scene_reference_enabled = load_scene_reference_enabled(
            self.channel_id
        )
        self._scene_ref_bgr = load_reference_bgr(self.channel_id)
        self._scene_hysteresis.reset()
        self._scene_gate_evaluated = False
        self._scene_stop_timer.stop()

    def is_recording_active(self) -> bool:
        return self._recording_ui_active or self._recorder.is_recording

    def is_busy(self) -> bool:
        """연결 중·연결됨·녹화 중."""
        return (
            self._video_worker is not None
            or self._connected
            or self.is_recording_active()
        )

    def locked_url(self) -> str | None:
        url = self._current_url.strip()
        if not url:
            return None
        if self._video_worker is not None or self.is_recording_active():
            return url
        return None

    def shutdown(self, *, fast_quit: bool = False) -> None:
        self._scene_stop_timer.stop()
        self._scene_auto_resume_armed = False
        self._record_watch.stop()
        self._recording_ui_active = False
        self._recorder.stop()
        self._disconnect_preview(fast_quit=fast_quit)

    def emergency_shutdown(self) -> None:
        self.shutdown(fast_quit=True)

    @staticmethod
    def _format_address_value(name: str, url: str) -> str:
        nm = (name or "").strip()
        u = (url or "").strip()
        if not u:
            return "(없음)"
        if nm:
            return f"{nm}: {u}"
        return u

    def _parse_url_from_display(self, text: str) -> str:
        raw = (text or "").strip()
        if not raw:
            return ""
        low = raw.lower()
        if low.startswith(("rtsp://", "rtsps://")):
            return raw
        for marker in (": rtsp://", ": rtsps://"):
            idx = raw.lower().find(marker)
            if idx >= 0:
                return raw[idx + 2 :].strip()
        return raw

    def _current_url_from_ui(self) -> str:
        idx = self._url_combo.currentIndex()
        if idx >= 0:
            data = self._url_combo.itemData(idx, Qt.ItemDataRole.UserRole)
            if data is not None:
                url = str(data).strip()
                if url:
                    return url
        return self._parse_url_from_display(self._url_combo.currentText())

    def _combo_label(self, b: Bookmark) -> str:
        return self._format_address_value(
            (b.get("name") or "").strip(),
            (b.get("url") or "").strip(),
        )

    def _populate_url_combo(self, select_url: str | None = None) -> None:
        pick = (select_url or self._current_url_from_ui()).strip()
        self._url_combo.blockSignals(True)
        self._url_combo.clear()
        for b in self._bookmarks:
            url = (b.get("url") or "").strip()
            if not url:
                continue
            self._url_combo.addItem(self._combo_label(b), url)
        if pick:
            for i in range(self._url_combo.count()):
                if self._url_combo.itemData(i, Qt.ItemDataRole.UserRole) == pick:
                    self._url_combo.setCurrentIndex(i)
                    break
            else:
                self._url_combo.setEditText(pick)
        elif self._url_combo.count() > 0:
            self._url_combo.setCurrentIndex(0)
        self._url_combo.blockSignals(False)

    def _refresh_connection_status(self) -> None:
        if not self._current_url.strip():
            self._status.setText("")
            self._status.setStyleSheet(self._STATUS_STYLE_IDLE)
            return
        if self._video_worker and not self._connected:
            self._status.setText("연결 중")
            self._status.setStyleSheet(self._STATUS_STYLE_IDLE)
            return
        if not self._connected:
            self._status.setText("")
            self._status.setStyleSheet(self._STATUS_STYLE_IDLE)
            return
        if self.is_recording_active():
            self._status.setText("연결, 녹화 중")
            self._status.setStyleSheet(self._STATUS_STYLE_RECORDING)
        else:
            self._status.setText("연결, 녹화 중지")
            self._status.setStyleSheet(self._STATUS_STYLE_IDLE)

    def _filename_name_tag(self) -> str:
        text = self._title_tag_edit.text().strip()
        if text:
            return sanitize_filename_tag(text)
        return load_channel_name_tag(self.channel_id)

    def _refresh_recording_info_labels(
        self,
        *,
        first_chunk_at: datetime | None = None,
        save_dir: Path | None = None,
        name_tag: str | None = None,
    ) -> None:
        lines = format_recording_info_lines(
            channel=self.channel_id,
            first_chunk_at=first_chunk_at,
            save_dir=save_dir,
            name_tag=(
                name_tag
                if name_tag is not None
                else self._filename_name_tag()
            ),
        )
        for lbl, text in zip(self._record_info_labels, lines, strict=True):
            lbl.setText(text)

    def _on_edit_recordings_path(self) -> None:
        if self.is_recording_active():
            QMessageBox.information(
                self,
                self.channel_id,
                "녹화 중에는 저장 경로를 바꿀 수 없습니다.\n"
                "먼저 [중지]를 눌러 주세요.",
            )
            return
        start = str(recordings_dir(self.channel_id))
        picked = QFileDialog.getExistingDirectory(
            self,
            f"{self.channel_id} 녹화 파일 저장 폴더",
            start,
            QFileDialog.Option.ShowDirsOnly,
        )
        if not picked:
            return
        path = Path(picked)
        try:
            path.mkdir(parents=True, exist_ok=True)
            save_channel_recordings_dir(self.channel_id, path)
        except OSError as exc:
            QMessageBox.warning(
                self,
                self.channel_id,
                f"폴더를 사용할 수 없습니다.\n{exc}",
            )
            return
        self._refresh_recording_info_labels()

    def _on_recording_settings(self) -> None:
        if self.is_recording_active():
            QMessageBox.information(
                self,
                "녹화 설정",
                f"{self.channel_id}: 녹화 중에는 설정을 바꿀 수 없습니다.\n"
                "[중지] 후 다시 설정해 주세요.",
            )
            return
        if RecordingSettingsDialog.run(self, channel_id=self.channel_id):
            self.reload_scene_from_settings()
            self._refresh_recording_info_labels()

    def _set_recording_controls(self, *, active: bool) -> None:
        self._record_btn.setEnabled(self._connected and not active)
        self._stop_btn.setEnabled(active)
        self._title_tag_edit.setEnabled(not active)
        self._url_combo.setEnabled(not active)
        if self._path_btn is not None:
            self._path_btn.setEnabled(not active)
        if self._settings_btn is not None:
            self._settings_btn.setEnabled(not active)
        if active:
            self._connect_btn.setEnabled(False)
            self._disconnect_btn.setEnabled(False)
        else:
            self._refresh_connect_buttons()

    def _refresh_connect_buttons(self) -> None:
        if self.is_recording_active():
            self._connect_btn.setEnabled(False)
            self._disconnect_btn.setEnabled(False)
            return
        worker_active = self._video_worker is not None
        if worker_active:
            self._disconnect_btn.setEnabled(True)
            self._connect_btn.setEnabled(self._connected)
        else:
            self._disconnect_btn.setEnabled(False)
            self._connect_btn.setEnabled(True)
            self._connect_btn.setText("재연결")

    def _restore_recording_idle_ui(self) -> None:
        self._recording_ui_active = False
        self._record_watch.stop()
        self._refresh_recording_info_labels()
        self._set_recording_controls(active=False)
        self._refresh_connection_status()
        self.activity_changed.emit()

    def _on_title_tag_saved(self) -> None:
        if self._recorder.is_recording:
            self._title_tag_edit.setText(load_channel_name_tag(self.channel_id))
            return
        saved = save_channel_name_tag(
            self.channel_id, self._title_tag_edit.text()
        )
        self._title_tag_edit.setText(saved)
        self._refresh_recording_info_labels()

    def _on_recording_chunk_started(self, wall_start: object) -> None:
        if not self._recording_ui_active or not isinstance(wall_start, datetime):
            return
        self._refresh_recording_info_labels(
            first_chunk_at=wall_start,
            save_dir=recording_day_dir(wall_start, self.channel_id),
        )

    def _on_chart_visibility(self, visible: bool) -> None:
        if visible == self._chart_expanded:
            return
        self._chart_expanded = visible
        self._chart.setVisible(visible)
        self._apply_block_geometry(self.width(), self.height())

    def _on_connect(self) -> None:
        if self.is_recording_active():
            QMessageBox.information(
                self,
                self.channel_id,
                "녹화 중에는 주소를 변경하거나 재연결할 수 없습니다.\n"
                "먼저 [중지]를 눌러 녹화를 종료해 주세요.",
            )
            return
        url = self._current_url_from_ui()
        if not url:
            QMessageBox.warning(
                self,
                self.channel_id,
                "RTSP 주소를 선택하거나 입력하세요.",
            )
            return
        if not url.lower().startswith(("rtsp://", "rtsps://")):
            QMessageBox.warning(self, self.channel_id, "올바른 RTSP 주소가 아닙니다.")
            return

        self._disconnect_preview(fast_quit=False)
        self._connect_btn.setText("연결 중…")
        self._scene_hysteresis.reset()
        self._scene_gate_evaluated = False
        self._scene_auto_resume_armed = False
        self._scene_stop_timer.stop()
        self._chart.clear()
        self._current_url = url
        self._populate_url_combo(select_url=url)
        self._start_preview_worker(url)
        self._refresh_connect_buttons()
        self._refresh_connection_status()

    def _reset_connection_idle_state(self) -> None:
        self._scene_stop_timer.stop()
        self._scene_hysteresis.reset()
        self._scene_gate_evaluated = False
        self._scene_auto_resume_armed = False
        self._disconnect_preview(fast_quit=False)
        self._current_url = ""
        self._preview.clear()
        self._preview.setText("저장된 주소를 선택한 뒤 [연결]을 누르세요.")
        self._chart.clear()
        self._refresh_connect_buttons()
        self._refresh_connection_status()

    def _on_disconnect(self) -> None:
        if self.is_recording_active():
            QMessageBox.information(
                self,
                self.channel_id,
                "녹화 중에는 연결을 끊을 수 없습니다.\n"
                "먼저 [중지]를 눌러 녹화를 종료해 주세요.",
            )
            return
        if not self._video_worker:
            return
        self._reset_connection_idle_state()

    def _on_connect_aborted(self, message: str) -> None:
        QMessageBox.warning(self, self.channel_id, message)
        self._reset_connection_idle_state()

    def _start_preview_worker(self, url: str) -> None:
        self._last_preview_frame_at = time.monotonic()
        self._video_worker = PreviewWorker()
        self._video_worker.frame_ready.connect(self._on_frame)
        self._video_worker.stats_ready.connect(self._chart.add_sample)
        self._video_worker.status_changed.connect(self._on_video_status)
        self._video_worker.connection_failed.connect(self._on_fatal_error)
        self._video_worker.connection_aborted.connect(self._on_connect_aborted)
        self._video_worker.set_url(url)
        self._video_worker.set_auto_reconnect(True)
        self._video_worker.set_muted(self._mute_check.isChecked())
        self._video_worker.start()
        self._preview_watch.start()

    def _restart_preview_same_url(self) -> None:
        url = self._current_url.strip()
        if not url.lower().startswith(("rtsp://", "rtsps://")):
            return
        self._disconnect_preview(fast_quit=False)
        self._connect_btn.setText("재연결 중…")
        self._start_preview_worker(url)
        self._refresh_connect_buttons()
        self._refresh_connection_status()

    def _on_preview_watchdog(self) -> None:
        if not self._video_worker or not self._current_url:
            return
        if self._last_preview_frame_at <= 0:
            return
        if time.monotonic() - self._last_preview_frame_at < self.PREVIEW_STALL_SEC:
            return
        self._restart_preview_same_url()

    def _on_mute_toggled(self, muted: bool) -> None:
        if self._video_worker:
            self._video_worker.set_muted(muted)

    def _disconnect_preview(self, *, fast_quit: bool = False) -> None:
        self._preview_watch.stop()
        worker = self._video_worker
        self._video_worker = None
        if worker:
            worker.set_auto_reconnect(False)
            for signal, slot in (
                (worker.frame_ready, self._on_frame),
                (worker.stats_ready, self._chart.add_sample),
                (worker.status_changed, self._on_video_status),
                (worker.connection_failed, self._on_fatal_error),
                (worker.connection_aborted, self._on_connect_aborted),
            ):
                try:
                    signal.disconnect(slot)
                except TypeError:
                    pass
            worker.stop()
            ms = self.THREAD_WAIT_MS_QUIT if fast_quit else self.THREAD_WAIT_MS_NORMAL
            if not worker.wait(ms):
                self._retired_workers.append(worker)
                worker.finished.connect(lambda w=worker: self._reap_worker(w))
        self._connected = False
        self._record_btn.setEnabled(False)
        self._refresh_connect_buttons()
        if not self._current_url.strip():
            self._refresh_connection_status()

    def _reap_worker(self, worker: PreviewWorker) -> None:
        try:
            worker.wait(2000)
        except Exception:
            pass
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)

    def _scene_threshold(self) -> float:
        return self._scene_similarity_percent / 100.0

    def _scene_monitoring_active(self) -> bool:
        return (
            self._scene_reference_enabled
            and self._scene_ref_bgr is not None
            and (self._scene_auto_resume_armed or self.is_recording_active())
        )

    def _check_scene_gate(self, image) -> None:
        if not self._scene_monitoring_active():
            return
        now = time.monotonic()
        if now - self._last_scene_check < self.SCENE_CHECK_INTERVAL_SEC:
            return
        self._last_scene_check = now
        threshold = self._scene_threshold()
        frame_bgr = qimage_to_bgr(image)
        score = similarity_score(frame_bgr, self._scene_ref_bgr)
        self._scene_gate_evaluated = True
        change = self._scene_hysteresis.feed(score, threshold)
        if change is None:
            return
        self._on_scene_gate_state_changed(change)

    def _on_scene_gate_state_changed(self, matched: bool) -> None:
        if matched:
            if self.is_recording_active():
                self._scene_stop_timer.stop()
                self._scene_stop_timer.start(self.SCENE_MATCH_STOP_DELAY_MS)
        else:
            self._scene_stop_timer.stop()
            if self._scene_auto_resume_armed and self._connected:
                self._try_scene_auto_record()

    def _on_scene_match_stop_timer(self) -> None:
        if not self._scene_hysteresis.matched:
            return
        self._try_scene_auto_stop()

    def _try_scene_auto_record(self) -> None:
        if not self._scene_auto_resume_armed or self._scene_hysteresis.matched:
            return
        if not self._scene_gate_evaluated or self._scene_ref_bgr is None:
            return
        if not self._connected:
            return
        if self._recorder.session_paused_for_scene:
            self._recorder.resume_after_scene_gate()
            return
        if self.is_recording_active():
            return
        self._on_record()

    def _try_scene_auto_stop(self) -> None:
        if not self._scene_hysteresis.matched:
            return
        self._on_scene_pause_record()

    def _on_scene_pause_record(self) -> None:
        if not self.is_recording_active():
            return
        if self._recorder.session_paused_for_scene:
            return
        self._scene_stop_timer.stop()
        self._recorder.pause_for_scene_gate()

    def _on_frame(self, image) -> None:
        if self.sender() is not self._video_worker:
            return
        self._last_preview_frame_at = time.monotonic()
        pw = self._preview.width()
        ph = self._preview.height()
        pixmap = QPixmap.fromImage(image)
        scaled = pixmap.scaled(
            pw,
            ph,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._preview.setPixmap(scaled)
        self._connected = True
        if self._scene_reference_enabled and self._scene_ref_bgr is not None:
            self._check_scene_gate(image)
        if not self._recording_ui_active:
            self._record_btn.setEnabled(self._connected and not self._recorder.is_recording)
        self._refresh_connection_status()

    def _on_video_status(self, text: str) -> None:
        sender = self.sender()
        if (
            sender is not None
            and sender is not self._video_worker
            and sender not in self._retired_workers
        ):
            return
        if text.startswith("연결 중") or text.startswith("재연결 중"):
            self._connect_btn.setText(text)
            self._refresh_connect_buttons()
            self._refresh_connection_status()
        elif text.startswith("연결됨"):
            self._connected = True
            self._connect_btn.setText("재연결")
            if not self._recording_ui_active:
                self._record_btn.setEnabled(True)
            self._refresh_connect_buttons()
            self._refresh_connection_status()
        elif text.startswith("연결 해제"):
            self._connected = False
            self._record_btn.setEnabled(False)
            self._refresh_connect_buttons()
            self._refresh_connection_status()

    def _on_fatal_error(self, message: str) -> None:
        QMessageBox.warning(self, self.channel_id, message)

    def _on_record(self) -> None:
        if not self._current_url or self._recorder.is_recording or not self._connected:
            if not self._connected:
                QMessageBox.warning(
                    self,
                    "녹화",
                    f"{self.channel_id}: 먼저 [연결]으로 미리보기가 나온 뒤 [녹화]를 눌러 주세요.",
                )
            return
        if self._scene_reference_enabled and self._scene_ref_bgr is not None:
            self._scene_auto_resume_armed = True
        name_tag = save_channel_name_tag(
            self.channel_id, self._title_tag_edit.text()
        )
        self._title_tag_edit.setText(name_tag)
        self._recording_ui_active = True
        self._set_recording_controls(active=True)
        self._refresh_connection_status()
        self.activity_changed.emit()
        url = self._current_url

        def work() -> None:
            try:
                session_dir = self._recorder.start(
                    url,
                    channel=name_tag,
                    settings_channel=self.channel_id,
                )
            except (FileNotFoundError, RuntimeError) as exc:
                self.recording_start_failed.emit(str(exc))
                return
            self.recording_start_ok.emit((session_dir, name_tag))

        threading.Thread(target=work, daemon=True).start()

    def _on_recording_start_ok(self, payload: object) -> None:
        session_dir, name_tag = payload  # type: ignore[misc]
        self._recording_ui_active = True
        self._record_watch.start()
        self._refresh_recording_info_labels(
            first_chunk_at=datetime.now(),
            save_dir=session_dir,
            name_tag=name_tag,
        )
        self._refresh_connection_status()
        self._connect_btn.setEnabled(False)
        self._disconnect_btn.setEnabled(False)
        self.activity_changed.emit()

    def _on_recording_start_failed(self, message: str) -> None:
        self._restore_recording_idle_ui()
        QMessageBox.critical(self, f"{self.channel_id} 녹화 실패", message)

    def _on_stop_record(self, *, manual: bool = True) -> None:
        if not self.is_recording_active():
            return
        if manual:
            self._scene_auto_resume_armed = False
        self._scene_stop_timer.stop()
        folder = self._recorder.output_path
        self._recording_ui_active = False
        self._record_watch.stop()
        self._set_recording_controls(active=False)
        self._record_btn.setEnabled(False)
        self._refresh_connection_status()
        self.activity_changed.emit()

        def work() -> None:
            self._recorder.stop()
            self.recording_stopped.emit(folder)

        threading.Thread(target=work, daemon=True).start()

    def _on_recording_stop_finished(self, _folder: object) -> None:
        self._restore_recording_idle_ui()
        if (
            self._current_url
            and self._last_preview_frame_at > 0
            and time.monotonic() - self._last_preview_frame_at > 3.0
        ):
            self._restart_preview_same_url()

    def _on_recording_watchdog(self) -> None:
        if not self._recording_ui_active:
            self._record_watch.stop()
            return
        if self._recorder.is_recording:
            return
        self._restore_recording_idle_ui()
        QMessageBox.warning(
            self,
            f"{self.channel_id} 녹화 중단",
            "녹화 스레드가 끝났습니다(구간 전환·RTSP 오류 등).\n"
            "미리보기는 계속될 수 있습니다.",
        )

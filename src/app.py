"""Main window: up to 4 RTSP channels (CH1–CH4)."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from .address_book_dialog import AddressBookDialog
from .bookmarks import Bookmark, load_bookmarks, save_bookmarks
from .channel_panel import PANEL_MIN_W, SLOT_MIN_H, ChannelPanel

CHANNEL_IDS = ("CH1", "CH2", "CH3", "CH4")
MAX_CHANNELS = len(CHANNEL_IDS)


class MainWindow(QMainWindow):
    SECTION_SPACING = 8
    CHANNEL_GAP = 12
    CHANNEL_LABEL_CB_SPACING = 10
    CHANNEL_GROUP_SPACING = 18
    INITIAL_WIDTH_RATIO = 0.5
    ROOT_H_MARGIN = 16

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("RTSP2MP4")
        self.setMinimumSize(PANEL_MIN_W + self.ROOT_H_MARGIN, SLOT_MIN_H + 80)

        self._exiting = False
        self._screen_hooked = False
        self._geometry_fitted = False
        self._fitting_window = False
        self._bookmarks: list[Bookmark] = load_bookmarks()
        self._panels: list[ChannelPanel] = []
        self._channel_checks: dict[str, QCheckBox] = {}

        central = QWidget()
        self.setCentralWidget(central)
        self._root_layout = QVBoxLayout(central)
        self._root_layout.setContentsMargins(8, 8, 8, 8)
        self._root_layout.setSpacing(self.SECTION_SPACING)
        self._root_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self._toolbar_host = QWidget()
        toolbar = QHBoxLayout(self._toolbar_host)
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(6)

        for i, ch_id in enumerate(CHANNEL_IDS):
            group = QWidget()
            group_layout = QHBoxLayout(group)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(self.CHANNEL_LABEL_CB_SPACING)

            label = QLabel(ch_id)
            label.setStyleSheet("color: #000;")
            group_layout.addWidget(label)

            cb = QCheckBox()
            if ch_id == "CH1":
                cb.setChecked(True)
                cb.setEnabled(False)
            else:
                cb.setChecked(False)
                cb.toggled.connect(
                    lambda checked, cid=ch_id: self._on_channel_toggled(cid, checked)
                )
            self._channel_checks[ch_id] = cb
            group_layout.addWidget(cb)
            toolbar.addWidget(group)
            if i < len(CHANNEL_IDS) - 1:
                toolbar.addSpacing(self.CHANNEL_GROUP_SPACING)

        toolbar.addStretch()

        self._edit_bookmark_btn = QPushButton("주소 편집")
        self._edit_bookmark_btn.clicked.connect(self._on_edit_bookmarks)
        toolbar.addWidget(self._edit_bookmark_btn)

        self._exit_btn = QPushButton("프로그램 종료")
        self._exit_btn.clicked.connect(self._on_exit_clicked)
        toolbar.addWidget(self._exit_btn)

        self._root_layout.addWidget(self._toolbar_host)

        self._channels_host = QWidget()
        self._channels_host.setMinimumHeight(0)
        self._channels_layout = QVBoxLayout(self._channels_host)
        self._channels_layout.setContentsMargins(0, 0, 0, 0)
        self._channels_layout.setSpacing(self.CHANNEL_GAP)
        self._channels_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        for ch_id in CHANNEL_IDS:
            panel = ChannelPanel(ch_id, parent=self._channels_host)
            panel.set_bookmarks(self._bookmarks)
            panel.activity_changed.connect(self._on_channel_activity_changed)
            self._panels.append(panel)
            if ch_id != "CH1":
                panel.set_channel_enabled(False)

        self._channels_scroll = QScrollArea()
        self._channels_scroll.setWidget(self._channels_host)
        self._channels_scroll.setWidgetResizable(False)
        self._channels_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._channels_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._channels_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._root_layout.addWidget(self._channels_scroll, stretch=0)

        self._relayout_channels(fit_window=False)
        self._refresh_global_controls()

    def prepare_first_show(self) -> None:
        """표시 전: 최대화 해제만 (크기·위치는 표시 후 프레임 기준으로 설정)."""
        self.setWindowState(Qt.WindowState.WindowNoState)

    def _frame_margins(self) -> tuple[int, int, int, int]:
        """클라이언트 영역 주변 프레임 여백 (left, top, right, bottom)."""
        fg = self.frameGeometry()
        cg = self.geometry()
        left = cg.x() - fg.x()
        top = cg.y() - fg.y()
        right = fg.right() - cg.right()
        bottom = fg.bottom() - cg.bottom()
        if top > 0 or bottom > 0:
            return left, top, right, bottom
        style = QApplication.style()
        if style is None:
            return left, top, right, bottom
        fw = style.pixelMetric(QStyle.PixelMetric.PM_DefaultFrameWidth)
        title = style.pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight)
        return fw, title, fw, fw

    def _place_left_half_width(self, ag) -> None:
        """가용 영역 왼쪽 절반 너비(프레임 좌상단 = 가용 영역 좌상단)."""
        left, _, right, _ = self._frame_margins()
        outer_w = max(
            self.minimumWidth() + left + right,
            int(ag.width() * self.INITIAL_WIDTH_RATIO),
        )
        client_w = max(self.minimumWidth(), outer_w - left - right)
        self.resize(client_w, self.minimumHeight())
        self.move(ag.x(), ag.y())

    def _apply_startup_geometry(self) -> None:
        """표시 직후: 왼쪽 절반 배치 후 활성 채널 수만큼 창 높이 맞춤."""
        if self._geometry_fitted or self.isMaximized() or self.isFullScreen():
            return
        ag = self._available_geometry()
        if ag is None:
            return

        self.showNormal()
        self._place_left_half_width(ag)
        self._sync_layout(fit_window=True, anchor_frame=True)
        self._geometry_fitted = True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._hook_screen_geometry()
        if not self._geometry_fitted:
            QTimer.singleShot(0, self._apply_startup_geometry)
        else:
            self._sync_layout(fit_window=not self.isMaximized())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fitting_window:
            return
        if self.isMaximized() or self.isFullScreen():
            self._sync_layout(fit_window=False)
        else:
            self._layout_panels_only()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_layout(fit_window=not self.isMaximized())

    def _hook_screen_geometry(self) -> None:
        if self._screen_hooked:
            return
        screen = self.screen()
        if screen is None:
            return
        screen.availableGeometryChanged.connect(self._on_screen_geometry_changed)
        self._screen_hooked = True

    def _on_screen_geometry_changed(self, *_args) -> None:
        self._sync_layout(fit_window=not self.isMaximized())

    def _available_geometry(self):
        screen = self.screen()
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return None
        return screen.availableGeometry()

    def _enabled_panels(self) -> list[ChannelPanel]:
        return [p for p in self._panels if p.is_enabled()]

    def _is_recording_active(self) -> bool:
        return any(p.is_recording_active() for p in self._enabled_panels())

    def _locked_bookmark_urls(self) -> set[str]:
        locked: set[str] = set()
        for panel in self._enabled_panels():
            url = panel.locked_url()
            if url:
                locked.add(url)
        return locked

    def _on_channel_activity_changed(self) -> None:
        self._refresh_global_controls()

    def _refresh_global_controls(self) -> None:
        recording = self._is_recording_active()
        for ch_id, cb in self._channel_checks.items():
            if ch_id == "CH1":
                cb.setChecked(True)
                cb.setEnabled(False)
            else:
                cb.setEnabled(not recording)

    def _channels_viewport_height(self) -> int:
        return self._channels_scroll.viewport().height()

    def _window_chrome_height(self) -> int:
        toolbar_h = self._toolbar_host.height()
        if toolbar_h <= 0:
            toolbar_h = self._toolbar_host.sizeHint().height()
        return self.ROOT_H_MARGIN + toolbar_h + self.SECTION_SPACING

    def _max_client_height(self, ag) -> int:
        _, top, _, bottom = self._frame_margins()
        return max(self.minimumHeight(), ag.height() - top - bottom)

    def _max_channels_area_height(self, ag) -> int:
        """작업 표시줄 위에서 채널 스택이 쓸 수 있는 최대 높이."""
        return max(
            SLOT_MIN_H * MAX_CHANNELS,
            self._max_client_height(ag) - self._window_chrome_height(),
        )

    def _four_channel_stack_height(self) -> int:
        """CH4개가 가용 영역을 채울 때 채널 스택 전체 높이."""
        ag = self._available_geometry()
        if ag is None:
            return SLOT_MIN_H * MAX_CHANNELS
        return self._max_channels_area_height(ag)

    def _slot_height(self) -> int:
        """채널 1칸 높이 — 4채널 기준 슬롯(일반 창), 최대화 시 뷰포트를 활성 CH 수로 분할."""
        enabled = self._enabled_panels()
        n = max(1, len(enabled))
        if self.isMaximized():
            viewport_h = self._channels_viewport_height()
            if viewport_h >= SLOT_MIN_H * n:
                gaps = max(0, n - 1) * self.CHANNEL_GAP
                return max(SLOT_MIN_H, (viewport_h - gaps) // n)
        stack_h = self._four_channel_stack_height()
        gaps = (MAX_CHANNELS - 1) * self.CHANNEL_GAP
        return max(SLOT_MIN_H, (stack_h - gaps) // MAX_CHANNELS)

    def _channels_stack_height(self, channel_count: int, slot_h: int) -> int:
        n = max(1, channel_count)
        return slot_h * n + max(0, n - 1) * self.CHANNEL_GAP

    def _content_client_height(self, channel_count: int, slot_h: int) -> int:
        return self._window_chrome_height() + self._channels_stack_height(
            channel_count, slot_h
        )

    def _clamp_frame_in_available(self, ag, *, anchor: bool = False) -> None:
        """프레임이 가용 영역을 벗어나지 않도록 높이·위치 보정."""
        if anchor:
            self.move(ag.x(), ag.y())
        for _ in range(4):
            fg = self.frameGeometry()
            if fg.bottom() <= ag.bottom() and fg.top() >= ag.top():
                break
            if fg.bottom() > ag.bottom():
                over = fg.bottom() - ag.bottom()
                new_h = max(self.minimumHeight(), self.height() - over)
                if new_h < self.height():
                    self.resize(self.width(), new_h)
                    continue
            if fg.top() < ag.top():
                self.move(self.x(), self.y() + (ag.top() - fg.top()))
            elif fg.top() > ag.top() and anchor:
                self.move(self.x(), self.y() - (fg.top() - ag.top()))

    def _fit_window_to_content(
        self, client_h: int, *, anchor_frame: bool = False
    ) -> None:
        """활성 채널 수에 맞춰 창 높이만 조절(중앙 위젯은 QMainWindow가 채움)."""
        ag = self._available_geometry()
        if ag is None:
            return
        client_h = min(
            max(self.minimumHeight(), client_h),
            self._max_client_height(ag),
        )

        self._fitting_window = True
        try:
            self.resize(self.width(), client_h)
            self._clamp_frame_in_available(ag, anchor=anchor_frame)
        finally:
            self._fitting_window = False

    def _layout_panels_only(self) -> None:
        """창 너비 변경 시 채널 패널만 재배치(높이·창 크기 유지)."""
        enabled = self._enabled_panels()
        if not enabled:
            return
        slot_h = max(SLOT_MIN_H, enabled[0].height())
        host_w = max(self._channels_scroll.viewport().width(), self.width() - 32)
        total_h = self._channels_stack_height(len(enabled), slot_h)
        if host_w > 0:
            self._channels_host.setFixedSize(host_w, total_h)
        for panel in enabled:
            panel.set_block_height(slot_h, width=host_w if host_w > 0 else None)

    def _sync_layout(
        self, *, fit_window: bool = True, anchor_frame: bool = False
    ) -> None:
        """채널 배치 + (일반 창) 높이를 활성 CH 수에 맞춤."""
        enabled = self._enabled_panels()
        if not enabled:
            return

        if self.isMaximized() or self.isFullScreen():
            fit_window = False

        slot_h = self._slot_height()
        host_w = max(self._channels_scroll.viewport().width(), self.width() - 32)
        n = len(enabled)
        total_h = self._channels_stack_height(n, slot_h)

        if host_w > 0:
            self._channels_host.setFixedSize(host_w, total_h)

        for panel in enabled:
            panel.set_block_height(slot_h, width=host_w if host_w > 0 else None)

        if fit_window:
            self._channels_scroll.setFixedHeight(total_h)
            self._fit_window_to_content(
                self._content_client_height(n, slot_h),
                anchor_frame=anchor_frame,
            )
        else:
            scroll_sp = self._channels_scroll.sizePolicy()
            scroll_sp.setVerticalPolicy(QSizePolicy.Policy.Preferred)
            self._channels_scroll.setSizePolicy(scroll_sp)
            self._channels_scroll.setMinimumHeight(total_h)
            self._channels_scroll.setMaximumHeight(16777215)

    def _relayout_channels(self, *, fit_window: bool = True) -> None:
        while self._channels_layout.count():
            item = self._channels_layout.takeAt(0)
            if item.widget():
                item.widget().setParent(self._channels_host)

        for panel in self._enabled_panels():
            self._channels_layout.addWidget(panel)

        if self.isVisible():
            self._sync_layout(fit_window=fit_window and not self.isMaximized())

    def _on_channel_toggled(self, channel_id: str, checked: bool) -> None:
        panel = next(p for p in self._panels if p.channel_id == channel_id)
        if not checked:
            if panel.is_recording_active():
                QMessageBox.warning(
                    self,
                    channel_id,
                    f"{channel_id} 녹화 중에는 채널을 끌 수 없습니다.\n"
                    "먼저 [중지]를 눌러 주세요.",
                )
                cb = self._channel_checks.get(channel_id)
                if cb is not None:
                    cb.blockSignals(True)
                    cb.setChecked(True)
                    cb.blockSignals(False)
                return
            if panel.is_busy():
                reply = QMessageBox.question(
                    self,
                    channel_id,
                    f"{channel_id} 연결을 끊고 채널을 비활성화할까요?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    cb = self._channel_checks.get(channel_id)
                    if cb is not None:
                        cb.blockSignals(True)
                        cb.setChecked(True)
                        cb.blockSignals(False)
                    return
        panel.set_channel_enabled(checked)
        self._relayout_channels()
        self._refresh_global_controls()

    def _on_edit_bookmarks(self) -> None:
        dlg = AddressBookDialog(
            self,
            self._bookmarks,
            active_urls=self._locked_bookmark_urls(),
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._bookmarks = dlg.result_bookmarks()
        save_bookmarks(self._bookmarks)
        for panel in self._panels:
            url = panel.locked_url() or ""
            panel.set_bookmarks(self._bookmarks, select_url=url or None)

    def _shutdown_for_exit(self) -> None:
        for panel in self._panels:
            panel.shutdown(fast_quit=True)

    def _on_exit_clicked(self) -> None:
        if self._is_recording_active():
            QMessageBox.warning(
                self,
                "종료 불가",
                "녹화 중에는 프로그램을 종료할 수 없습니다.\n\n"
                "각 채널에서 [중지]를 눌러 녹화를 끝낸 뒤 종료해 주세요.",
            )
            return
        self.close()

    def closeEvent(self, event) -> None:
        if self._exiting:
            event.accept()
            super().closeEvent(event)
            return

        if self._is_recording_active():
            reply = QMessageBox.warning(
                self,
                "비상 종료",
                "녹화 중 비상 종료합니다.\n"
                "진행 중이던 녹화 파일 저장을 시도한 뒤 프로그램을 종료합니다.\n\n"
                "계속하시겠습니까?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            for panel in self._panels:
                panel.emergency_shutdown()
            QMessageBox.information(
                self,
                "비상 종료",
                "녹화를 중단하고 프로그램을 종료합니다.",
            )
            self._exiting = True
            event.accept()
            super().closeEvent(event)
            return

        reply = QMessageBox.question(
            self,
            "종료 확인",
            "프로그램을 종료하시겠습니까?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            event.ignore()
            return

        self._exiting = True
        self._shutdown_for_exit()
        event.accept()
        super().closeEvent(event)

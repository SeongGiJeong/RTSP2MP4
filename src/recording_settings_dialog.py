"""녹화 설정 대화상자: 해상도·녹화 길이·기준 이미지·시각 표시 (2×2)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .recording_settings import (
    CHUNK_INTERVALS,
    PRESETS,
    TIMESTAMP_POS_BOTTOM_LEFT,
    TIMESTAMP_POS_BOTTOM_RIGHT,
    TIMESTAMP_POS_TOP_LEFT,
    TIMESTAMP_POS_TOP_RIGHT,
    TIMESTAMP_POSITIONS,
    load_chunk_interval_key,
    load_resolution_key,
    load_scene_reference_enabled,
    load_scene_similarity_percent,
    load_timestamp_overlay,
    load_timestamp_position,
    save_chunk_interval_key,
    save_resolution_key,
    save_scene_reference_enabled,
    save_scene_similarity_percent,
    save_timestamp_overlay,
    save_timestamp_position,
)
from .scene_gate import import_reference_image, load_reference_bgr, reference_image_path

_GROUP_STYLE = (
    "QGroupBox { font-weight: normal; border: 1px solid #555; border-radius: 5px; "
    "margin-top: 10px; padding-top: 6px; color: #000; }"
    "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; "
    "color: #000; font-size: 13px; font-weight: bold; }"
)

_PREVIEW_W = 140
_PREVIEW_H = 78
_CELL_SPACING = 10
# 좌·우 하단 패널에서 체크박스·설명 줄 높이를 맞춰 프리뷰 Y 위치를 동일하게 함
_CHECKBOX_ROW_H = 42
_HINT_ROW_H = 36
_PREVIEW_BG = "#1a1a2e"
_BADGE_STYLE = (
    "QLabel { background-color: rgba(0, 0, 0, 140); color: white; "
    "padding: 2px 5px; font-size: 9px; border-radius: 2px; }"
)


class TimestampOverlayPreview(QFrame):
    """시각 표시 위치 미리보기."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(_PREVIEW_W, _PREVIEW_H)
        self.setStyleSheet(
            f"QFrame {{ background: {_PREVIEW_BG}; border: 1px solid #444; }}"
        )
        self._hint = QLabel("미리보기", self)
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setStyleSheet("color: #666; font-size: 10px; background: transparent;")
        self._hint.setGeometry(0, 0, _PREVIEW_W, _PREVIEW_H)

        self._badge = QLabel(self)
        self._badge.setStyleSheet(_BADGE_STYLE)
        self._badge.setText(self._sample_text())
        self._badge.adjustSize()
        self._badge.hide()

    @staticmethod
    def _sample_text() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def set_overlay_state(self, *, enabled: bool, position_key: str) -> None:
        if not enabled:
            self._badge.hide()
            self._hint.show()
            return
        self._hint.hide()
        self._badge.setText(self._sample_text())
        self._badge.adjustSize()
        self._badge.show()
        margin = 5
        bw = self._badge.width()
        bh = self._badge.height()
        w, h = _PREVIEW_W, _PREVIEW_H
        if position_key == TIMESTAMP_POS_TOP_LEFT:
            x, y = margin, margin
        elif position_key == TIMESTAMP_POS_TOP_RIGHT:
            x, y = w - bw - margin, margin
        elif position_key == TIMESTAMP_POS_BOTTOM_LEFT:
            x, y = margin, h - bh - margin
        else:
            x, y = w - bw - margin, h - bh - margin
        self._badge.move(max(0, x), max(0, y))


class RecordingSettingsDialog(QDialog):
    def __init__(
        self, parent=None, *, channel_id: str = ""
    ) -> None:
        super().__init__(parent)
        self._channel_id = (channel_id or "").strip()
        title = "녹화 설정"
        if self._channel_id:
            title = f"{title} — {self._channel_id}"
        self.setWindowTitle(title)
        self.setMinimumWidth(680)

        root = QVBoxLayout(self)
        root.setSpacing(_CELL_SPACING)

        grid = QGridLayout()
        grid.setSpacing(_CELL_SPACING)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        # ── 좌상: 해상도 ──
        res_box = QGroupBox("해상도")
        res_box.setStyleSheet(_GROUP_STYLE)
        res_layout = QVBoxLayout(res_box)
        res_layout.setSpacing(6)
        res_layout.setContentsMargins(10, 14, 10, 10)
        res_layout.addWidget(
            QLabel("원본이 아닌 경우 H.264 재인코딩(CPU 사용 증가).")
        )
        self._res_group = QButtonGroup(self)
        selected = load_resolution_key(self._channel_id)
        for preset in PRESETS:
            radio = QRadioButton(preset.label)
            radio.setProperty("preset_key", preset.key)
            self._res_group.addButton(radio)
            res_layout.addWidget(radio)
            if preset.key == selected:
                radio.setChecked(True)
        if self._res_group.checkedButton() is None and self._res_group.buttons():
            self._res_group.buttons()[0].setChecked(True)
        grid.addWidget(res_box, 0, 0)

        # ── 우상: 녹화 길이 ──
        len_box = QGroupBox("녹화 길이")
        len_box.setStyleSheet(_GROUP_STYLE)
        len_layout = QVBoxLayout(len_box)
        len_layout.setSpacing(6)
        len_layout.setContentsMargins(10, 14, 10, 10)
        len_layout.addWidget(
            QLabel("벽시계 구간에 맞춰 파일을 나눕니다.\n(예: 10분 → :00·:10·:20…)")
        )
        self._len_group = QButtonGroup(self)
        len_key = load_chunk_interval_key(self._channel_id)
        for preset in CHUNK_INTERVALS:
            radio = QRadioButton(preset.label)
            radio.setProperty("interval_key", preset.key)
            self._len_group.addButton(radio)
            len_layout.addWidget(radio)
            if preset.key == len_key:
                radio.setChecked(True)
        if self._len_group.checkedButton() is None and self._len_group.buttons():
            self._len_group.buttons()[-1].setChecked(True)
        grid.addWidget(len_box, 0, 1)

        # ── 좌하: 기준 이미지 ──
        scene_box = QGroupBox("기준 이미지")
        scene_box.setStyleSheet(_GROUP_STYLE)
        scene_layout = QVBoxLayout(scene_box)
        scene_layout.setSpacing(6)
        scene_layout.setContentsMargins(10, 14, 10, 10)

        self._scene_use_check = QCheckBox("기준 이미지 사용")
        self._scene_use_check.setChecked(
            load_scene_reference_enabled(self._channel_id)
        )
        self._scene_use_check.toggled.connect(self._on_scene_use_toggled)
        scene_cb_row = QWidget()
        scene_cb_row.setFixedHeight(_CHECKBOX_ROW_H)
        scene_cb_lay = QVBoxLayout(scene_cb_row)
        scene_cb_lay.setContentsMargins(0, 0, 0, 0)
        scene_cb_lay.addWidget(self._scene_use_check)
        scene_layout.addWidget(scene_cb_row)

        scene_desc = QLabel("이미지 유사 시 녹화 중단, 해제 시 녹화 재개")
        scene_desc.setStyleSheet("color: #444;")
        scene_desc.setWordWrap(False)
        scene_desc.setFixedHeight(_HINT_ROW_H)
        scene_layout.addWidget(scene_desc)

        scene_preview_row = QHBoxLayout()
        scene_preview_row.addStretch()
        self._ref_thumb = QLabel("(없음)")
        self._ref_thumb.setFixedSize(_PREVIEW_W, _PREVIEW_H)
        self._ref_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._ref_thumb.setStyleSheet(
            "QLabel { background: #111; color: #888; border: 1px solid #444; }"
        )
        scene_preview_row.addWidget(self._ref_thumb, alignment=Qt.AlignmentFlag.AlignHCenter)
        scene_preview_row.addStretch()
        scene_layout.addLayout(scene_preview_row)

        scene_controls = QVBoxLayout()
        scene_controls.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        btn_row.addStretch()
        self._upload_btn = QPushButton("선택")
        self._upload_btn.clicked.connect(self._on_upload_reference)
        btn_row.addWidget(self._upload_btn)
        self._clear_btn = QPushButton("삭제")
        self._clear_btn.clicked.connect(self._on_clear_reference)
        btn_row.addWidget(self._clear_btn)
        btn_row.addStretch()
        scene_controls.addLayout(btn_row)

        sim_block_row = QHBoxLayout()
        sim_block_row.addStretch()
        sim_block = QWidget()
        sim_block.setFixedWidth(_PREVIEW_W)
        sim_block_layout = QVBoxLayout(sim_block)
        sim_block_layout.setContentsMargins(0, 0, 0, 0)
        sim_block_layout.setSpacing(4)
        sim_block_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        sim_label = QLabel("유사도 기준")
        sim_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sim_label.setFixedWidth(_PREVIEW_W)
        sim_block_layout.addWidget(sim_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        self._similarity = QSlider(Qt.Orientation.Horizontal)
        self._similarity.setRange(70, 99)
        self._similarity.setValue(
            load_scene_similarity_percent(self._channel_id)
        )
        self._similarity.setFixedWidth(_PREVIEW_W)
        self._similarity.valueChanged.connect(self._on_similarity_changed)
        sim_block_layout.addWidget(
            self._similarity, alignment=Qt.AlignmentFlag.AlignHCenter
        )

        self._similarity_value = QLabel()
        self._similarity_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._similarity_value.setFixedWidth(_PREVIEW_W)
        sim_block_layout.addWidget(
            self._similarity_value, alignment=Qt.AlignmentFlag.AlignHCenter
        )

        sim_block_row.addWidget(sim_block)
        sim_block_row.addStretch()
        scene_controls.addLayout(sim_block_row)

        scene_layout.addLayout(scene_controls)

        self._scene_widgets = (
            self._ref_thumb,
            self._upload_btn,
            self._clear_btn,
            self._similarity,
            sim_label,
            self._similarity_value,
        )
        grid.addWidget(scene_box, 1, 0)

        # ── 우하: 시각 표시 ──
        ts_box = QGroupBox("시각 표시")
        ts_box.setStyleSheet(_GROUP_STYLE)
        ts_layout = QVBoxLayout(ts_box)
        ts_layout.setSpacing(6)
        ts_layout.setContentsMargins(10, 14, 10, 10)

        self._timestamp_check = QCheckBox("녹화 영상에 현재 시각 표시")
        self._timestamp_check.setChecked(
            load_timestamp_overlay(self._channel_id)
        )
        self._timestamp_check.setToolTip(
            "시각 표시 시 원본 복사도 H.264 재인코딩됩니다."
        )
        self._timestamp_check.toggled.connect(self._on_timestamp_toggled)
        ts_cb_row = QWidget()
        ts_cb_row.setFixedHeight(_CHECKBOX_ROW_H)
        ts_cb_lay = QVBoxLayout(ts_cb_row)
        ts_cb_lay.setContentsMargins(0, 0, 0, 0)
        ts_cb_lay.addWidget(self._timestamp_check)
        ts_layout.addWidget(ts_cb_row)

        # 왼쪽 scene_desc(36px)와 같은 줄에 "표시 위치"
        pos_label = QLabel("표시 위치")
        pos_label.setStyleSheet("color: #444;")
        pos_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pos_label.setFixedHeight(_HINT_ROW_H)
        ts_layout.addWidget(pos_label)

        self._ts_preview = TimestampOverlayPreview()

        # 왼쪽 scene_preview_row와 동일 구조 → 프리뷰 상단 Y 맞춤
        ts_preview_row = QHBoxLayout()
        ts_preview_row.addStretch()
        ts_preview_row.addWidget(self._ts_preview, alignment=Qt.AlignmentFlag.AlignHCenter)
        ts_preview_row.addStretch()
        ts_layout.addLayout(ts_preview_row)

        pos_wrap = QWidget()
        pos_wrap.setFixedWidth(_PREVIEW_W)
        pos_grid = QGridLayout(pos_wrap)
        pos_grid.setContentsMargins(0, 0, 0, 0)
        pos_grid.setSpacing(4)
        self._pos_group = QButtonGroup(self)
        current_pos = load_timestamp_position(self._channel_id)
        radios: list[QRadioButton] = []
        for idx, (key, label) in enumerate(TIMESTAMP_POSITIONS):
            radio = QRadioButton(label)
            radio.setProperty("position_key", key)
            self._pos_group.addButton(radio)
            radios.append(radio)
            row, col = divmod(idx, 2)
            pos_grid.addWidget(radio, row, col)
            if key == current_pos:
                radio.setChecked(True)
        if self._pos_group.checkedButton() is None and radios:
            radios[-1].setChecked(True)
        self._position_radios = radios

        ts_radio_row = QHBoxLayout()
        ts_radio_row.addStretch()
        ts_radio_row.addWidget(pos_wrap, alignment=Qt.AlignmentFlag.AlignHCenter)
        ts_radio_row.addStretch()
        ts_layout.addLayout(ts_radio_row)

        for radio in self._position_radios:
            radio.toggled.connect(self._on_position_changed)
        grid.addWidget(ts_box, 1, 1)

        root.addLayout(grid)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._refresh_reference_thumb()
        self._on_similarity_changed(self._similarity.value())
        self._on_scene_use_toggled(self._scene_use_check.isChecked())
        self._on_timestamp_toggled(self._timestamp_check.isChecked())

    def _current_position_key(self) -> str:
        btn = self._pos_group.checkedButton()
        if btn is None:
            return TIMESTAMP_POS_BOTTOM_RIGHT
        key = btn.property("position_key")
        return str(key) if key else TIMESTAMP_POS_BOTTOM_RIGHT

    def _refresh_timestamp_preview(self) -> None:
        self._ts_preview.set_overlay_state(
            enabled=self._timestamp_check.isChecked(),
            position_key=self._current_position_key(),
        )

    def _on_timestamp_toggled(self, enabled: bool) -> None:
        for radio in self._position_radios:
            radio.setEnabled(enabled)
        self._refresh_timestamp_preview()

    def _on_position_changed(self, _checked: bool) -> None:
        if self.sender() is not None and not self.sender().isChecked():
            return
        self._refresh_timestamp_preview()

    def _on_scene_use_toggled(self, enabled: bool) -> None:
        for w in self._scene_widgets:
            w.setEnabled(enabled)

    def _on_similarity_changed(self, value: int) -> None:
        self._similarity_value.setText(f"{value}%")

    def _refresh_reference_thumb(self) -> None:
        ref_path = reference_image_path(self._channel_id)
        if ref_path.is_file():
            pix = QPixmap(str(ref_path))
            if not pix.isNull():
                self._ref_thumb.setPixmap(
                    pix.scaled(
                        self._ref_thumb.size(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                self._ref_thumb.setText("")
                return
        self._ref_thumb.setPixmap(QPixmap())
        self._ref_thumb.setText("(없음)")

    def _on_upload_reference(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "기준 이미지 선택",
            "",
            "이미지 (*.png *.jpg *.jpeg *.bmp *.webp);;모든 파일 (*.*)",
        )
        if not path:
            return
        try:
            import_reference_image(Path(path), self._channel_id)
        except OSError as exc:
            QMessageBox.critical(self, "기준 이미지", f"이미지를 저장하지 못했습니다.\n{exc}")
            return
        self._scene_use_check.setChecked(True)
        self._refresh_reference_thumb()

    def _on_clear_reference(self) -> None:
        ref_path = reference_image_path(self._channel_id)
        if ref_path.is_file():
            try:
                ref_path.unlink()
            except OSError:
                pass
        self._refresh_reference_thumb()

    @staticmethod
    def run(parent=None, *, channel_id: str = "") -> bool:
        ch = (channel_id or "").strip()
        dlg = RecordingSettingsDialog(parent, channel_id=ch)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False

        btn = dlg._res_group.checkedButton()
        if btn is None:
            return False
        key = btn.property("preset_key")
        if not key:
            return False
        save_resolution_key(str(key), ch)

        len_btn = dlg._len_group.checkedButton()
        if len_btn is not None:
            len_key = len_btn.property("interval_key")
            if len_key:
                save_chunk_interval_key(str(len_key), ch)

        save_scene_reference_enabled(dlg._scene_use_check.isChecked(), ch)
        save_scene_similarity_percent(dlg._similarity.value(), ch)
        if dlg._scene_use_check.isChecked():
            ref_path = reference_image_path(ch)
            if not ref_path.is_file():
                QMessageBox.warning(
                    parent,
                    "기준 이미지",
                    "「기준 이미지 사용」이 켜져 있지만 이미지 파일이 없습니다.",
                )
                return False
            if load_reference_bgr(ch) is None:
                QMessageBox.warning(
                    parent,
                    "기준 이미지",
                    "이미지 파일은 있으나 읽을 수 없습니다.\n"
                    "다른 PNG/JPG 파일로 다시 등록해 주세요.",
                )
                return False
        save_timestamp_overlay(dlg._timestamp_check.isChecked(), ch)
        pos_btn = dlg._pos_group.checkedButton()
        if pos_btn is not None:
            pos_key = pos_btn.property("position_key")
            if pos_key:
                save_timestamp_position(str(pos_key), ch)
        return True

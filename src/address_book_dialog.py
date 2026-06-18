"""Dialog to edit RTSP bookmarks: device name + URL."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .bookmarks import Bookmark

_COL_STATUS = 0
_COL_NAME = 1
_COL_URL = 2
_LOCKED_BG = QColor("#FFF3CD")


class AddressBookDialog(QDialog):
    def __init__(
        self,
        parent=None,
        bookmarks: list[Bookmark] | None = None,
        *,
        active_urls: set[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("주소 목록 편집")
        self.resize(700, 420)

        self._active_urls: set[str] = set()
        if active_urls:
            self._active_urls = {u.strip() for u in active_urls if u and u.strip()}
        self._locked_snapshots: list[Bookmark] = []

        root = QVBoxLayout(self)

        hint = (
            "장비명·용도와 RTSP 주소를 함께 저장합니다. "
            "중복 URL은 저장 시 하나만 남습니다."
        )
        if self._active_urls:
            hint += (
                "\n연결·녹화 중인 주소는 [사용 중]으로 표시되며 "
                "수정·삭제·순서 변경할 수 없습니다."
            )
        root.addWidget(QLabel(hint))

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["상태", "장비명 / 용도", "RTSP 주소"])
        self._table.horizontalHeader().setSectionResizeMode(
            _COL_STATUS, QHeaderView.ResizeMode.ResizeToContents
        )
        self._table.horizontalHeader().setSectionResizeMode(
            _COL_NAME, QHeaderView.ResizeMode.ResizeToContents
        )
        self._table.horizontalHeader().setSectionResizeMode(
            _COL_URL, QHeaderView.ResizeMode.Stretch
        )
        self._table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)

        for b in bookmarks or []:
            url = (b.get("url") or "").strip()
            locked = bool(url and url in self._active_urls)
            if locked:
                self._locked_snapshots.append(
                    Bookmark(
                        name=(b.get("name") or "").strip(),
                        url=url,
                    )
                )
            self._append_row(b.get("name", ""), url, locked=locked)

        root.addWidget(self._table)

        add_row = QHBoxLayout()
        self._name_line = QLineEdit()
        self._name_line.setPlaceholderText("예: 중계용, 관제실, 후문")
        add_row.addWidget(QLabel("장비명:"))
        add_row.addWidget(self._name_line, stretch=1)

        self._url_line = QLineEdit()
        self._url_line.setPlaceholderText("rtsp://user:pass@host:554/stream")
        add_row.addWidget(QLabel("주소:"))
        add_row.addWidget(self._url_line, stretch=2)
        btn_add = QPushButton("행 추가")
        btn_add.clicked.connect(self._on_add)
        add_row.addWidget(btn_add)
        root.addLayout(add_row)

        action_row = QHBoxLayout()
        btn_up = QPushButton("위로")
        btn_up.clicked.connect(lambda: self._on_move(-1))
        btn_down = QPushButton("아래로")
        btn_down.clicked.connect(lambda: self._on_move(1))
        btn_del = QPushButton("선택 행 삭제")
        btn_del.clicked.connect(self._on_remove)
        action_row.addWidget(btn_up)
        action_row.addWidget(btn_down)
        action_row.addWidget(btn_del)
        action_row.addStretch()
        root.addLayout(action_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _append_row(self, name: str, url: str, *, locked: bool = False) -> None:
        r = self._table.rowCount()
        self._table.insertRow(r)

        status = QTableWidgetItem("사용 중" if locked else "")
        name_item = QTableWidgetItem(name)
        url_item = QTableWidgetItem(url)

        for item in (status, name_item, url_item):
            flags = item.flags()
            item.setFlags(flags & ~Qt.ItemFlag.ItemIsEditable)
            if locked:
                item.setBackground(_LOCKED_BG)
                font = item.font()
                font.setBold(True)
                item.setFont(font)

        if not locked:
            name_item.setFlags(name_item.flags() | Qt.ItemFlag.ItemIsEditable)
            url_item.setFlags(url_item.flags() | Qt.ItemFlag.ItemIsEditable)

        self._table.setItem(r, _COL_STATUS, status)
        self._table.setItem(r, _COL_NAME, name_item)
        self._table.setItem(r, _COL_URL, url_item)

    def _selected_row(self) -> int:
        rows = {idx.row() for idx in self._table.selectedIndexes()}
        return min(rows) if rows else -1

    def _is_locked_row(self, row: int) -> bool:
        if row < 0:
            return False
        status = self._table.item(row, _COL_STATUS)
        return status is not None and status.text().strip() == "사용 중"

    def _row_url(self, row: int) -> str:
        it = self._table.item(row, _COL_URL)
        return it.text().strip() if it else ""

    def _on_add(self) -> None:
        url = self._url_line.text().strip()
        if not url:
            QMessageBox.warning(self, "주소 목록", "RTSP 주소를 입력하세요.")
            return
        if url in self._active_urls:
            QMessageBox.information(
                self,
                "주소 목록",
                "이미 목록에 있는 사용 중 주소입니다.",
            )
            return
        name = self._name_line.text().strip()
        for r in range(self._table.rowCount()):
            if self._row_url(r) == url:
                QMessageBox.information(self, "주소 목록", "동일한 주소가 이미 있습니다.")
                return
        self._append_row(name, url)
        self._name_line.clear()
        self._url_line.clear()

    def _on_remove(self) -> None:
        row = self._selected_row()
        if row < 0:
            QMessageBox.information(self, "주소 목록", "삭제할 행을 선택하세요.")
            return
        if self._is_locked_row(row):
            QMessageBox.information(
                self,
                "주소 목록",
                "사용 중인 주소는 삭제할 수 없습니다.",
            )
            return
        self._table.removeRow(row)

    def _swap_rows(self, a: int, b: int) -> None:
        if a == b:
            return
        cols = self._table.columnCount()
        taken_a = [self._table.takeItem(a, c) for c in range(cols)]
        taken_b = [self._table.takeItem(b, c) for c in range(cols)]
        for c in range(cols):
            self._table.setItem(a, c, taken_b[c])
            self._table.setItem(b, c, taken_a[c])

    def _on_move(self, delta: int) -> None:
        row = self._selected_row()
        if row < 0:
            QMessageBox.information(self, "주소 목록", "이동할 행을 선택하세요.")
            return
        new_row = row + delta
        if new_row < 0 or new_row >= self._table.rowCount():
            return
        if self._is_locked_row(row) or self._is_locked_row(new_row):
            QMessageBox.information(
                self,
                "주소 목록",
                "사용 중인 주소는 순서를 바꿀 수 없습니다.",
            )
            return
        self._swap_rows(row, new_row)
        self._table.selectRow(new_row)

    def _locked_rows_intact(self) -> bool:
        if not self._locked_snapshots:
            return True
        for snap in self._locked_snapshots:
            found = False
            for r in range(self._table.rowCount()):
                if self._row_url(r) != snap["url"]:
                    continue
                name_item = self._table.item(r, _COL_NAME)
                name = name_item.text().strip() if name_item else ""
                if name == snap["name"] and self._is_locked_row(r):
                    found = True
                    break
            if not found:
                return False
        return True

    def _on_accept(self) -> None:
        for r in range(self._table.rowCount()):
            if not self._row_url(r):
                QMessageBox.warning(
                    self, "주소 목록", f"{r + 1}행: RTSP 주소가 비어 있습니다."
                )
                return
        if not self._locked_rows_intact():
            QMessageBox.warning(
                self,
                "주소 목록",
                "사용 중인 주소가 변경·삭제되었습니다.\n"
                "연결·녹화 중에는 해당 주소를 그대로 유지해야 합니다.",
            )
            return
        self.accept()

    def result_bookmarks(self) -> list[Bookmark]:
        out: list[Bookmark] = []
        for r in range(self._table.rowCount()):
            n_item = self._table.item(r, _COL_NAME)
            u_item = self._table.item(r, _COL_URL)
            name = n_item.text().strip() if n_item else ""
            url = u_item.text().strip() if u_item else ""
            if url:
                out.append(Bookmark(name=name, url=url))
        return out

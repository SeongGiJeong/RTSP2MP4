"""Bitrate line chart (last 60 seconds), without external plotting libs."""

from __future__ import annotations

import math
from collections import deque

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QWidget


class BitrateChart(QWidget):
    WINDOW_SECONDS = 60
    SAMPLE_INTERVAL = 0.5
    PREFERRED_HEIGHT = 150
    _MARGIN_LEFT = 44
    _MARGIN_RIGHT = 10
    _MARGIN_TOP = 20
    _MARGIN_BOTTOM = 22
    _GRID_LINES = 4

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        max_points = int(self.WINDOW_SECONDS / self.SAMPLE_INTERVAL) + 2
        self._mbps: deque[float] = deque(maxlen=max_points)
        self.setMinimumHeight(self.PREFERRED_HEIGHT)

    def add_sample(self, kbps: float) -> None:
        """수신 비트레이트 추정값(kbits/s)을 Mbps로 변환해 추가."""
        self._mbps.append(max(0.0, kbps / 1000.0))
        self.update()

    @staticmethod
    def _axis_max_mbps(peak: float) -> float:
        if peak <= 0.01:
            return 1.0
        padded = peak * 1.15
        magnitude = 10 ** math.floor(math.log10(padded))
        normalized = padded / magnitude
        if normalized <= 1:
            step = 1
        elif normalized <= 2:
            step = 2
        elif normalized <= 5:
            step = 5
        else:
            step = 10
        return step * magnitude

    @staticmethod
    def _format_axis_mbps(value: float) -> str:
        if value >= 100:
            return f"{value:.0f}"
        if value >= 10:
            return f"{value:.1f}"
        if value >= 1:
            return f"{value:.1f}"
        return f"{value:.2f}"

    def clear(self) -> None:
        self._mbps.clear()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt override)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor("#111827"))

        w = self.width()
        h = self.height()
        plot_w = max(1, w - self._MARGIN_LEFT - self._MARGIN_RIGHT)
        plot_h = max(1, h - self._MARGIN_TOP - self._MARGIN_BOTTOM)
        left = self._MARGIN_LEFT
        top = self._MARGIN_TOP
        bottom = top + plot_h

        # Grid
        grid_pen = QPen(QColor("#374151"))
        grid_pen.setWidth(1)
        p.setPen(grid_pen)
        for i in range(self._GRID_LINES + 1):
            y = top + int(plot_h * i / self._GRID_LINES)
            p.drawLine(left, y, left + plot_w, y)

        # Axes labels
        p.setPen(QColor("#9CA3AF"))
        p.drawText(left, h - 6, "60s")
        p.drawText(left + plot_w - 28, h - 6, "now")

        if not self._mbps:
            p.setPen(QColor("#6B7280"))
            p.drawText(left + 8, top + plot_h // 2, "수신 대기 중...")
            return

        y_max = self._axis_max_mbps(max(self._mbps))

        # Y-axis scale (Mbps)
        p.setPen(QColor("#9CA3AF"))
        for i in range(self._GRID_LINES + 1):
            y = top + int(plot_h * i / self._GRID_LINES)
            value = y_max * (self._GRID_LINES - i) / self._GRID_LINES
            p.drawText(4, y + 4, self._format_axis_mbps(value))
        line_pen = QPen(QColor("#3B82F6"))
        line_pen.setWidth(2)
        p.setPen(line_pen)

        points: list[QPointF] = []
        count = len(self._mbps)
        if count == 1:
            x = left + plot_w
            y = bottom - (self._mbps[0] / y_max) * plot_h
            points.append(QPointF(x, y))
            points.append(QPointF(x + 1, y))
        else:
            for idx, value in enumerate(self._mbps):
                x = left + (plot_w * idx / (count - 1))
                y = bottom - (value / y_max) * plot_h
                points.append(QPointF(x, y))
        p.drawPolyline(QPolygonF(points))

        p.setPen(QColor("#D1D5DB"))
        p.drawText(
            left + plot_w - 48,
            14,
            f"{self._mbps[-1]:.2f}",
        )

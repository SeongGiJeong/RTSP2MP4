"""Reference-image scene gate: match → hold recording off; mismatch → allow auto record."""

from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np
from PyQt6.QtGui import QImage

from .paths import user_data_dir, project_root

REFERENCE_FILENAME = "scene_reference.png"
COMPARE_SIZE = (320, 180)


def reference_filename(channel: str = "") -> str:
    ch = (channel or "").strip()
    if ch:
        return f"scene_reference_{ch}.png"
    return REFERENCE_FILENAME


def reference_image_path(channel: str = "") -> Path:
    return user_data_dir() / reference_filename(channel)


def _legacy_reference_path(channel: str = "") -> Path:
    return project_root() / reference_filename(channel)


def import_reference_image(source: Path, channel: str = "") -> Path:
    dest = reference_image_path(channel)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    legacy = _legacy_reference_path(channel)
    if legacy.is_file() and legacy != dest:
        try:
            legacy.unlink()
        except OSError:
            pass
    return dest


def _read_image_bgr(path: Path) -> np.ndarray | None:
    """OpenCV imread fails on non-ASCII paths on Windows — use imdecode."""
    if not path.is_file():
        return None
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        return None
    return img


def load_reference_bgr(channel: str = "") -> np.ndarray | None:
    path = reference_image_path(channel)
    img = _read_image_bgr(path)
    if img is not None:
        return img
    legacy = _legacy_reference_path(channel)
    if legacy.is_file() and legacy != path:
        return _read_image_bgr(legacy)
    return None


def qimage_to_bgr(image: QImage) -> np.ndarray:
    rgb = image.convertToFormat(QImage.Format.Format_RGB888)
    w, h = rgb.width(), rgb.height()
    bpl = rgb.bytesPerLine()
    buf = rgb.bits()
    buf.setsize(bpl * h)
    arr = np.frombuffer(buf, dtype=np.uint8).reshape((h, bpl))
    row = np.ascontiguousarray(arr[:, : w * 3]).reshape((h, w, 3))
    return cv2.cvtColor(row, cv2.COLOR_RGB2BGR)


def _prepare_gray(bgr: np.ndarray) -> np.ndarray:
    resized = cv2.resize(bgr, COMPARE_SIZE, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)


def similarity_score(frame_bgr: np.ndarray, reference_bgr: np.ndarray) -> float:
    """0..1 — higher means more similar to the reference frame."""
    frame_g = _prepare_gray(frame_bgr)
    ref_g = _prepare_gray(reference_bgr)

    mse = float(np.mean((frame_g.astype(np.float32) - ref_g.astype(np.float32)) ** 2))
    mse_score = 1.0 - min(mse / (255.0 * 255.0), 1.0)

    hist_f = cv2.calcHist([frame_g], [0], None, [256], [0, 256])
    hist_r = cv2.calcHist([ref_g], [0], None, [256], [0, 256])
    cv2.normalize(hist_f, hist_f)
    cv2.normalize(hist_r, hist_r)
    hist_corr = float(cv2.compareHist(hist_f, hist_r, cv2.HISTCMP_CORREL))
    hist_score = max(0.0, min(1.0, (hist_corr + 1.0) / 2.0))

    return 0.45 * mse_score + 0.55 * hist_score


class SceneGateHysteresis:
    """연속 판정: 일치(중단)는 여유 있게, 불일치(재개)는 빠르게."""

    def __init__(self, *, match_checks: int = 2, unmatch_checks: int = 1) -> None:
        self.match_checks = max(1, match_checks)
        self.unmatch_checks = max(1, unmatch_checks)
        self.matched = False
        self._match_streak = 0
        self._unmatch_streak = 0

    def reset(self) -> None:
        self.matched = False
        self._match_streak = 0
        self._unmatch_streak = 0

    def feed(self, score: float, threshold: float) -> bool | None:
        """Return True if now matched, False if now unmatched, None if unchanged."""
        if score >= threshold:
            self._match_streak += 1
            self._unmatch_streak = 0
        else:
            self._unmatch_streak += 1
            self._match_streak = 0

        if not self.matched and self._match_streak >= self.match_checks:
            self.matched = True
            return True
        if self.matched and self._unmatch_streak >= self.unmatch_checks:
            self.matched = False
            return False
        return None

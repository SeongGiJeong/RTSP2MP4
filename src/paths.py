"""Resolve ffmpeg and recordings directories for dev and PyInstaller builds."""

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """설치본: exe 옆이 아닌 %LOCALAPPDATA%\\RTSP2MP4 (쓰기·업데이트 안전)."""
    if getattr(sys, "frozen", False):
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        path = root / "RTSP2MP4"
        path.mkdir(parents=True, exist_ok=True)
        return path
    return project_root()


def _migrate_user_file(filename: str) -> Path:
    """신규 user_data 경로 우선, 없으면 exe 옆(레거시)에서 한 번 복사."""
    dest = user_data_dir() / filename
    if dest.is_file():
        return dest
    legacy = project_root() / filename
    if legacy.is_file() and legacy != dest:
        try:
            shutil.copy2(legacy, dest)
        except OSError:
            return legacy
    return dest


def ffmpeg_executable() -> Path | None:
    candidates: list[Path] = [project_root() / "ffmpeg" / "ffmpeg.exe"]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "ffmpeg" / "ffmpeg.exe")
    for path in candidates:
        if path.is_file():
            return path
    which = shutil.which("ffmpeg")
    return Path(which) if which else None


def _recording_dir_config_path() -> Path:
    return _migrate_user_file("rtsp_recording_dir.json")


def _load_recording_dir_config() -> dict:
    path = _recording_dir_config_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_recording_dir_config(data: dict) -> None:
    _recording_dir_config_path().write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _resolve_dir_string(s: str) -> Path | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return Path(s).expanduser().resolve()
    except OSError:
        return None


def default_recordings_dir() -> Path:
    path = project_root() / "recordings"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_custom_recordings_dir() -> Path | None:
    """JSON에 저장된 전역 녹화 폴더(절대 경로). 없거나 오류면 None."""
    raw = _load_recording_dir_config()
    if isinstance(raw, dict):
        s = (raw.get("directory") or raw.get("path") or "").strip()
        return _resolve_dir_string(s)
    if isinstance(raw, str):
        return _resolve_dir_string(raw)
    return None


def load_channel_recordings_dir(channel: str) -> Path | None:
    """채널별 녹화 폴더. 없으면 전역 지정 폴더."""
    ch = (channel or "").strip()
    raw = _load_recording_dir_config()
    channels = raw.get("channels")
    if ch and isinstance(channels, dict) and ch in channels:
        resolved = _resolve_dir_string(str(channels[ch]))
        if resolved is not None:
            return resolved
    return load_custom_recordings_dir()


def save_channel_recordings_dir(channel: str, directory: Path) -> None:
    """채널별 녹화 폴더 저장."""
    ch = (channel or "").strip()
    if not ch:
        return
    p = directory.expanduser().resolve()
    raw = _load_recording_dir_config()
    channels = raw.get("channels")
    if not isinstance(channels, dict):
        channels = {}
    channels[ch] = str(p)
    raw["channels"] = channels
    _write_recording_dir_config(raw)


def recordings_dir(channel: str = "") -> Path:
    """MP4 저장 폴더(채널별 → 전역 → 기본)."""
    custom = load_channel_recordings_dir(channel)
    if custom is not None:
        try:
            custom.mkdir(parents=True, exist_ok=True)
            return custom
        except OSError:
            pass
    return default_recordings_dir()


def recording_day_dir(when: datetime, channel: str = "") -> Path:
    """파일 시각(연·월·일)에 맞는 `…/YYYY/MM/DD/` 폴더를 만들고 반환."""
    when = when.replace(microsecond=0)
    base = recordings_dir(channel)
    day = base / f"{when.year:04d}" / f"{when.month:02d}" / f"{when.day:02d}"
    day.mkdir(parents=True, exist_ok=True)
    return day

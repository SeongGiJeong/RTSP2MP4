"""녹화 해상도·파일명 태그 저장·로드."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .paths import _migrate_user_file, recording_day_dir
from .scene_gate import reference_image_path

RESOLUTION_ORIGINAL = "original"
RESOLUTION_1080P = "1920x1080"
RESOLUTION_720P = "1280x720"
RESOLUTION_360P = "640x360"

DEFAULT_RESOLUTION_KEY = RESOLUTION_ORIGINAL
DEFAULT_FILENAME_TAG = "rec"
DEFAULT_TIMESTAMP_OVERLAY = False
DEFAULT_TIMESTAMP_POSITION = "bottom_right"
DEFAULT_SCENE_SIMILARITY_PERCENT = 88
DEFAULT_SCENE_REFERENCE_ENABLED = False

TIMESTAMP_POS_TOP_LEFT = "top_left"
TIMESTAMP_POS_TOP_RIGHT = "top_right"
TIMESTAMP_POS_BOTTOM_LEFT = "bottom_left"
TIMESTAMP_POS_BOTTOM_RIGHT = "bottom_right"

TIMESTAMP_POSITIONS: tuple[tuple[str, str], ...] = (
    (TIMESTAMP_POS_TOP_LEFT, "좌상단"),
    (TIMESTAMP_POS_TOP_RIGHT, "우상단"),
    (TIMESTAMP_POS_BOTTOM_LEFT, "좌하단"),
    (TIMESTAMP_POS_BOTTOM_RIGHT, "우하단"),
)

_VALID_TIMESTAMP_POSITIONS = {key for key, _ in TIMESTAMP_POSITIONS}

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*]')


@dataclass(frozen=True)
class ResolutionPreset:
    key: str
    label: str
    width: int
    height: int

    @property
    def is_original(self) -> bool:
        return self.width <= 0 or self.height <= 0


PRESETS: tuple[ResolutionPreset, ...] = (
    ResolutionPreset(RESOLUTION_ORIGINAL, "원본 (카메라 해상도)", 0, 0),
    ResolutionPreset(RESOLUTION_1080P, "1920 × 1080 (Full HD)", 1920, 1080),
    ResolutionPreset(RESOLUTION_720P, "1280 × 720 (HD)", 1280, 720),
    ResolutionPreset(RESOLUTION_360P, "640 × 360", 640, 360),
)

_PRESET_BY_KEY = {p.key: p for p in PRESETS}

CHUNK_INTERVAL_1MIN = "1min"
CHUNK_INTERVAL_10MIN = "10min"
CHUNK_INTERVAL_30MIN = "30min"
CHUNK_INTERVAL_1HOUR = "1hour"
DEFAULT_CHUNK_INTERVAL_KEY = CHUNK_INTERVAL_1HOUR


@dataclass(frozen=True)
class ChunkIntervalPreset:
    key: str
    label: str
    seconds: int


CHUNK_INTERVALS: tuple[ChunkIntervalPreset, ...] = (
    ChunkIntervalPreset(CHUNK_INTERVAL_1MIN, "1분", 60),
    ChunkIntervalPreset(CHUNK_INTERVAL_10MIN, "10분", 600),
    ChunkIntervalPreset(CHUNK_INTERVAL_30MIN, "30분", 1800),
    ChunkIntervalPreset(CHUNK_INTERVAL_1HOUR, "1시간", 3600),
)

_CHUNK_INTERVAL_BY_KEY = {p.key: p for p in CHUNK_INTERVALS}


def _settings_path() -> Path:
    return _migrate_user_file("rtsp_recording_settings.json")


def _load_settings_raw() -> dict:
    path = _settings_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_settings(data: dict) -> None:
    _settings_path().write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _effective_settings(channel: str = "") -> dict:
    """채널별 설정이 있으면 전역 설정 위에 덮어씀."""
    raw = _load_settings_raw()
    ch = (channel or "").strip()
    if not ch:
        return raw
    ch_map = raw.get("channel_settings")
    if not isinstance(ch_map, dict):
        return raw
    ch_data = ch_map.get(ch)
    if not isinstance(ch_data, dict):
        return raw
    merged = dict(raw)
    merged.update(ch_data)
    return merged


def _save_channel_setting(channel: str, key: str, value: object) -> None:
    ch = (channel or "").strip()
    if not ch:
        return
    raw = _load_settings_raw()
    ch_map = raw.get("channel_settings")
    if not isinstance(ch_map, dict):
        ch_map = {}
    entry = ch_map.get(ch)
    if not isinstance(entry, dict):
        entry = {}
    entry[key] = value
    ch_map[ch] = entry
    raw["channel_settings"] = ch_map
    _write_settings(raw)


def sanitize_filename_tag(tag: str) -> str:
    t = (tag or "").strip()
    if not t:
        return DEFAULT_FILENAME_TAG
    t = _INVALID_FILENAME_CHARS.sub("_", t)
    t = t.strip(" .")
    return t or DEFAULT_FILENAME_TAG


def preset_for_key(key: str) -> ResolutionPreset:
    return _PRESET_BY_KEY.get(key, PRESETS[0])


def load_resolution_key(channel: str = "") -> str:
    key = (_effective_settings(channel).get("resolution") or "").strip()
    if key in _PRESET_BY_KEY:
        return key
    return DEFAULT_RESOLUTION_KEY


def chunk_interval_for_key(key: str) -> ChunkIntervalPreset:
    return _CHUNK_INTERVAL_BY_KEY.get(key, CHUNK_INTERVALS[-1])


def load_chunk_interval_key(channel: str = "") -> str:
    key = (_effective_settings(channel).get("chunk_interval") or "").strip()
    if key in _CHUNK_INTERVAL_BY_KEY:
        return key
    return DEFAULT_CHUNK_INTERVAL_KEY


def load_chunk_interval_seconds(channel: str = "") -> int:
    return chunk_interval_for_key(load_chunk_interval_key(channel)).seconds


def chunk_interval_label(key: str | None = None, *, channel: str = "") -> str:
    return chunk_interval_for_key(
        key or load_chunk_interval_key(channel)
    ).label


def save_chunk_interval_key(key: str, channel: str = "") -> None:
    if key not in _CHUNK_INTERVAL_BY_KEY:
        key = DEFAULT_CHUNK_INTERVAL_KEY
    ch = (channel or "").strip()
    if ch:
        _save_channel_setting(ch, "chunk_interval", key)
        return
    raw = _load_settings_raw()
    raw["chunk_interval"] = key
    _write_settings(raw)


def save_resolution_key(key: str, channel: str = "") -> None:
    if key not in _PRESET_BY_KEY:
        key = DEFAULT_RESOLUTION_KEY
    ch = (channel or "").strip()
    if ch:
        _save_channel_setting(ch, "resolution", key)
        return
    raw = _load_settings_raw()
    raw["resolution"] = key
    _write_settings(raw)


def load_filename_tag() -> str:
    return sanitize_filename_tag(
        str(_load_settings_raw().get("filename_tag", DEFAULT_FILENAME_TAG))
    )


def _coerce_bool(raw: object, default: bool) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if raw is None:
        return default
    return bool(raw)


def load_timestamp_overlay(channel: str = "") -> bool:
    return _coerce_bool(
        _effective_settings(channel).get("timestamp_overlay"),
        DEFAULT_TIMESTAMP_OVERLAY,
    )


def save_timestamp_overlay(enabled: bool, channel: str = "") -> None:
    ch = (channel or "").strip()
    if ch:
        _save_channel_setting(ch, "timestamp_overlay", bool(enabled))
        return
    raw = _load_settings_raw()
    raw["timestamp_overlay"] = bool(enabled)
    _write_settings(raw)


def load_timestamp_position(channel: str = "") -> str:
    key = (_effective_settings(channel).get("timestamp_position") or "").strip()
    if key in _VALID_TIMESTAMP_POSITIONS:
        return key
    return DEFAULT_TIMESTAMP_POSITION


def save_timestamp_position(position: str, channel: str = "") -> None:
    if position not in _VALID_TIMESTAMP_POSITIONS:
        position = DEFAULT_TIMESTAMP_POSITION
    ch = (channel or "").strip()
    if ch:
        _save_channel_setting(ch, "timestamp_position", position)
        return
    raw = _load_settings_raw()
    raw["timestamp_position"] = position
    _write_settings(raw)


def timestamp_position_label(
    position: str | None = None, *, channel: str = ""
) -> str:
    pos = position or load_timestamp_position(channel)
    for key, label in TIMESTAMP_POSITIONS:
        if key == pos:
            return label
    return TIMESTAMP_POSITIONS[-1][1]


def load_scene_similarity_percent(channel: str = "") -> int:
    raw = _effective_settings(channel)
    if "scene_similarity_percent" in raw:
        try:
            return max(70, min(99, int(raw["scene_similarity_percent"])))
        except (TypeError, ValueError):
            pass
    return DEFAULT_SCENE_SIMILARITY_PERCENT


def save_scene_similarity_percent(percent: int, channel: str = "") -> None:
    pct = max(70, min(99, int(percent)))
    ch = (channel or "").strip()
    if ch:
        _save_channel_setting(ch, "scene_similarity_percent", pct)
        return
    raw = _load_settings_raw()
    raw["scene_similarity_percent"] = pct
    _write_settings(raw)


def load_scene_reference_enabled(channel: str = "") -> bool:
    return _coerce_bool(
        _effective_settings(channel).get("scene_reference_enabled"),
        DEFAULT_SCENE_REFERENCE_ENABLED,
    )


def save_scene_reference_enabled(enabled: bool, channel: str = "") -> None:
    ch = (channel or "").strip()
    if ch:
        _save_channel_setting(ch, "scene_reference_enabled", bool(enabled))
        return
    raw = _load_settings_raw()
    raw["scene_reference_enabled"] = bool(enabled)
    _write_settings(raw)


def overlay_font_file() -> str | None:
    """FFmpeg drawtext용 Windows 폰트 경로 (드라이브 글자 뒤 `\\\\:` 이스케이프)."""
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    fonts = windir / "Fonts"
    for name in ("malgun.ttf", "malgunbd.ttf", "arial.ttf", "segoeui.ttf"):
        path = fonts / name
        if path.is_file():
            posix = path.resolve().as_posix()
            if len(posix) >= 2 and posix[1] == ":":
                posix = posix[0] + "\\\\:" + posix[2:]
            return posix
    return None


def _drawtext_xy(position: str, margin: int) -> tuple[str, str]:
    m = margin
    if position == TIMESTAMP_POS_TOP_LEFT:
        return str(m), str(m)
    if position == TIMESTAMP_POS_TOP_RIGHT:
        return f"w-tw-{m}", str(m)
    if position == TIMESTAMP_POS_BOTTOM_LEFT:
        return str(m), f"h-th-{m}"
    return f"w-tw-{m}", f"h-th-{m}"


def build_drawtext_filter(position: str | None = None) -> str | None:
    """설정 미리보기·녹화 시각(벽시계 localtime)."""
    font = overlay_font_file()
    if not font:
        return None
    pos = position or load_timestamp_position()
    if pos not in _VALID_TIMESTAMP_POSITIONS:
        pos = DEFAULT_TIMESTAMP_POSITION
    fontsize = 14
    margin = 6
    x_expr, y_expr = _drawtext_xy(pos, margin)
    return (
        f"drawtext=fontfile={font}:"
        "text=%{localtime}:"
        f"x={x_expr}:y={y_expr}:fontsize={fontsize}:fontcolor=white:"
        "box=1:boxcolor=black@0.5"
    )


def _scale_vf(preset: ResolutionPreset) -> str | None:
    if preset.is_original:
        return None
    return (
        f"scale={preset.width}:{preset.height}:"
        "force_original_aspect_ratio=decrease,"
        f"pad={preset.width}:{preset.height}:(ow-iw)/2:(oh-ih)/2"
    )


def build_recording_vf(
    preset: ResolutionPreset | None = None, *, channel: str = ""
) -> str | None:
    """녹화 -vf: 스케일 + 선택적 localtime 시각."""
    p = preset or current_preset(channel)
    parts: list[str] = []
    scale = _scale_vf(p)
    if scale:
        parts.append(scale)
    if load_timestamp_overlay(channel):
        draw = build_drawtext_filter(load_timestamp_position(channel))
        if draw:
            parts.append(draw)
    return ",".join(parts) if parts else None


def chunk_mp4_stem(name_tag: str, wall_start: datetime) -> str:
    """예: [DTV] + 2026-06-08 17:43:23 → '[DTV]_20260608_174323'."""
    stamp = wall_start.strftime("%Y%m%d_%H%M%S")
    cleaned = sanitize_filename_tag(name_tag)
    return f"{cleaned}_{stamp}"


def load_channel_name_tag(channel: str) -> str:
    """파일명 접두 — 프리뷰 위 태그 영역."""
    ch = (channel or "").strip()
    raw = _load_settings_raw()
    name_tags = raw.get("channel_name_tags")
    if isinstance(name_tags, dict) and ch in name_tags:
        t = str(name_tags[ch]).strip()
        if t:
            return sanitize_filename_tag(t)
    legacy = raw.get("channel_tags")
    if isinstance(legacy, dict) and ch in legacy:
        t = str(legacy[ch]).strip()
        if t:
            return sanitize_filename_tag(t)
    if ch == "CH1":
        legacy_tag = str(raw.get("filename_tag", "")).strip()
        if legacy_tag:
            return sanitize_filename_tag(legacy_tag)
    return sanitize_filename_tag(ch) if ch else DEFAULT_FILENAME_TAG


def save_channel_name_tag(channel: str, tag: str) -> str:
    ch = (channel or "").strip()
    t = (tag or "").strip()
    cleaned = sanitize_filename_tag(t) if t else ""
    raw = _load_settings_raw()
    name_tags = raw.get("channel_name_tags")
    if not isinstance(name_tags, dict):
        name_tags = {}
    name_tags[ch] = cleaned
    raw["channel_name_tags"] = name_tags
    if ch == "CH1" and cleaned:
        raw["filename_tag"] = cleaned
    _write_settings(raw)
    return cleaned or sanitize_filename_tag(ch)


def current_preset(channel: str = "") -> ResolutionPreset:
    return preset_for_key(load_resolution_key(channel))


def resolution_display_label(preset: ResolutionPreset | None = None) -> str:
    p = preset or current_preset()
    if p.is_original:
        return "원본 (카메라)"
    return f"{p.width} x {p.height}"


def _scene_reference_status(channel: str = "") -> str:
    if not load_scene_reference_enabled(channel):
        return "미사용"
    return "사용" if reference_image_path(channel).is_file() else "미등록"


def format_recording_info_lines(
    preset: ResolutionPreset | None = None,
    *,
    channel: str = "",
    first_chunk_at: datetime | None = None,
    save_dir: Path | None = None,
    name_tag: str | None = None,
) -> tuple[str, str, str, str, str, str]:
    ch = (channel or "").strip()
    if load_timestamp_overlay(ch):
        ts = f"ON ({timestamp_position_label(channel=ch)})"
    else:
        ts = "OFF"
    p = preset or current_preset(ch)
    prefix = (
        sanitize_filename_tag(name_tag)
        if name_tag is not None and str(name_tag).strip()
        else (load_channel_name_tag(ch) if ch else load_filename_tag())
    )
    when = first_chunk_at or datetime.now()
    folder = save_dir or recording_day_dir(when, ch)
    stem = chunk_mp4_stem(prefix, when)
    return (
        f"녹화 해상도 : {resolution_display_label(p)}",
        f"녹화 길이 : {chunk_interval_label(channel=ch)}",
        f"녹화 시간 표시 : {ts}",
        f"녹화 기준이미지 : {_scene_reference_status(ch)}",
        f"녹화 경로 : {folder}",
        f"녹화 파일명 : {stem}.mp4",
    )

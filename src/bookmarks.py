"""Persist RTSP bookmarks (name + url) as JSON next to the executable / project root."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TypedDict

from .paths import project_root


class Bookmark(TypedDict):
    """name: 장비명/용도(없으면 빈 문자열). url: RTSP 주소."""

    name: str
    url: str


def bookmarks_path() -> Path:
    return project_root() / "rtsp_bookmarks.json"


def _dedupe_by_url(rows: list[Bookmark]) -> list[Bookmark]:
    seen_urls: set[str] = set()
    out: list[Bookmark] = []
    for row in rows:
        url = row["url"]
        if url in seen_urls:
            continue
        seen_urls.add(url)
        out.append(row)
    return out


def _normalize_row(item: Any) -> Bookmark | None:
    if isinstance(item, str):
        u = item.strip()
        if not u:
            return None
        return Bookmark(name="", url=u)
    if isinstance(item, dict):
        name = str(item.get("name", "") or "").strip()
        url = str(item.get("url", "") or "").strip()
        if not url:
            return None
        return Bookmark(name=name, url=url)
    return None


def load_bookmarks() -> list[Bookmark]:
    path = bookmarks_path()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    out: list[Bookmark] = []
    for item in raw:
        row = _normalize_row(item)
        if row is not None:
            out.append(row)
    return _dedupe_by_url(out)


def save_bookmarks(bookmarks: list[Bookmark]) -> None:
    path = bookmarks_path()
    clean: list[Bookmark] = []
    for b in bookmarks:
        url = (b.get("url") or "").strip()
        if not url:
            continue
        clean.append(
            Bookmark(
                name=(b.get("name") or "").strip(),
                url=url,
            )
        )
    clean = _dedupe_by_url(clean)
    path.write_text(
        json.dumps(clean, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

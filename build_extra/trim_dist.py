"""Post-PyInstaller cleanup: drop unused Qt/OpenCV payloads and duplicate ffmpeg."""

from __future__ import annotations

import shutil
from pathlib import Path


def trim_distribution(dist_root: Path) -> int:
    """Remove files not needed at runtime. Returns bytes removed."""
    dist_root = dist_root.resolve()
    internal = dist_root / "_internal"
    if not internal.is_dir():
        return 0

    removed = 0

    def unlink(path: Path) -> None:
        nonlocal removed
        if path.is_file():
            removed += path.stat().st_size
            path.unlink()

    def rmtree(path: Path) -> None:
        nonlocal removed
        if not path.exists():
            return
        for file in path.rglob("*"):
            if file.is_file():
                removed += file.stat().st_size
        shutil.rmtree(path, ignore_errors=True)

    rmtree(internal / "PyQt6" / "Qt6" / "translations")

    qt_bin = internal / "PyQt6" / "Qt6" / "bin"
    for name in ("Qt6Pdf.dll", "Qt6Network.dll", "Qt6Svg.dll"):
        unlink(qt_bin / name)

    plugins = internal / "PyQt6" / "Qt6" / "plugins"
    for rel in (
        "imageformats/qpdf.dll",
        "imageformats/qicns.dll",
        "imageformats/qtga.dll",
        "imageformats/qwbmp.dll",
        "imageformats/qgif.dll",
        "imageformats/qsvg.dll",
        "imageformats/qtiff.dll",
        "imageformats/qwebp.dll",
        "platforms/qminimal.dll",
        "platforms/qoffscreen.dll",
        "generic/qtuiotouchplugin.dll",
        "iconengines/qsvgicon.dll",
    ):
        unlink(plugins / rel)
    for sub in ("iconengines",):
        empty = plugins / sub
        if empty.is_dir() and not any(empty.iterdir()):
            empty.rmdir()

    rmtree(internal / "cv2" / "data")

    dup_ffmpeg = internal / "ffmpeg" / "ffmpeg.exe"
    unlink(dup_ffmpeg)
    dup_dir = internal / "ffmpeg"
    if dup_dir.is_dir() and not any(dup_dir.iterdir()):
        dup_dir.rmdir()

    for meta in internal.glob("*.dist-info"):
        if meta.is_dir():
            rmtree(meta)

    return removed


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1] if len(sys.argv) > 1 else "dist/RTSP2MP4")
    saved = trim_distribution(root)
    print(f"trim_dist: removed {saved / 1024 / 1024:.1f} MB from {root}")

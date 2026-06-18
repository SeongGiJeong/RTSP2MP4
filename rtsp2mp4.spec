# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path

project_dir = Path(SPECPATH)
icon_file = project_dir / "assets" / "rtsp2mp4.ico"

# ffmpeg.exe는 build.bat가 dist\RTSP2MP4\ffmpeg\ 에만 복사 (중복 번들 방지)
datas = []
if not (project_dir / "ffmpeg" / "ffmpeg.exe").is_file():
    print("WARNING: ffmpeg\\ffmpeg.exe not found — build.bat will fail.")

a = Analysis(
    [str(project_dir / "run.py")],
    pathex=[str(project_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "src.app",
        "src.channel_panel",
        "src.main",
        "src.bookmarks",
        "src.address_book_dialog",
        "src.preview_worker",
        "src.recorder",
        "src.recording_settings",
        "src.recording_settings_dialog",
        "src.scene_gate",
        "src.bitrate_chart",
        "src.paths",
        "src.subprocess_util",
        "sounddevice",
        "numpy",
        "cv2",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "scipy",
        "pandas",
        "tkinter",
        "unittest",
        "xmlrpc",
        "IPython",
        "notebook",
        "pytest",
        "setuptools",
        "distutils",
        "pip",
        "wheel",
        "PyQt6.QtNetwork",
        "PyQt6.QtPdf",
        "PyQt6.QtSvg",
        "PyQt6.QtOpenGL",
        "PyQt6.QtDBus",
        "PyQt6.QtMultimedia",
        "PyQt6.QtPrintSupport",
        "PyQt6.QtSql",
        "PyQt6.QtTest",
        "PyQt6.QtXml",
        "PyQt6.QtQuick",
        "PyQt6.QtQml",
        "PyQt6.QtWebEngine",
        "PyQt6.QtWebEngineCore",
        "PyQt6.QtWebEngineWidgets",
        "cv2.gapi",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RTSP2MP4",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=str(icon_file) if icon_file.is_file() else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="RTSP2MP4",
)

sys.path.insert(0, str(project_dir))
from build_extra.trim_dist import trim_distribution

_dist = project_dir / "dist" / "RTSP2MP4"
_saved = trim_distribution(_dist)
print(f"trim_dist: removed {_saved / 1024 / 1024:.1f} MB from {_dist}")

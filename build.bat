@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo === RTSP2MP4 build ===

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv
)

call .venv\Scripts\activate.bat
pip install -r requirements.txt pyinstaller pillow -q

if not exist "assets\rtsp2mp4.ico" (
    if exist "P:\20260520_REC\ICO.jpg" (
        echo Creating icon from ICO.jpg ...
        python -c "from PIL import Image; img=Image.open(r'P:\20260520_REC\ICO.jpg').convert('RGBA'); img.save('assets/rtsp2mp4.ico', format='ICO', sizes=[(256,256),(128,128),(64,64),(48,48),(32,32),(16,16)])"
    ) else (
        echo WARNING: Icon source not found. Build continues without custom icon.
    )
)

if not exist "ffmpeg\ffmpeg.exe" (
    echo ERROR: ffmpeg\ffmpeg.exe not found.
    echo Place ffmpeg.exe in the ffmpeg\ folder before building.
    exit /b 1
)

for %%A in ("ffmpeg\ffmpeg.exe") do set "FFMPEG_SIZE=%%~zA"
if %FFMPEG_SIZE% GTR 104857600 (
    echo NOTE: ffmpeg.exe is large ^(%FFMPEG_SIZE% bytes^).
    echo       Smaller "essentials" build ^(~80MB^) works for RTSP/MP4 and shrinks the installer.
)

echo Running PyInstaller ...
pyinstaller --noconfirm --clean rtsp2mp4.spec
if errorlevel 1 exit /b 1

if not exist "dist\RTSP2MP4\RTSP2MP4.exe" (
    echo ERROR: dist\RTSP2MP4\RTSP2MP4.exe was not created.
    exit /b 1
)

if not exist "dist\RTSP2MP4\ffmpeg" mkdir "dist\RTSP2MP4\ffmpeg"
copy /Y "ffmpeg\ffmpeg.exe" "dist\RTSP2MP4\ffmpeg\" >nul
echo Bundled ffmpeg.exe
if exist "ffmpeg\ffprobe.exe" (
    copy /Y "ffmpeg\ffprobe.exe" "dist\RTSP2MP4\ffmpeg\" >nul
    echo Bundled ffprobe.exe
)

echo.
echo Portable build: dist\RTSP2MP4\RTSP2MP4.exe

set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"

if defined ISCC (
    echo Building installer with Inno Setup ...
    "%ISCC%" "installer\rtsp2mp4.iss"
    if errorlevel 1 exit /b 1
    echo Installer: dist\RTSP2MP4_Setup.exe
) else (
    echo.
    echo Inno Setup 6 not found - skipped installer creation.
    echo Install Inno Setup 6, then run:
    echo   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\rtsp2mp4.iss
    echo.
    echo Or zip dist\RTSP2MP4\ and distribute the folder.
)

echo.
echo Build complete.
endlocal

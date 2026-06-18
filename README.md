# RTSP2MP4

Windows desktop app: up to **4 RTSP channels** (CH1–CH4) with live preview, bitrate graph, mute, and H.264 MP4 recording per channel.

## Project layout (v1)

```
RTSP2MP4/
├── run.py              # Entry point
├── dev.bat             # Run from source
├── build.bat           # Build exe (PyInstaller)
├── requirements.txt
├── rtsp2mp4.spec
├── ffmpeg/             # Place ffmpeg.exe here
├── recordings/         # MP4 기본 출력 루트 (파일 날짜별 연/월/일 폴더, 1시간 단위 파일)
├── rtsp_bookmarks.json  # 자동 생성 (주소 목록, 비밀번호 포함 가능 — git 제외)
├── rtsp_recording_dir.json  # 선택 시: 사용자 지정 녹화 루트 경로 (git 제외)
├── rtsp_recording_settings.json  # 녹화 해상도 (git 제외)
└── src/
    ├── main.py
    ├── app.py
    ├── channel_panel.py
    ├── preview_worker.py
    ├── recorder.py
    ├── recording_settings.py
    ├── recording_settings_dialog.py
    ├── scene_gate.py
    ├── address_book_dialog.py
    ├── bookmarks.py
    ├── bitrate_chart.py
    ├── subprocess_util.py
    └── paths.py
```

`rtsp_bookmarks.json` 예시:

```json
[
  { "name": "중계용", "url": "rtsp://192.168.0.10:554/stream" }
]
```

기존 형식(`["rtsp://..."]` 문자열만 있는 배열)도 그대로 읽습니다.

## Requirements

- Windows 10/11
- Python 3.10+
- FFmpeg (`ffmpeg.exe` in `ffmpeg/` or on PATH)

## Run (development)

```powershell
cd d:\20260520_CursorProject\RTSP2MP4
.\dev.bat
```

Or: `pip install -r requirements.txt` then `python run.py`

## Build (Windows 설치 파일)

### 준비

1. `ffmpeg\ffmpeg.exe` 를 프로젝트에 넣어 둡니다 (녹화·프리뷰에 필요).
   - **용량 절감:** [gyan.dev FFmpeg builds](https://www.gyan.dev/ffmpeg/builds/) 의 **release essentials** (~80 MB) 로 충분합니다. full build(~140 MB)는 설치본이 불필요하게 커집니다.
2. (선택) [Inno Setup 6](https://jrsoftware.org/isinfo.php) — 설치 프로그램 생성용.

### 빌드

```powershell
cd d:\20260520_CursorProject\RTSP2MP4
.\build.bat
```

### 결과물

| 파일 | 설명 | 대략 크기 |
|---|---|---|
| `dist\RTSP2MP4_Setup.exe` | **배포용 설치 프로그램** (권장) | ~200–280 MB |
| `dist\RTSP2MP4\RTSP2MP4.exe` | 포터블 실행 (폴더째 복사) | 폴더 전체 ~330–430 MB |

- 아이콘: `assets\rtsp2mp4.ico` 를 exe·설치 파일에 적용합니다.
- Python·FFmpeg·OpenCV 등 필요 구성 요소가 설치본에 포함됩니다. **별도 Python 설치 불필요.**

### 다른 PC에 설치·실행

**방법 A — 설치 프로그램 (권장)**

1. `dist\RTSP2MP4_Setup.exe` 를 USB·네트워크 등으로 대상 PC에 복사합니다.
2. 더블클릭 후 안내에 따라 설치합니다. (관리자 권한 없이 사용자 폴더에 설치 가능)
3. 시작 메뉴 **RTSP2MP4** 또는 바탕 화면 바로 가기(설치 시 선택)로 실행합니다.
4. 제거: Windows **설정 → 앱 → RTSP2MP4 → 제거**

**방법 B — 포터블**

1. `dist\RTSP2MP4` **폴더 전체**를 그대로 복사합니다 (`ffmpeg` 하위 폴더 포함 필수).
2. `RTSP2MP4.exe` 를 실행합니다.

### 요구 사항 (대상 PC)

- Windows 10 / 11 (64비트)
- RTSP 카메라 네트워크 접근 가능
- (선택) 녹화 저장용 디스크 여유 공간

## Build exe (legacy)

```powershell
.\build.bat
```

Output: `dist\RTSP2MP4\RTSP2MP4.exe` and `dist\RTSP2MP4_Setup.exe`

## Usage

### 채널 (CH1–CH4)

- **CH1** 은 항상 표시됩니다.
- **CH2 ~ CH4** 는 상단 체크박스로 켜고 끌 수 있습니다.
- 채널마다 **주소 · 연결 · 프리뷰 · 음소거 · 녹화 · 중지 · 파일 태그 · 비트레이트 그래프** 가 독립적으로 동작합니다.
- 녹화 파일명: `CH1_[태그]_YYYYMMDD_HHMMSS.mp4` 형식 (채널별 태그 저장).
- **[주소 편집]** · **[경로 편집]** · **[녹화 설정]** 은 전체 채널 공통입니다.

### 기본 흐름

1. **[주소 편집]**으로 RTSP URL 목록을 추가·삭제 (저장 파일: `rtsp_bookmarks.json`)
2. 각 채널 콤보에서 주소 선택 또는 직접 입력 → **[연결]**
3. **음소거** / **녹화** / **중지** — 녹화 루트는 기본 `recordings\` 또는 [경로 편집]. [녹화 설정]에서 해상도·시각 표시·기준 이미지 등을 지정합니다. 저장 위치는 파일 날짜 기준 `연\월\일` 폴더, **매 시 정각** 1시간 단위 파일.

## Related: STREAM2FILE

Universal 1-channel stream monitor (RTP/UDP/RTSP/RTMP/SRT, multi-audio, closed captions) lives in a **separate repository**:

- Local: `../STREAM2FILE`
- GitHub: https://github.com/SeongGiJeong/STREAM2FILE

## Notes

- Each channel uses separate preview and recording RTSP sessions. Some cameras allow only one client per stream — if recording fails, check the camera’s connection limit. With multiple channels, each needs its own RTSP URL (or a camera that supports multiple clients).
- Recording uses a temporary `._part.mp4` file per chunk, then renames to `.mp4` when the chunk finishes.
- RTSP transport: TCP.

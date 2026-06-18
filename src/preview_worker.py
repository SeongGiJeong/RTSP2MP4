"""RTSP 미리보기: OpenCV(영상) + FFmpeg UDP(오디오)."""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import threading
import time
from urllib.parse import urlparse

import cv2
import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

from .paths import ffmpeg_executable
from .subprocess_util import CREATE_NO_WINDOW, drain_stderr

try:
    import cv2.utils.logging as _cv_log

    _cv_log.setLogLevel(
        getattr(_cv_log, "LOG_LEVEL_SILENT", getattr(_cv_log, "LOG_LEVEL_ERROR", 0))
    )
except Exception:
    pass

log = logging.getLogger(__name__)

RECONNECT_DELAY_SEC = 2
MAX_CONNECT_FAILS = 3
TCP_PORT_TIMEOUT_SEC = 3.0
OPEN_CAPTURE_TIMEOUT_SEC = 10.0
SESSION_CONNECT_TIMEOUT_SEC = 22.0
TOTAL_CONNECT_ABORT_SEC = 40.0
READ_TIMEOUT_SEC = 8.0
# read 타임아웃 후 cap.read() 스레드가 끝날 때까지 대기(이전에 release와 겹치면 libavcodec 크래시)
READ_DRAIN_SEC = 15.0
OPEN_CAPTURE_DRAIN_SEC = 5.0
# 이 시간 동안 새 프레임이 없으면 영상 세션을 끊고 자동 재연결한다
STALL_RECONNECT_SEC = 12.0
READ_FAIL_LIMIT = 24
# H.264 라이브 스트림 평균 압축률(픽셀당 비트) — 디코딩 크기가 아닌 수신량 추정용
ESTIMATED_BPP = 0.08
AUDIO_RATE = 44100
AUDIO_CHANNELS = 2


class _CaptureSession:
    """VideoCapture read/release 직렬화 — 진행 중 read가 있을 때 release 금지."""

    def __init__(self, cap: cv2.VideoCapture) -> None:
        self._cap = cap
        self._io_lock = threading.Lock()
        self._read_thread: threading.Thread | None = None
        self._read_done = threading.Event()
        self._read_box: list = [False, None]
        self._released = False

    def read_timed(self, timeout: float) -> tuple[bool, object | None, bool]:
        if self._released:
            return False, None, True
        if not self.drain_read(0.0):
            return False, None, True

        self._read_done.clear()
        self._read_box = [False, None]

        def _read() -> None:
            try:
                with self._io_lock:
                    if self._released:
                        return
                    self._read_box[0], self._read_box[1] = self._cap.read()
            except Exception:
                self._read_box[0], self._read_box[1] = False, None
            finally:
                self._read_done.set()

        t = threading.Thread(target=_read, name="preview-cap-read", daemon=True)
        self._read_thread = t
        t.start()

        if not self._read_done.wait(timeout):
            return False, None, True

        self._read_thread = None
        ok, frame = self._read_box[0], self._read_box[1]
        return bool(ok), frame, False

    def drain_read(self, timeout: float) -> bool:
        t = self._read_thread
        if t is None or not t.is_alive():
            self._read_thread = None
            return True
        if self._read_done.wait(timeout):
            t.join(0.5)
            self._read_thread = None
            return True
        t.join(timeout)
        if t.is_alive():
            return False
        self._read_thread = None
        return True

    def release(self) -> None:
        if self._released:
            return
        if not self.drain_read(READ_DRAIN_SEC):
            log.warning(
                "preview: cap.read still active after %.0fs; skip release to avoid crash",
                READ_DRAIN_SEC,
            )
            self._released = True
            return
        self._released = True
        with self._io_lock:
            try:
                self._cap.release()
            except Exception:
                pass


class PreviewWorker(QThread):
    frame_ready = pyqtSignal(QImage)
    stats_ready = pyqtSignal(float)
    status_changed = pyqtSignal(str)
    connection_failed = pyqtSignal(str)
    connection_aborted = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._url = ""
        self._running = False
        self._auto_reconnect = True
        self._muted = False
        self._lock = threading.Lock()
        # 오디오 스트림(PortAudio) 접근 직렬화: write/close 동시 실행 시 네이티브 크래시 방지
        self._audio_lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._sd_out: sd.OutputStream | None = None

    def set_url(self, url: str) -> None:
        with self._lock:
            self._url = url.strip()

    def set_auto_reconnect(self, enabled: bool) -> None:
        with self._lock:
            self._auto_reconnect = enabled

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self._muted = muted
        # _lock 해제 후 닫기(_audio_lock과의 락 순서 역전·데드락 방지)
        if muted:
            self._close_audio()

    def stop(self) -> None:
        with self._lock:
            self._running = False
        self._stop_ffmpeg()
        self._close_audio()

    def _is_muted(self) -> bool:
        with self._lock:
            return self._muted

    def _alive(self) -> bool:
        with self._lock:
            return self._running

    def _url_now(self) -> str:
        with self._lock:
            return self._url

    def _reconnect_on(self) -> bool:
        with self._lock:
            return self._auto_reconnect

    def _stop_ffmpeg(self) -> None:
        proc = self._process
        self._process = None
        if not proc:
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        except Exception:
            pass

    def _close_audio(self) -> None:
        with self._audio_lock:
            self._close_audio_locked()

    def _close_audio_locked(self) -> None:
        if self._sd_out is None:
            return
        try:
            self._sd_out.stop()
            self._sd_out.close()
        except Exception:
            pass
        self._sd_out = None

    @staticmethod
    def _udp_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def _audio_loop(self, port: int) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(1.0)
        try:
            sock.bind(("127.0.0.1", port))
            while self._alive():
                try:
                    data, _ = sock.recvfrom(65536)
                except socket.timeout:
                    if self._process and self._process.poll() is not None:
                        break
                    continue
                except OSError:
                    if self._process and self._process.poll() is not None:
                        break
                    continue
                if not data or self._is_muted() or not self._alive():
                    continue
                samples = np.frombuffer(data, dtype=np.int16)
                n = samples.size - (samples.size % AUDIO_CHANNELS)
                if n < AUDIO_CHANNELS:
                    continue
                frames = samples[:n].reshape(-1, AUDIO_CHANNELS)
                with self._audio_lock:
                    if not self._alive() or self._is_muted():
                        continue
                    out = self._open_audio_locked()
                    if out is None:
                        continue
                    try:
                        out.write(frames)
                    except Exception:
                        self._close_audio_locked()
        finally:
            self._close_audio()
            sock.close()

    def _open_audio_locked(self) -> sd.OutputStream | None:
        if self._sd_out is not None:
            return self._sd_out
        try:
            self._sd_out = sd.OutputStream(
                samplerate=AUDIO_RATE,
                channels=AUDIO_CHANNELS,
                dtype="int16",
                blocksize=1024,
                latency="low",
            )
            self._sd_out.start()
            return self._sd_out
        except sd.PortAudioError:
            return None

    @staticmethod
    def _estimate_receive_kbps(pixel_area: int, frame_count: int, dt: float) -> float:
        """프레임 수신률·해상도로 네트워크 수신 비트레이트(kbits/s) 추정."""
        if pixel_area <= 0 or frame_count <= 0 or dt <= 0:
            return 0.0
        fps = frame_count / dt
        return pixel_area * fps * ESTIMATED_BPP / 1000.0

    @staticmethod
    def _tcp_port_open(url: str, timeout: float = TCP_PORT_TIMEOUT_SEC) -> bool:
        """RTSP 포트에 TCP 연결이 되는지 확인(잘못된 포트·방화벽 드롭 시 OpenCV 무한 대기 방지)."""
        parsed = urlparse(url)
        host = parsed.hostname
        if not host:
            return False
        port = parsed.port
        if port is None:
            port = 322 if parsed.scheme == "rtsps" else 554
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    @staticmethod
    def _rtsp_capture_options() -> None:
        # stimeout(µs): 잘못된 포트 등으로 read/connect가 오래 막히지 않도록
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
            "rtsp_transport;tcp|stimeout;5000000"
        )

    @classmethod
    def _open_capture_timed(
        cls, url: str, timeout: float = OPEN_CAPTURE_TIMEOUT_SEC
    ) -> cv2.VideoCapture | None:
        """VideoCapture()는 잘못된 포트에서 TCP 연결에 오래 걸릴 수 있어 타임아웃으로 감싼다."""
        cls._rtsp_capture_options()
        box: list[cv2.VideoCapture | None] = [None]

        def _open() -> None:
            try:
                cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
                if cap.isOpened():
                    box[0] = cap
                else:
                    cap.release()
            except Exception:
                pass

        t = threading.Thread(target=_open, name="preview-cap-open", daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            log.warning("preview VideoCapture open timeout (%.0fs)", timeout)
            t.join(OPEN_CAPTURE_DRAIN_SEC)
            if t.is_alive():
                return None
        return box[0]

    def _video_loop(self, url: str, on_first_frame=None) -> bool:
        if not self._tcp_port_open(url):
            log.warning("preview tcp port unreachable: %s", url)
            return False
        # 영상은 RTSP를 직접 열어 UDP 중간 손실(SPS/PPS 누락)을 피한다.
        cap = self._open_capture_timed(url)
        if cap is None:
            return False
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass

        session = _CaptureSession(cap)
        got = False
        fails = 0
        session_started = time.monotonic()
        t_stats = time.monotonic()
        last_frame_at = time.monotonic()
        stats_frames = 0
        pixel_area = 0

        try:
            while self._alive():
                if (
                    not got
                    and time.monotonic() - session_started
                    >= SESSION_CONNECT_TIMEOUT_SEC
                ):
                    log.warning(
                        "preview connect timeout (no first frame, %.0fs)",
                        SESSION_CONNECT_TIMEOUT_SEC,
                    )
                    break

                if time.monotonic() - last_frame_at >= STALL_RECONNECT_SEC:
                    log.warning("preview video stalled %.0fs, reconnecting", STALL_RECONNECT_SEC)
                    break

                ok, frame, timed_out = session.read_timed(READ_TIMEOUT_SEC)
                if timed_out:
                    fails += 3
                    if fails >= READ_FAIL_LIMIT:
                        log.warning("preview video read timeout, reconnecting")
                        break
                    if not session.drain_read(READ_DRAIN_SEC):
                        log.warning("preview video read stuck, reconnecting")
                        break
                    continue

                if not ok or frame is None:
                    fails += 1
                    if fails >= READ_FAIL_LIMIT:
                        break
                    time.sleep(0.02)
                    continue
                fails = 0
                if not got:
                    self.status_changed.emit("연결됨")
                    if on_first_frame is not None:
                        on_first_frame()
                got = True
                last_frame_at = time.monotonic()
                try:
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                except Exception:
                    continue
                h, w = rgb.shape[:2]
                if pixel_area == 0:
                    pixel_area = w * h
                stats_frames += 1
                self.frame_ready.emit(
                    QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
                )
                now = time.monotonic()
                if now - t_stats >= 0.5:
                    dt = now - t_stats
                    kbps = self._estimate_receive_kbps(pixel_area, stats_frames, dt)
                    if kbps > 0:
                        self.stats_ready.emit(kbps)
                    stats_frames = 0
                    t_stats = now
        finally:
            session.release()
        return got

    def _run_session(self, url: str) -> bool:
        ffmpeg = ffmpeg_executable()
        if ffmpeg is None:
            self.connection_failed.emit("ffmpeg.exe를 찾을 수 없습니다.")
            return False

        a_port = self._udp_port()

        audio_t: threading.Thread | None = None
        audio_started = False

        def start_audio() -> None:
            nonlocal audio_t, audio_started
            if audio_started:
                return
            audio_started = True
            cmd = [
                str(ffmpeg),
                "-hide_banner",
                "-loglevel",
                "error",
                "-fflags",
                "nobuffer",
                "-flags",
                "low_delay",
                "-rtsp_transport",
                "tcp",
                "-i",
                url,
                "-map",
                "0:a:0?",
                "-ar",
                str(AUDIO_RATE),
                "-ac",
                str(AUDIO_CHANNELS),
                "-f",
                "s16le",
                f"udp://127.0.0.1:{a_port}?pkt_size=1316",
            ]
            try:
                self._process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    creationflags=CREATE_NO_WINDOW,
                )
            except OSError as exc:
                log.warning("preview audio ffmpeg: %s", exc)
                return
            threading.Thread(
                target=drain_stderr, args=(self._process.stderr,), daemon=True
            ).start()
            audio_t = threading.Thread(
                target=self._audio_loop, args=(a_port,), daemon=True
            )
            audio_t.start()

        ok = self._video_loop(url, on_first_frame=start_audio)
        self._stop_ffmpeg()
        self._close_audio()
        if audio_t is not None:
            audio_t.join(timeout=2)
        return ok

    def run(self) -> None:
        with self._lock:
            self._running = bool(self._url)
        if not self._url:
            self.connection_failed.emit("RTSP URL이 비어 있습니다.")
            return

        first = True
        fails = 0
        ever_connected = False
        warned_streak = False
        connect_started = time.monotonic()
        abort_msg = (
            "영상+오디오 연결에 실패했습니다.\n"
            "주소를 확인한 뒤 다시 [연결]해 주세요."
        )

        def _abort_initial_connect() -> None:
            self.connection_aborted.emit(abort_msg)
            with self._lock:
                self._running = False

        while self._alive():
            if (
                not ever_connected
                and time.monotonic() - connect_started >= TOTAL_CONNECT_ABORT_SEC
            ):
                log.warning(
                    "preview initial connect gave up after %.0fs",
                    TOTAL_CONNECT_ABORT_SEC,
                )
                _abort_initial_connect()
                break

            self.status_changed.emit("연결 중…" if first else "재연결 중…")
            first = False
            try:
                ok = self._run_session(self._url_now())
            except Exception as exc:
                log.exception("preview: %s", exc)
                ok = False
            if not self._alive():
                break
            if ok:
                ever_connected = True
                fails = 0
                warned_streak = False
            else:
                fails += 1
                if not ever_connected and fails >= MAX_CONNECT_FAILS:
                    _abort_initial_connect()
                    break
                if ever_connected and fails >= MAX_CONNECT_FAILS and not warned_streak:
                    self.connection_failed.emit("연결 끊김 — 재연결 시도 중…")
                    warned_streak = True
            if not self._reconnect_on():
                break
            end = time.monotonic() + RECONNECT_DELAY_SEC * min(fails, 4)
            while time.monotonic() < end and self._alive():
                time.sleep(0.2)

        with self._lock:
            self._running = False
        self._close_audio()
        self.status_changed.emit("연결 해제됨")

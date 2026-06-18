"""FFmpeg: RTSP 직접 연결 → 구간별 MP4 (미리보기와 별도 세션)."""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from .paths import ffmpeg_executable, recording_day_dir, recordings_dir
from .subprocess_util import CREATE_NO_WINDOW, drain_stderr
from .recording_settings import (
    build_recording_vf,
    chunk_mp4_stem,
    current_preset,
    load_chunk_interval_seconds,
    load_filename_tag,
    sanitize_filename_tag,
)

log = logging.getLogger(__name__)


def _next_wall_boundary(t: datetime, interval_sec: int) -> datetime:
    t = t.replace(microsecond=0)
    if interval_sec == 3600:
        if t.minute == 0 and t.second == 0:
            return t + timedelta(hours=1)
        return t.replace(minute=0, second=0) + timedelta(hours=1)
    if interval_sec == 60:
        if t.second == 0:
            return t + timedelta(minutes=1)
        return t.replace(second=0) + timedelta(minutes=1)
    step_min = interval_sec // 60
    if t.second == 0 and t.minute % step_min == 0:
        return t + timedelta(minutes=step_min)
    total_min = t.hour * 60 + t.minute
    next_total = ((total_min // step_min) + 1) * step_min
    base = t.replace(hour=0, minute=0, second=0, microsecond=0)
    return base + timedelta(minutes=next_total)


def _discard_empty(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size == 0:
            path.unlink()
    except OSError:
        pass


def _finalize(tmp: Path, final: Path) -> bool:
    try:
        if not tmp.is_file() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            _discard_empty(final)
            return False
        if final.exists():
            final.unlink()
        tmp.replace(final)
        return True
    except OSError as exc:
        log.warning("finalize %s: %s", final.name, exc)
        _discard_empty(tmp)
        _discard_empty(final)
        return False


def _graceful_quit(proc: subprocess.Popen | None, wait_sec: float = 12.0) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        if proc.stdin:
            proc.stdin.write(b"q")
            proc.stdin.flush()
            proc.stdin.close()
    except (BrokenPipeError, OSError, ValueError):
        pass
    try:
        proc.wait(timeout=wait_sec)
    except subprocess.TimeoutExpired:
        try:
            proc.terminate()
            proc.wait(timeout=4)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass


class Recorder:
    """벽시계 구간마다 FFmpeg를 새로 띄워 RTSP → MP4."""

    CHUNK_GAP_SEC = 0.5
    MIN_CHUNK_BYTES = 32_768
    START_RETRIES = 4
    RETRY_DELAY_SEC = 2.0
    START_PROBE_SEC = 0.8

    def __init__(self) -> None:
        self._rtsp_url = ""
        self._recordings_base: Path | None = None
        self._last_output_dir: Path | None = None
        self._ffmpeg: Path | None = None
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._proc_lock = threading.Lock()
        self._start_fail: RuntimeError | None = None
        self._first_ready = threading.Event()
        self._lifecycle = threading.Lock()
        self._channel = ""
        self._settings_channel = ""
        self._chunk_hook = None
        self._tmp: Path | None = None
        self._out: Path | None = None
        self._paused = threading.Event()
        self._fast_resume = False

    def set_chunk_started_hook(self, hook) -> None:
        self._chunk_hook = hook

    @property
    def is_recording(self) -> bool:
        t = self._worker
        return t is not None and t.is_alive()

    @property
    def session_paused_for_scene(self) -> bool:
        return self.is_recording and self._paused.is_set()

    def pause_for_scene_gate(self) -> None:
        if self.is_recording:
            self._paused.set()

    def resume_after_scene_gate(self) -> None:
        if self.is_recording and self._paused.is_set():
            self._fast_resume = True
            self._paused.clear()

    @property
    def output_path(self) -> Path | None:
        return self._last_output_dir or self._recordings_base

    def _chunk_cmd(
        self, url: str, tmp: Path, duration_sec: float, title: str
    ) -> list[str]:
        assert self._ffmpeg
        vf = build_recording_vf(
            current_preset(self._settings_channel),
            channel=self._settings_channel,
        )
        cmd: list[str] = [
            str(self._ffmpeg),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-rtsp_transport",
            "tcp",
            "-i",
            url,
        ]
        if vf:
            cmd.extend(
                [
                    "-map",
                    "0:v:0",
                    "-vf",
                    vf,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "23",
                ]
            )
        else:
            cmd.extend(["-map", "0:v:0", "-c:v", "copy"])
        cmd.extend(
            [
                "-map",
                "0:a:0?",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-movflags",
                "+frag_keyframe+empty_moov+default_base_moof",
                # 입력(RTSP)의 메타데이터 제거 후 제목을 파일명과 동일하게 설정
                "-map_metadata",
                "-1",
                "-metadata",
                f"title={title}",
                "-t",
                f"{max(0.5, duration_sec):.3f}",
                str(tmp.resolve()),
            ]
        )
        return cmd

    def _sleep_until(self, deadline: datetime) -> bool:
        while datetime.now() < deadline:
            if self._stop.is_set() or self._paused.is_set():
                return False
            delay = (deadline - datetime.now()).total_seconds()
            self._stop.wait(timeout=min(max(delay, 0), 0.25))
        return not self._stop.is_set()

    def _run(self) -> None:
        assert self._recordings_base
        interval = load_chunk_interval_seconds(self._settings_channel)
        first_segment = True
        # None → 현재 시각부터 시작(최초 녹화 또는 씬 게이트 재개).
        # 값이 있으면 해당 벽시계 경계부터 시작(연속 구간).
        next_start: datetime | None = None

        while not self._stop.is_set():
            # 기준 이미지(일시정지) 동안 대기 → 해제되면 '현재 시각'부터 새 구간 시작
            was_paused = False
            while self._paused.is_set() and not self._stop.is_set():
                was_paused = True
                self._stop.wait(0.2)
            if self._stop.is_set():
                break
            if was_paused:
                next_start = None

            boundary_aligned = next_start is not None
            if boundary_aligned:
                if not self._sleep_until(next_start):
                    # 대기 중 정지/일시정지 → 다음 구간은 현재 시각부터 다시 잡는다
                    next_start = None
                    if self._stop.is_set():
                        break
                    continue
                w_start = next_start
                if not self._fast_resume:
                    self._stop.wait(self.CHUNK_GAP_SEC)
            else:
                w_start = datetime.now()
            self._fast_resume = False
            if self._stop.is_set():
                break

            w_end = _next_wall_boundary(w_start, interval)

            proc = None
            tmp = out = None
            mark = w_start.replace(microsecond=0)

            for attempt in range(1, self.START_RETRIES + 1):
                if self._stop.is_set():
                    break
                now = datetime.now()
                dur = max(0.5, (w_end - now).total_seconds())
                # 연속 구간은 경계 시각, 재개/최초 구간은 실제 시작 시각으로 이름을 붙인다
                mark = (w_start if boundary_aligned else now).replace(microsecond=0)
                stem = chunk_mp4_stem(self._channel, mark)
                day = recording_day_dir(mark, self._settings_channel)
                self._last_output_dir = day
                out = day / f"{stem}.mp4"
                tmp = out.with_name(f"{out.stem}._part{out.suffix}")
                _discard_empty(out)
                tmp.unlink(missing_ok=True)

                try:
                    proc = subprocess.Popen(
                        self._chunk_cmd(self._rtsp_url, tmp, dur, stem),
                        stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        creationflags=CREATE_NO_WINDOW,
                    )
                except OSError as exc:
                    if attempt < self.START_RETRIES:
                        self._stop.wait(self.RETRY_DELAY_SEC)
                        continue
                    if first_segment:
                        self._start_fail = RuntimeError(str(exc))
                        self._first_ready.set()
                    break

                with self._proc_lock:
                    self._proc = proc
                self._tmp, self._out = tmp, out
                time.sleep(self.START_PROBE_SEC)

                if proc.poll() is None:
                    threading.Thread(
                        target=drain_stderr, args=(proc.stderr,), daemon=True
                    ).start()
                    break

                err = ""
                if proc.stderr:
                    try:
                        err = proc.stderr.read().decode("utf-8", errors="replace")[:600]
                    except OSError:
                        pass
                log.warning("chunk %s start fail rc=%s %s", out.name, proc.returncode, err)
                # 시작 실패 시 부분 파일(_part)을 무조건 제거해 잔여 파일을 남기지 않는다
                tmp.unlink(missing_ok=True)
                with self._proc_lock:
                    self._proc = None
                proc = None
                if attempt < self.START_RETRIES:
                    self._stop.wait(self.RETRY_DELAY_SEC)

            if self._stop.is_set():
                break
            if proc is None or proc.poll() is not None:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
                if first_segment:
                    self._start_fail = RuntimeError(
                        "녹화 FFmpeg를 시작하지 못했습니다. RTSP·네트워크를 확인하세요."
                    )
                    self._first_ready.set()
                    return
                # 연속 구간 시작 실패: 현재 시각부터 재시도
                next_start = None
                self._stop.wait(self.RETRY_DELAY_SEC)
                continue

            if self._chunk_hook:
                try:
                    self._chunk_hook(mark)
                except Exception as exc:
                    log.warning("chunk hook: %s", exc)
            if first_segment:
                self._first_ready.set()
                first_segment = False

            stop_early = pause_early = False
            while proc.poll() is None:
                if self._stop.wait(0.2):
                    stop_early = True
                    break
                if self._paused.is_set():
                    pause_early = True
                    break

            with self._proc_lock:
                self._proc = None

            if pause_early and not self._stop.is_set():
                _graceful_quit(proc)
                if _finalize(tmp, out):
                    log.info("chunk saved (scene): %s", out.name)
                self._tmp = self._out = None
                # 재개 시 현재 시각부터 시작하도록(과거 경계 구간 생성 방지)
                next_start = None
                continue

            if stop_early or self._stop.is_set():
                _graceful_quit(proc)
                if _finalize(tmp, out):
                    log.info("chunk saved (stop): %s", out.name)
                self._tmp = self._out = None
                return

            if proc.returncode not in (0, None):
                log.warning("chunk %s rc=%s", out.name, proc.returncode)
                tmp.unlink(missing_ok=True)
                _discard_empty(out)
            elif tmp.stat().st_size < self.MIN_CHUNK_BYTES:
                log.warning("chunk %s too small", out.name)
                tmp.unlink(missing_ok=True)
                _discard_empty(out)
            elif _finalize(tmp, out):
                log.info("chunk saved: %s", out.name)

            self._tmp = self._out = None
            # 다음 구간은 이 구간의 끝(벽시계 경계)부터 이어간다
            next_start = w_end

        if self._tmp and self._out:
            _graceful_quit(self._proc)
            if _finalize(self._tmp, self._out):
                log.info("chunk saved (shutdown): %s", self._out.name)
            self._tmp = self._out = None

    def start(
        self,
        rtsp_url: str,
        *,
        channel: str = "",
        settings_channel: str = "",
    ) -> Path:
        with self._lifecycle:
            if self.is_recording:
                raise RuntimeError("이미 녹화 중입니다.")
            self._shutdown()

            ffmpeg = ffmpeg_executable()
            if ffmpeg is None:
                raise FileNotFoundError(
                    "ffmpeg.exe를 찾을 수 없습니다. ffmpeg/ 폴더에 넣거나 PATH에 추가하세요."
                )

            url = (rtsp_url or "").strip()
            if not url:
                raise RuntimeError("RTSP URL이 비어 있습니다.")

            started = datetime.now()
            self._rtsp_url = url
            self._ffmpeg = ffmpeg
            self._settings_channel = (settings_channel or "").strip()
            self._recordings_base = recordings_dir(self._settings_channel)
            self._last_output_dir = recording_day_dir(
                started, self._settings_channel
            )
            if (channel or "").strip():
                self._channel = sanitize_filename_tag(channel)
            else:
                self._channel = load_filename_tag()
            self._start_fail = None
            self._first_ready = threading.Event()
            self._stop.clear()
            self._paused.clear()
            self._fast_resume = False

            self._worker = threading.Thread(target=self._run, name="Recorder", daemon=True)
            self._worker.start()

            if not self._first_ready.wait(timeout=20.0):
                self._shutdown()
                raise RuntimeError("녹화가 시작되지 않았습니다. RTSP·네트워크를 확인하세요.")
            if self._start_fail:
                fail = self._start_fail
                self._shutdown()
                raise fail

            self._first_ready = None
            return self._last_output_dir

    def _shutdown(self) -> None:
        self._paused.clear()
        self._fast_resume = False
        self._stop.set()
        w = self._worker
        if w:
            w.join(timeout=25)
            if w.is_alive():
                with self._proc_lock:
                    p = self._proc
                _graceful_quit(p)
                try:
                    if p:
                        p.kill()
                except OSError:
                    pass
                w.join(timeout=8)
        if self._tmp and self._out:
            _finalize(self._tmp, self._out)
        self._worker = None
        with self._proc_lock:
            self._proc = None
        self._tmp = self._out = None
        self._stop.clear()

    def stop(self) -> None:
        with self._lifecycle:
            self._shutdown()
            self._ffmpeg = None

"""Launch capacity: the whisper pool size (env first, then cores and RAM),
the time-based guard that scores a take without whisper when the wait is long,
and the asyncio thread pool size. No whisper model is loaded."""

import threading
import time
from pathlib import Path

import pytest

import main
import transcribe
from routers import takes as takes_r

LINE = "おはようございます"


@pytest.mark.parametrize("cores,ram,want", [
    (8, 16000, 4),   # the prod box: one worker per two cores
    (4, 16000, 2),
    (1, 16000, 1),
    (2, 16000, 1),
    (32, 64000, transcribe.MAX_DEFAULT_WORKERS),
    (8, 3700, 1),    # little RAM over the reserve: one worker
    (8, 4800, 2),
    (8, 5599, 2),
    (8, 6400, 4),
    (8, 1000, 1),    # under the reserve still gives one, never zero
    (8, None, 4),    # no /proc/meminfo: cores alone
])
def test_default_workers_follow_cores_and_ram(cores, ram, want):
    assert transcribe.default_workers(cores, ram) == want


def test_pool_size_splits_the_cores_between_workers(monkeypatch):
    monkeypatch.delenv("SHADOW_WHISPER_WORKERS", raising=False)
    monkeypatch.delenv("SHADOW_WHISPER_THREADS", raising=False)
    assert transcribe.pool_size(8, 16000) == (4, 2)
    assert transcribe.pool_size(4, 16000) == (2, 2)
    assert transcribe.pool_size(1, 16000) == (1, 1)


def test_env_overrides_workers_and_threads(monkeypatch):
    monkeypatch.setenv("SHADOW_WHISPER_WORKERS", "3")
    monkeypatch.delenv("SHADOW_WHISPER_THREADS", raising=False)
    assert transcribe.pool_size(8, 16000) == (3, 2)
    monkeypatch.setenv("SHADOW_WHISPER_THREADS", "4")
    assert transcribe.pool_size(8, 16000) == (3, 4)


@pytest.mark.parametrize("bad", ["0", "-2", "two", " "])
def test_a_bad_env_value_falls_back_to_the_default(monkeypatch, bad):
    monkeypatch.setenv("SHADOW_WHISPER_WORKERS", bad)
    monkeypatch.setenv("SHADOW_WHISPER_THREADS", bad)
    assert transcribe.pool_size(8, 16000) == (4, 2)


def test_model_is_built_with_the_pool_size(monkeypatch):
    seen = {}

    class FakeWhisper:
        def __init__(self, size, **kwargs):
            seen.update(kwargs, size=size)

    import faster_whisper

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisper)
    monkeypatch.setattr(transcribe, "_MODELS", {})
    monkeypatch.setattr(transcribe, "WHISPER_WORKERS", 3)
    monkeypatch.setattr(transcribe, "WHISPER_THREADS", 2)
    transcribe._get_model()
    assert seen["num_workers"] == 3 and seen["cpu_threads"] == 2


# ---- queue guard ----

def _queue(monkeypatch, workers, running, waiting, service_s, max_wait=45.0):
    monkeypatch.setattr(transcribe, "WHISPER_WORKERS", workers)
    monkeypatch.setattr(transcribe, "_RUNNING", running)
    monkeypatch.setattr(transcribe, "_WAITING", waiting)
    monkeypatch.setattr(transcribe, "_SERVICE_S", service_s)
    monkeypatch.setattr(transcribe, "MAX_WAIT_S", max_wait)


def test_no_wait_while_a_worker_is_free(monkeypatch):
    _queue(monkeypatch, 4, 3, 0, 60.0)
    assert transcribe.expected_wait_s() == 0 and transcribe.busy() is False


def test_busy_is_about_time_not_depth(monkeypatch):
    # 12 in line at 3 s a call: (12 + 1) / 4 x 3 = 9.75 s, so the take waits.
    # The old count guard (3 per worker) skipped exactly this case.
    _queue(monkeypatch, 4, 4, 12, 3.0)
    assert transcribe.expected_wait_s() == pytest.approx(9.75)
    assert transcribe.busy() is False
    # The same line at 15 s a call is ~49 s: skip the content check.
    _queue(monkeypatch, 4, 4, 12, 15.0)
    assert transcribe.busy() is True


def test_guard_off_at_zero(monkeypatch):
    _queue(monkeypatch, 1, 1, 999, 20.0, max_wait=0)
    assert transcribe.busy() is False


class _BlockingModel:
    """Holds every transcription until released, so the test can count the
    calls in line."""

    def __init__(self):
        self.release = threading.Event()
        self.started = threading.Semaphore(0)

    def transcribe(self, *a, **k):
        self.started.release()
        self.release.wait(5)
        return iter([]), type("Info", (), {"language": "ja"})()


def test_the_gate_counts_waiting_and_running_calls(monkeypatch, tmp_path):
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    model = _BlockingModel()
    monkeypatch.setattr(transcribe, "_get_model", lambda *a: model)
    monkeypatch.setattr(transcribe, "_GATE", threading.BoundedSemaphore(2))
    monkeypatch.setattr(transcribe, "WHISPER_WORKERS", 2)
    monkeypatch.setattr(transcribe, "_RUNNING", 0)
    monkeypatch.setattr(transcribe, "_WAITING", 0)
    threads = [threading.Thread(target=transcribe.transcribe, args=(audio,)) for _ in range(5)]
    for t in threads:
        t.start()
    for _ in range(2):
        assert model.started.acquire(timeout=5)
    deadline = time.monotonic() + 5
    while transcribe._WAITING < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert (transcribe._RUNNING, transcribe._WAITING) == (2, 3)
    assert transcribe.expected_wait_s() > 0
    model.release.set()
    for t in threads:
        t.join(5)
    assert transcribe.inflight() == 0


def test_the_hold_time_feeds_the_average_capped(monkeypatch, tmp_path):
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    clock = iter([0.0, 100.0] + [100.0] * 20)
    model = _BlockingModel()
    model.release.set()
    monkeypatch.setattr(transcribe, "_get_model", lambda *a: model)
    monkeypatch.setattr(transcribe, "_SERVICE_S", 4.0)
    monkeypatch.setattr(transcribe.time, "monotonic", lambda: next(clock))
    with transcribe._worker_slot():
        pass
    # A 100 s hold counts as 20 s: 4 + 0.2 x (20 - 4).
    assert transcribe._SERVICE_S == pytest.approx(7.2)


def test_the_gate_lets_go_after_a_crash(monkeypatch, tmp_path):
    class Broken:
        def transcribe(self, *a, **k):
            raise RuntimeError("model")

    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(transcribe, "_get_model", lambda *a: Broken())
    monkeypatch.setattr(transcribe, "_GATE", threading.BoundedSemaphore(1))
    monkeypatch.setattr(transcribe, "_RUNNING", 0)
    monkeypatch.setattr(transcribe, "_WAITING", 0)
    assert transcribe.transcribe(audio)["ok"] is False
    assert transcribe.transcribe(audio)["ok"] is False  # would hang if the slot leaked
    assert transcribe.inflight() == 0


def test_a_busy_queue_scores_the_take_on_timing_and_pitch(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise AssertionError("whisper ran while the queue was full")

    monkeypatch.setattr(transcribe, "transcribe", boom)
    monkeypatch.setattr(transcribe, "busy", lambda: True)
    out = takes_r._bl51_total({"words": ["ok", "ok"], "note": ""},
                              {"note": "", "moras": [{"nucleus": "hit"}]},
                              tmp_path / "t.wav", LINE, "ja")
    assert out["parts"] == {"content": None, "timing": 100, "pitch": 100}
    assert out["total"] == 100 and out["contentSkipped"] == "busy"


def test_a_quiet_queue_still_runs_whisper(monkeypatch, tmp_path):
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: {"ok": True, "text": LINE})
    monkeypatch.setattr(transcribe, "busy", lambda: False)
    out = takes_r._bl51_total({"words": ["ok", "ok"], "note": ""},
                              {"note": "", "moras": [{"nucleus": "hit"}]},
                              tmp_path / "t.wav", LINE, "ja")
    assert out["parts"]["content"] == 100 and "contentSkipped" not in out


# ---- asyncio thread pool ----

def test_thread_pool_is_bigger_than_pythons_default(monkeypatch):
    monkeypatch.delenv("SHADOW_THREADS", raising=False)
    assert main._thread_pool_size(8) == 32
    assert main._thread_pool_size(16) == 64
    monkeypatch.setenv("SHADOW_THREADS", "48")
    assert main._thread_pool_size(8) == 48
    monkeypatch.setenv("SHADOW_THREADS", "zero")
    assert main._thread_pool_size(8) == 32

"""Launch capacity: the whisper pool size (env first, then cores and RAM),
the queue guard that scores a take without whisper when the line is long,
and the asyncio thread pool size. No whisper model is loaded."""

import threading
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
    (8, 3500, 1),    # little RAM over the reserve: one worker
    (8, 3600, 2),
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

def test_busy_trips_at_queue_per_worker(monkeypatch):
    monkeypatch.setattr(transcribe, "WHISPER_WORKERS", 2)
    monkeypatch.setattr(transcribe, "QUEUE_PER_WORKER", 3)
    monkeypatch.setattr(transcribe, "_INFLIGHT", 5)
    assert transcribe.busy() is False
    monkeypatch.setattr(transcribe, "_INFLIGHT", 6)
    assert transcribe.busy() is True


def test_guard_off_at_zero(monkeypatch):
    monkeypatch.setattr(transcribe, "QUEUE_PER_WORKER", 0)
    monkeypatch.setattr(transcribe, "_INFLIGHT", 999)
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


def test_inflight_counts_running_calls_and_drops_back(monkeypatch, tmp_path):
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    model = _BlockingModel()
    monkeypatch.setattr(transcribe, "_get_model", lambda *a: model)
    monkeypatch.setattr(transcribe, "_INFLIGHT", 0)
    threads = [threading.Thread(target=transcribe.transcribe, args=(audio,)) for _ in range(3)]
    for t in threads:
        t.start()
    for _ in threads:
        assert model.started.acquire(timeout=5)
    assert transcribe.inflight() == 3
    model.release.set()
    for t in threads:
        t.join(5)
    assert transcribe.inflight() == 0


def test_inflight_drops_back_after_a_crash_or_missing_file(monkeypatch, tmp_path):
    class Broken:
        def transcribe(self, *a, **k):
            raise RuntimeError("model")

    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(transcribe, "_get_model", lambda *a: Broken())
    monkeypatch.setattr(transcribe, "_INFLIGHT", 0)
    assert transcribe.transcribe(audio)["ok"] is False
    assert transcribe.transcribe(tmp_path / "missing.wav")["ok"] is False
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

"""An unclear recording is `not_understood`: caught before the LLM, never
charged, and never a dead card on Home."""

import asyncio
import uuid

import pytest

import config
import main
import llm
import store
import transcribe
from routers import islands as islands_r
from services import build
import dependencies

AUTH = f"Bearer {config.SHADOW_TOKEN}"


@pytest.fixture(autouse=True)
def _init_db(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    store.init()


def _voice_island():
    dev = f"user_{uuid.uuid4().hex}"
    island_id = store.create_island("simple", 3, language="ja", native="en",
                                    source="voice", device=dev)
    wav = store.AUDIO_DIR / island_id / "source.wav"
    wav.parent.mkdir(parents=True, exist_ok=True)
    wav.write_bytes(b"RIFF")
    return dev, island_id, wav


def _run_charged(dev, island_id, wav):
    slot = dependencies._take_build_slot(dev, "create", "create")
    job = dependencies._refunding(build._build_island, island_id, dev, slot)
    asyncio.run(job(island_id, wav, "simple", 3, 8))


@pytest.mark.parametrize("result", [
    {"ok": True, "text": "", "language": "ja"},
    {"ok": True, "text": " 。", "language": "ja"},
    {"ok": True, "text": "uh huh yes", "language": "en", "no_speech_prob": 0.95, "avg_logprob": -1.4},
    {"ok": True, "text": "uh huh yes", "language": "en", "no_speech_prob": 0.1, "avg_logprob": -2.2},
])
def test_unclear_transcript_is_not_understood_and_free(monkeypatch, result):
    monkeypatch.setattr(main.transcribe, "transcribe", lambda *a, **k: result)
    monkeypatch.setattr(main.generate, "generate_lines",
                        lambda *a, **k: pytest.fail("the LLM ran on an unclear take"))
    dev, island_id, wav = _voice_island()
    _run_charged(dev, island_id, wav)
    island = store.get_island(island_id)
    assert island["status"] == "failed" and island["error_code"] == "not_understood"
    assert store.count_builds_today(dev, "create") == 1  # user fault: energy back, slot kept


@pytest.mark.parametrize("reply,code", [
    (None, "generation_failed"),
    ({"lines": []}, "generation_failed"),
    ({"unclear": True, "lines": []}, "not_understood"),
])
def test_generation_failure_and_unclear_speech_are_distinct(monkeypatch, reply, code):
    monkeypatch.setattr(main.transcribe, "transcribe",
                        lambda *a, **k: {"ok": True, "text": "きのう公園へ行きました", "language": "ja",
                                         "no_speech_prob": 0.01, "avg_logprob": -0.2})
    monkeypatch.setattr(llm, "complete", lambda *a, **k: reply)
    dev, island_id, wav = _voice_island()
    _run_charged(dev, island_id, wav)
    island = store.get_island(island_id)
    assert island["error_code"] == code
    assert island["transcript"] == "きのう公園へ行きました"
    assert wav.is_file()
    assert store.count_builds_today(dev, "create") == (1 if code == "not_understood" else 0)


def test_clear_speech_passes_the_check():
    assert not transcribe.is_unclear({"text": "はい", "no_speech_prob": 0.02, "avg_logprob": -0.3})


def test_dead_failed_island_is_hidden_from_home():
    dev, island_id, _ = _voice_island()
    store.set_failed(island_id, "x", "not_understood")
    listed = islands_r.list_islands(authorization=AUTH, device="", x_shadow_device=dev)
    assert island_id not in [r["id"] for r in listed]

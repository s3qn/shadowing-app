"""The first-run starter island: seeding, the gift, and the lenient take."""

import asyncio
import io
import uuid

import pytest
from fastapi import UploadFile

import main
import progression
import starter
import store

AUTH = f"Bearer {main.SHADOW_TOKEN}"


def _dev() -> str:
    return f"user_{uuid.uuid4().hex}"


def test_seed_is_ready_with_three_lines_and_wavs():
    store.init()
    island_id = starter.seed(_dev(), "ja", "en", 1)
    island = store.get_island(island_id)
    assert island["status"] == "ready" and island["source"] == "starter"
    assert island["title"] == "First steps"
    assert [l["ja"] for l in island["lines"]] == ["こんにちは", "ありがとう", "また明日"]
    assert [l["en"] for l in island["lines"]] == ["Hello", "Thank you", "See you tomorrow"]
    for i in range(3):
        assert store.line_audio_path(island_id, i).stat().st_size > 1000


def test_seed_uses_the_native_gloss_and_title():
    store.init()
    island = store.get_island(starter.seed(_dev(), "es", "he", 1))
    assert island["title"] == "צעדים ראשונים"
    assert island["lines"][0]["en"] == "שלום"


def test_seed_is_idempotent_per_device_and_split_by_set():
    store.init()
    a, b = _dev(), _dev()
    first = starter.seed(a, "en", "he", 1)
    assert starter.seed(a, "en", "he", 1) == first
    assert starter.seed(b, "en", "he", 1) != first
    assert starter.seed(a, "en", "he", 2) != first


@pytest.mark.parametrize("lang", ["ja", "en", "es"])
@pytest.mark.parametrize("set_no", [1, 2])
def test_every_template_is_complete(lang, set_no):
    store.init()
    island = store.get_island(starter.seed(_dev(), lang, "en", set_no))
    assert len(island["lines"]) == 3 and all(l["words"] for l in island["lines"])


def test_finish_grants_and_equips_once():
    owner = _dev()
    snap = progression.grant_starter(owner)
    assert "face.blush_pink" in snap["owned"]
    assert snap["equipped"]["face"] == "face.blush_pink"
    other = next(i["id"] for i in progression._CATALOG["items"]
                 if i["slot"] == "face" and i["id"] != "face.blush_pink")
    with progression.connect() as conn:
        conn.execute("INSERT INTO owned (owner, item_id, bought_at) VALUES (?, ?, 'x')", (owner, other))
    progression.equip(owner, "face", other)
    snap = progression.grant_starter(owner)
    assert snap["equipped"]["face"] == other


def test_upload_on_a_starter_island_is_lenient(monkeypatch, tmp_path):
    owner = _dev()
    seen = {}
    island = {"id": "isl", "device": owner, "language": "ja", "source": "starter",
              "lines": [{"idx": 0}]}

    async def fake_audio(*a, **k):
        return tmp_path / "ref.wav"

    def fake_clean(*a, **k):
        seen["args"] = a
        return {"score": {"words": ["ok"]}}

    monkeypatch.setattr(main, "_own_island", lambda island_id, device: island)
    monkeypatch.setattr(main, "_load_take_profile", lambda aec, device: None)
    monkeypatch.setattr(main, "_take_use_slot", lambda device, kind: None)
    monkeypatch.setattr(main, "_resolve_line_audio", fake_audio)
    monkeypatch.setattr(main, "_run_clean", fake_clean)

    def upload():
        asyncio.run(main.upload_take(
            island_id="isl", idx=0, speed=1.0, calibrate="0", start=-1, end=-1, lag=0,
            line_start=-1, take=UploadFile(file=io.BytesIO(b"RIFF"), filename="t.wav"),
            authorization=AUTH, x_shadow_device=owner))

    store.init()
    upload()
    assert seen["args"][-1] is True
    island["source"] = "voice"
    upload()
    assert seen["args"][-1] is False

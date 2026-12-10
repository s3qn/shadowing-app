"""A build that fails on the user's own input gets its energy back but keeps
its slot; a server-side failure refunds both."""

import asyncio
import uuid

import pytest

import dependencies
import energy
import guardrails
import schedule
import store


@pytest.fixture(autouse=True)
def _setup(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "islands.db")
    store.init()
    schedule.init()
    monkeypatch.setenv("SHADOW_ADMIN_FILE", str(tmp_path / "admin.json"))
    guardrails._cache.update(path=None, mtime=None, values={})
    monkeypatch.setattr(dependencies, "DAILY_CREATES", 50)
    monkeypatch.setattr(energy, "ON", True)
    monkeypatch.setattr(energy, "DAILY_UNITS", 1000)
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 100000)
    monkeypatch.setattr(guardrails, "USER_AI_BUILDS", 50)
    monkeypatch.setattr(guardrails, "GLOBAL_AI_BUILDS", 1000)


def _run(job, say=False):
    dev = f"user_{uuid.uuid4().hex}"
    slot = (
        dependencies._take_say_slot(dev) if say
        else dependencies._take_build_slot(dev, "create", "create")
    )
    iid = store.create_island("simple", 3, device=dev)
    try:
        asyncio.run(dependencies._refunding(job, iid, dev, slot)(iid))
    except RuntimeError:
        pass
    return dev


def _fails(code):
    async def job(iid):
        store.set_failed(iid, "x", code)
    return job


@pytest.mark.parametrize("code", ["not_understood", "audio_undecodable", "no_line_cut"])
def test_user_fault_returns_energy_and_keeps_the_slot(code):
    dev = _run(_fails(code))
    assert energy.status(dev, False)["daily_left"] == 1000
    assert store.count_builds_today(dev, "create") == 1


@pytest.mark.parametrize("code", ["generation_failed", "voice_no_audio", ""])
def test_server_fault_returns_both(code):
    dev = _run(_fails(code))
    assert energy.status(dev, False)["daily_left"] == 1000
    assert store.count_builds_today(dev, "create") == 0


def test_an_exception_returns_both():
    async def crashes(iid):
        store.set_failed(iid, "boom")
        raise RuntimeError("boom")

    dev = _run(crashes)
    assert energy.status(dev, False)["daily_left"] == 1000
    assert store.count_builds_today(dev, "create") == 0


def test_a_build_with_lines_is_not_refunded():
    async def ready(iid):
        store.add_line(iid, 0, {"ja": "猫", "kana": "ねこ", "romaji": "", "en": "cat"}, 1.0, [], [])
        store.set_ready(iid, "t")

    dev = _run(ready)
    assert energy.status(dev, False)["daily_left"] < 1000
    assert store.count_builds_today(dev, "create") == 1


def test_say_user_fault_keeps_the_slot():
    dev = _run(_fails("not_understood"), say=True)
    assert store.count_builds_today(dev, "say") == 1

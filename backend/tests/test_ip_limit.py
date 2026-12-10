"""Per-IP limiter: IP resolution, the sliding window, build slots, welcome grants."""

import uuid

import pytest
from fastapi import HTTPException

import config
import dependencies
import energy
import feedback
import guardrails
import ratelimit
import schedule
import store

OWNER = "00000000-0000-4000-8000-00000000000f"


@pytest.fixture(autouse=True)
def _setup(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "islands.db")
    store.init()
    schedule.init()
    monkeypatch.setenv("SHADOW_ADMIN_FILE", str(tmp_path / "admin.json"))
    guardrails._cache.update(path=None, mtime=None, values={})
    ratelimit._hits.clear()
    monkeypatch.setattr(dependencies, "OWNER_DEVICE", OWNER)
    monkeypatch.setattr(dependencies, "OWNER_ALIASES", frozenset())
    monkeypatch.setattr(dependencies, "DAILY_CREATES", 1000)
    monkeypatch.setattr(config, "DAILY_SAYS", 1000)
    monkeypatch.setattr(energy, "ON", False)
    monkeypatch.setattr(guardrails, "USER_AI_BUILDS", 1000)
    monkeypatch.setattr(guardrails, "GLOBAL_AI_BUILDS", 10000)
    token = ratelimit.client_ip.set("")
    yield
    ratelimit.client_ip.reset(token)


def _scope(peer, headers):
    return {"client": (peer, 1234), "headers": [(k.encode(), v.encode()) for k, v in headers.items()]}


def test_cf_header_is_trusted_only_from_the_local_peer():
    h = {"cf-connecting-ip": "203.0.113.5"}
    assert ratelimit.resolve_ip(_scope("127.0.0.1", h)) == "203.0.113.5"
    assert ratelimit.resolve_ip(_scope("198.51.100.9", h)) == "198.51.100.9"


def test_forwarded_for_is_ignored_and_garbage_falls_back():
    assert ratelimit.resolve_ip(_scope("127.0.0.1", {"x-forwarded-for": "1.2.3.4"})) == ""
    assert ratelimit.resolve_ip(_scope("127.0.0.1", {"cf-connecting-ip": "nope"})) == ""


def test_ipv6_keys_by_64_and_mapped_ipv4_unwraps():
    a = ratelimit.resolve_ip(_scope("127.0.0.1", {"cf-connecting-ip": "2001:db8:1:2:aaaa::1"}))
    b = ratelimit.resolve_ip(_scope("127.0.0.1", {"cf-connecting-ip": "2001:db8:1:2:bbbb::9"}))
    assert a == b == "2001:db8:1:2::"
    assert ratelimit.resolve_ip(_scope("127.0.0.1", {"cf-connecting-ip": "::ffff:203.0.113.5"})) == "203.0.113.5"
    assert ratelimit.resolve_ip(_scope("::ffff:198.51.100.9", {})) == "198.51.100.9"


def test_give_back_frees_one_hit():
    ratelimit.check("g", "k", 1, 60)
    ratelimit.give_back("g", "k")
    ratelimit.check("g", "k", 1, 60)


def test_window_limits_then_frees(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "time", lambda: now[0])
    for _ in range(3):
        ratelimit.check("t", "k", 3, 60)
    with pytest.raises(HTTPException) as e:
        ratelimit.check("t", "k", 3, 60)
    assert e.value.status_code == 429 and e.value.detail == {"code": "ip_limit"}
    ratelimit.check("t", "other", 3, 60)
    now[0] += 61
    ratelimit.check("t", "k", 3, 60)


def test_build_slot_429_at_the_31st_build_from_one_ip():
    ratelimit.client_ip.set("203.0.113.5")
    for _ in range(30):
        dependencies._take_build_slot(f"user_{uuid.uuid4().hex}", "create")
    with pytest.raises(HTTPException) as e:
        dependencies._take_build_slot(f"user_{uuid.uuid4().hex}", "create")
    assert e.value.status_code == 429 and e.value.detail["code"] == "ip_limit"
    with pytest.raises(HTTPException):
        dependencies._take_say_slot(f"user_{uuid.uuid4().hex}")
    dependencies._take_build_slot(OWNER, "create")  # owner exempt
    ratelimit.client_ip.set("203.0.113.6")
    dependencies._take_build_slot(f"user_{uuid.uuid4().hex}", "create")


def test_welcome_is_skipped_for_the_11th_new_principal_on_one_ip(monkeypatch):
    monkeypatch.setattr(energy, "ON", True)
    monkeypatch.setattr(energy, "WELCOME_GRANT", 50)
    ratelimit.client_ip.set("203.0.113.5")
    devs = [f"user_{uuid.uuid4().hex}" for _ in range(11)]
    for d in devs:
        energy.status(d, False)
        energy.status(d, False)  # a repeat call must not count again
    granted = [energy.status(d, False)["granted_left"] for d in devs]
    assert granted == [50] * 10 + [0]


def test_feedback_rate_check_still_429_at_21():
    for _ in range(feedback.RATE_LIMIT):
        feedback._rate_check("u")
    with pytest.raises(HTTPException) as e:
        feedback._rate_check("u")
    assert e.value.status_code == 429 and e.value.detail == "too many reports, try again later"

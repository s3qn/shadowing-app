"""v1.1 invites: the friend's claim and 50 energy, the practice-day count read
from the progression ledger, the 30 days of unlimited islands for the inviter,
the 5-a-day AI budget that still holds under unlimited, and the public
landing page."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import config
import dependencies
import energy
import main
import progression
import referral
import schedule
import store
import user_profile
from routers import account as account_r
from routers import referral as referral_r

AUTH = f"Bearer {config.SHADOW_TOKEN}"
OWNER = "00000000-0000-4000-8000-00000000000f"


@pytest.fixture(autouse=True)
def _init_db(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "islands.db")
    store.init()
    progression.init()
    schedule.init()
    user_profile.init()
    monkeypatch.setattr(energy, "ON", True)
    monkeypatch.setattr(energy, "DAILY_UNITS", 7)
    monkeypatch.setattr(energy, "WELCOME_GRANT", 0)
    monkeypatch.setattr(energy, "PRICES", {"create": 5, "regenerate": 3, "import": 10})
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 1000)
    monkeypatch.setattr(dependencies, "OWNER_DEVICE", OWNER)
    monkeypatch.setattr(dependencies, "OWNER_ALIASES", frozenset())


def _user() -> str:
    return f"user_{uuid.uuid4().hex}"


def _inviter() -> tuple[str, str]:
    dev = _user()
    name = user_profile.set_username(dev, f"cat_{uuid.uuid4().hex[:8]}")
    return dev, name


def _day(offset: int) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=offset)).isoformat()


def _practise(dev: str, day: str, how: str = "ladder") -> None:
    """Seed one practice day straight into the ledger."""
    if how == "ladder":
        progression.award(dev, f"practiced:isl1:{day}", 1, 0)
    elif how == "review":
        progression.award(dev, f"review:{day}:sess", 1, 0)
    else:
        for i in range(how):
            progression.award(dev, f"take:isl1:{i}:{day}", 1, 0)


def _claim_on(friend: str, name: str, day_offset: int = 0) -> dict:
    out = referral.claim(friend, name)
    if day_offset:
        at = (datetime.now(timezone.utc) + timedelta(days=day_offset)).isoformat(timespec="seconds")
        with store.connect() as conn:
            conn.execute("UPDATE referrals SET claimed_at=? WHERE friend=?", (at, friend))
    return out


# --- practice days ---

def test_a_day_counts_from_a_ladder_a_review_or_ten_takes():
    dev = _user()
    _practise(dev, _day(-3), "ladder")
    _practise(dev, _day(-2), "review")
    _practise(dev, _day(-1), 10)
    _practise(dev, _day(0), 9)  # nine takes is not a day
    assert referral.practice_days(dev, _day(-5)) == [_day(-3), _day(-2), _day(-1)]


def test_repeat_takes_count_toward_the_ten():
    dev = _user()
    day = _day(0)
    for i in range(6):
        progression.award(dev, f"take:isl1:{i}:{day}", 1, 0)
    for n in range(4):
        progression.award(dev, f"rep:isl1:0:{day}:{n}", 1, 0)
    assert referral.practice_days(dev, day) == [day]


def test_days_before_the_claim_do_not_count():
    dev = _user()
    _practise(dev, _day(-2))
    _practise(dev, _day(0))
    assert referral.practice_days(dev, _day(-1)) == [_day(0)]


# --- the claim ---

def test_the_friend_gets_fifty_energy_once():
    _, name = _inviter()
    friend = _user()
    out = referral.claim(friend, name.upper())
    assert out["invited_by"] == name
    assert energy.status(friend, False)["granted_left"] == referral.FRIEND_GRANT
    referral.claim(friend, name)  # same invite again: no second grant
    assert energy.status(friend, False)["granted_left"] == referral.FRIEND_GRANT


@pytest.mark.parametrize("bad, code, status", [
    ("x", "invite_invalid", 400),
    ("nobody_here", "invite_not_found", 404),
])
def test_a_bad_name_is_refused(bad, code, status):
    with pytest.raises(HTTPException) as e:
        referral.claim(_user(), bad)
    assert (e.value.status_code, e.value.detail["code"]) == (status, code)


def test_you_cannot_invite_yourself():
    dev, name = _inviter()
    with pytest.raises(HTTPException) as e:
        referral.claim(dev, name)
    assert e.value.detail["code"] == "invite_self"


def test_a_second_inviter_is_refused():
    _, a = _inviter()
    _, b = _inviter()
    friend = _user()
    referral.claim(friend, a)
    with pytest.raises(HTTPException) as e:
        referral.claim(friend, b)
    assert e.value.detail["code"] == "invite_used"


def test_an_old_user_is_not_a_new_friend():
    _, name = _inviter()
    friend = _user()
    progression.award(friend, f"day:{_day(-30)}", 1, 0)
    with pytest.raises(HTTPException) as e:
        referral.claim(friend, name)
    assert e.value.detail["code"] == "invite_not_new"
    assert energy.status(friend, False)["granted_left"] == 0


# --- the reward ---

def test_three_practice_days_give_the_inviter_thirty_days_unlimited():
    inviter, name = _inviter()
    friend = _user()
    _claim_on(friend, name, -3)
    _practise(friend, _day(-3))
    _practise(friend, _day(-2))
    st = referral.status(inviter)
    assert st["invites"] == [{"name": None, "days": 2, "done": False}]
    assert st["unlimited_until"] is None
    _practise(friend, _day(0), 10)
    st = referral.status(inviter)
    assert st["invites"][0] == {"name": None, "days": 3, "done": True}
    until = datetime.fromisoformat(st["unlimited_until"])
    assert timedelta(days=29, hours=23) < until - datetime.now(timezone.utc) <= timedelta(days=30)


def test_three_days_on_one_day_do_not_count():
    inviter, name = _inviter()
    friend = _user()
    _claim_on(friend, name)
    _practise(friend, _day(0), "ladder")
    _practise(friend, _day(0), "review")
    _practise(friend, _day(0), 30)
    assert referral.status(inviter)["unlimited_until"] is None


def test_a_second_friend_extends_the_window():
    inviter, name = _inviter()
    for _ in range(2):
        friend = _user()
        _claim_on(friend, name, -2)
        for d in (-2, -1, 0):
            _practise(friend, _day(d))
    referral.settle(inviter)
    until = datetime.fromisoformat(referral.unlimited_until(inviter))
    assert until - datetime.now(timezone.utc) > timedelta(days=59)


def test_unlimited_skips_the_charge_and_the_status_says_so():
    inviter, name = _inviter()
    friend = _user()
    _claim_on(friend, name, -2)
    for d in (-2, -1, 0):
        _practise(friend, _day(d))
    for _ in range(5):  # 25 units on a 7 unit meter with no grant
        assert energy.charge(inviter, "create", False) is None
    st = energy.status(inviter, False)
    assert st["unlimited_until"] is not None
    assert st["daily_left"] == 7


def test_unlimited_still_stops_at_five_builds_a_day():
    inviter, name = _inviter()
    friend = _user()
    _claim_on(friend, name, -2)
    for d in (-2, -1, 0):
        _practise(friend, _day(d))
    for _ in range(5):
        dependencies._take_build_slot(inviter, "create", "create")
    with pytest.raises(HTTPException) as e:
        dependencies._take_build_slot(inviter, "create", "create")
    assert e.value.status_code == 429
    assert e.value.detail["code"] in ("daily_budget", "daily_limit")


def test_an_expired_window_charges_again():
    inviter, _ = _inviter()
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
    with store.connect() as conn:
        conn.execute("INSERT INTO energy_unlimited (device, until) VALUES (?, ?)", (inviter, past))
    assert referral.unlimited_until(inviter) is None
    assert energy.charge(inviter, "create", False) is not None


def test_rewards_stop_at_the_cap(monkeypatch):
    monkeypatch.setattr(referral, "MAX_REWARDS", 1)
    inviter, name = _inviter()
    for _ in range(2):
        friend = _user()
        _claim_on(friend, name, -2)
        for d in (-2, -1, 0):
            _practise(friend, _day(d))
    referral.settle(inviter)
    until = datetime.fromisoformat(referral.unlimited_until(inviter))
    assert until - datetime.now(timezone.utc) <= timedelta(days=30)


def test_deleting_an_account_clears_its_rows(monkeypatch):
    inviter, name = _inviter()
    friend = _user()
    referral.claim(friend, name)
    referral.delete_owner_rows(friend)
    assert referral.status(inviter)["invites"] == []
    assert "referral" in account_r._erase_owner.__code__.co_names


# --- routes ---

def test_the_routes_answer_both_sides():
    inviter, name = _inviter()
    friend = _user()
    out = asyncio.run(referral_r.referral_claim(name=name, authorization=AUTH, x_shadow_device=friend))
    assert out["invited_by"] == name and out["friend_grant"] == 50
    mine = asyncio.run(referral_r.referral_get(authorization=AUTH, x_shadow_device=inviter))
    assert mine["username"] == name
    assert mine["days_needed"] == 3 and mine["unlimited_days"] == 30
    assert len(mine["invites"]) == 1


def test_the_landing_page_is_public_and_names_the_inviter():
    _, name = _inviter()
    client = TestClient(main.app)
    resp = client.get(f"/shadow/i/{name}?l=ja")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.text
    assert f"{name} invited you" in body
    assert "shadow Japanese." in body
    assert f"echotail://i/{name}" in body
    assert "data:image/png;base64," in body
    assert "<script" not in body
    assert "\u2014" not in body


def test_the_landing_page_404s_an_unknown_name():
    client = TestClient(main.app)
    assert client.get("/shadow/i/nobody_at_all").status_code == 404
    assert client.get("/shadow/i/bad-name").status_code in (401, 404)


def test_an_unknown_language_drops_out_of_the_headline():
    _, name = _inviter()
    body = referral.landing_html(name, "<script>")
    assert "shadow a new language." in body
    assert "<script>" not in body

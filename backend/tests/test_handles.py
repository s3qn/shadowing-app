"""Handle denylist, reserved names and the rename cooldown."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

import user_profile as up

A = "user_aaaaaaaa-1111"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("SHADOW_USERNAME_COOLDOWN_DAYS", raising=False)
    with up.connect() as c:
        c.execute("DELETE FROM profiles")
        c.execute("UPDATE serial_counter SET next=1")
    yield


@pytest.mark.parametrize(
    "name",
    ["fuck", "f_u_c_k", "n1gger", "fuuuck", "xxfuckxx", "sh1t", "echotail",
     "echo_tail", "sean", "owner", "adm1n", "admin_", "support1", "kageneko_",
     "admin123", "kageneko_team", "Echo", "nazi", "kike", "dyke", "chink",
     "team", "apple", "help"],
)
def test_rejected(name):
    assert up.normalize(name) is None


@pytest.mark.parametrize(
    "name",
    ["seanfan", "hello_world", "class", "assist", "therapist", "analysis",
     "nigeria", "scunthorpe", "cat_one", "sean1995", "sean_", "team2", "apple7",
     "help_me", "nazir", "nazia", "nazim", "dyker", "chinko"],
)
def test_accepted(name):
    assert up.normalize(name) == name.lower()


def test_first_set_free_and_same_name_is_no_change():
    assert up.set_username(A, "first_name") == "first_name"
    assert up.set_username(A, "first_name") == "first_name"


def test_cooldown_blocks_then_allows():
    up.set_username(A, "first_name")
    with pytest.raises(up.UsernameCooldown) as e:
        up.set_username(A, "second_name")
    assert e.value.retry_after_days == 7
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    with up.connect() as c:
        c.execute("UPDATE profiles SET updated_at=? WHERE owner=?", (old, A))
    assert up.set_username(A, "second_name") == "second_name"


def test_env_zero_disables(monkeypatch):
    monkeypatch.setenv("SHADOW_USERNAME_COOLDOWN_DAYS", "0")
    up.set_username(A, "first_name")
    assert up.set_username(A, "second_name") == "second_name"


def test_route_returns_429_body(monkeypatch):
    from routers import progress as progress_r
    import dependencies
    import asyncio

    up.set_username(A, "first_name")
    monkeypatch.setattr(dependencies, "require_token", lambda a: None)
    monkeypatch.setattr(progress_r, "_require_user", lambda d: A)
    with pytest.raises(HTTPException) as e:
        asyncio.run(progress_r.username_set("second_name", None, "dev"))
    assert e.value.status_code == 429
    assert e.value.detail["code"] == "username_cooldown"

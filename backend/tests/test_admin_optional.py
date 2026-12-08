"""SHADOW_ADMIN_DEVICE_OPTIONAL: a listed admin needs no phone key in dev, and
the flag is ignored when SHADOW_ENV is prod."""

import pytest
from fastapi.testclient import TestClient

import accounts
import access
import beta
import config
import dependencies
import main
import middleware
import store

from test_accounts import _token, key  # noqa: F401  (key is a fixture)

SUB = "11111111-2222-4333-8444-555555555566"
PRINCIPAL = accounts.principal(SUB)
AUTH = {"Authorization": f"Bearer {config.SHADOW_TOKEN}"}
LIST = "/shadow/admin/beta"

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(middleware, "REQUIRE_SIGNIN", True)
    monkeypatch.setattr(access, "ADMIN_USERS", frozenset({PRINCIPAL}))
    monkeypatch.setattr(dependencies, "OWNER_DEVICE", "")
    monkeypatch.setattr(dependencies, "OWNER_ALIASES", frozenset())
    monkeypatch.delenv("SHADOW_ADMIN_DEVICE_OPTIONAL", raising=False)
    monkeypatch.delenv("SHADOW_ENV", raising=False)
    store.init()
    beta.init()
    yield
    beta.delete_owner(PRINCIPAL)


def _get(key):
    return client.get(LIST, headers={**AUTH, "X-Shadow-User": _token(key, SUB)})


def test_without_flag_proof_is_required(key):
    r = _get(key)
    assert r.status_code == 403 and r.json() == {"detail": {"code": "admin_device"}}


def test_flag_in_dev_admin_needs_no_proof(key, monkeypatch):
    monkeypatch.setenv("SHADOW_ADMIN_DEVICE_OPTIONAL", "1")
    r = _get(key)
    assert r.status_code == 200 and r.json()["device_required"] is False


def test_flag_in_prod_is_ignored(key, monkeypatch):
    monkeypatch.setenv("SHADOW_ADMIN_DEVICE_OPTIONAL", "1")
    monkeypatch.setenv("SHADOW_ENV", "prod")
    r = _get(key)
    assert r.status_code == 403 and r.json() == {"detail": {"code": "admin_device"}}


def test_flag_still_needs_the_admin_list(key, monkeypatch):
    monkeypatch.setenv("SHADOW_ADMIN_DEVICE_OPTIONAL", "1")
    monkeypatch.setattr(access, "ADMIN_USERS", frozenset())
    assert _get(key).status_code == 403

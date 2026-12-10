"""/shadow/suggestions: five a device per hour."""

import asyncio

import pytest
from fastapi import BackgroundTasks, HTTPException

import config
import ratelimit
import store
import suggest

AUTH = f"Bearer {config.SHADOW_TOKEN}"


@pytest.fixture(autouse=True)
def _setup():
    store.init()
    ratelimit._hits.clear()


def _post(device):
    return asyncio.run(suggest.suggest_feature(
        suggest.SuggestBody(text="an idea"), BackgroundTasks(),
        authorization=AUTH, x_shadow_device=device,
    ))


def test_sixth_post_is_429_and_another_device_is_unaffected(monkeypatch):
    monkeypatch.setattr(suggest, "_relay_to_discord", lambda *a, **k: None)
    for _ in range(5):
        _post("dev-a")
    with pytest.raises(HTTPException) as e:
        _post("dev-a")
    assert e.value.status_code == 429
    _post("dev-b")

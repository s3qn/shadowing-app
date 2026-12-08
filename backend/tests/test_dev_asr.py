"""Recordings lab: log line, list, ranged audio, labels, prod 404."""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import access
import admin_devices
import dev_asr
import main

from test_admin_device import _Phone, _hdr, key, OTHER_SUB, PRINCIPAL  # noqa: F401

LIST = "/shadow/dev/asr"
client = TestClient(main.app)


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SHADOW_ENV", "dev")
    monkeypatch.setenv("SHADOW_ASR_LAB", "1")
    monkeypatch.setenv("SHADOW_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(access, "ADMIN_USERS", frozenset({PRINCIPAL}))
    admin_devices.init()
    yield tmp_path


@pytest.fixture
def lab_admin(key):
    phone = _Phone()
    assert client.post("/shadow/admin/device", json=phone.body(), headers=_hdr(key)).json() == {"status": "pending"}
    assert admin_devices.approve(phone.key_id)

    def send(method, path, *, headers=None, body=b"", params=None):
        proof = phone.proof(method, path.removeprefix("/shadow"), body=body)
        return client.request(method, path, headers={**_hdr(key, proof=proof), **(headers or {})},
                              content=body, params=params)

    return send


RESULT = {
    "text": "hello there", "language": "en", "avg_logprob": -0.4, "no_speech_prob": 0.1,
    "compression_ratio": 1.2, "duration": 2.0, "duration_after_vad": 1.5,
    "language_probability": 0.97, "word_probs": [0.9, 0.3],
    "words": [{"text": "hello"}, {"text": "there"}],
}


def _log(tmp_path, reason=None):
    wav = tmp_path / "audio" / "i1" / "source.wav"
    wav.parent.mkdir(parents=True, exist_ok=True)
    wav.write_bytes(bytes(range(100)))
    dev_asr.record("say", "i1", wav, RESULT, reason, "en")


def _first(lab_admin):
    return lab_admin("GET", LIST).json()["items"][0]


def test_record_writes_line(env):
    _log(env, "vad")
    row = json.loads((env / "asr-log.jsonl").read_text().splitlines()[0])
    assert row["path"] == "say" and row["decision"] == "rejected" and row["reason"] == "vad"
    assert row["words"][1] == {"text": "there", "p": 0.3}
    assert row["signals"]["avg_logprob"] == -0.4
    assert abs(row["word_prob_mean"] - 0.6) < 1e-9


def test_list_newest_first_and_limit(env, lab_admin):
    _log(env)
    _log(env, "empty")
    items = lab_admin("GET", LIST, params={"limit": 1}).json()["items"]
    assert len(items) == 1 and items[0]["reason"] == "empty"
    assert "audio" not in items[0]


def test_audio_range(env, lab_admin):
    _log(env)
    aid = _first(lab_admin)["id"]
    r = lab_admin("GET", f"{LIST}/{aid}/audio", headers={"Range": "bytes=10-19"})
    assert r.status_code == 206 and r.content == bytes(range(10, 20))
    assert lab_admin("GET", f"{LIST}/nope/audio").status_code == 404


def test_label_appends(env, lab_admin):
    _log(env)
    aid = _first(lab_admin)["id"]
    path = f"{LIST}/{aid}/label"
    headers = {"Content-Type": "application/json"}
    assert lab_admin("POST", path, headers=headers, body=b'{"label":"right"}').status_code == 200
    assert lab_admin("POST", path, headers=headers, body=b'{"label":"bad"}').status_code == 422
    rows = (env / "asr-labels.jsonl").read_text().splitlines()
    assert len(rows) == 1 and json.loads(rows[0])["label"] == "right"
    assert _first(lab_admin)["label"] == "right"


@pytest.mark.parametrize("role,code", [("learner", "not_admin"), ("admin_without_proof", "admin_device")])
def test_all_lab_endpoints_require_admin_proof(env, key, role, code):
    _log(env)
    row = json.loads((env / "asr-log.jsonl").read_text())
    path = f'{LIST}/{row["id"]}'
    headers = _hdr(key, sub=OTHER_SUB) if role == "learner" else _hdr(key)
    for result in (
        client.get(LIST, headers=headers),
        client.get(f"{path}/audio", headers=headers),
        client.post(f"{path}/label", headers=headers, json={"label": "right"}),
    ):
        assert result.status_code == 403
        assert result.json()["detail"]["code"] == code
    assert not (env / "asr-labels.jsonl").exists()


def test_dev_requires_opt_in(env, monkeypatch, lab_admin):
    monkeypatch.delenv("SHADOW_ASR_LAB")
    _log(env)
    assert not (env / "asr-log.jsonl").exists()
    assert lab_admin("GET", LIST).status_code == 404


def test_prod_404_and_no_write(env, monkeypatch):
    monkeypatch.setenv("SHADOW_ENV", "prod")
    _log(env)
    assert not (env / "asr-log.jsonl").exists()
    app = FastAPI()
    if dev_asr.enabled():
        app.include_router(dev_asr.router)
    prod = TestClient(app)
    assert prod.get(LIST).status_code == 404
    assert prod.get(f"{LIST}/x/audio").status_code == 404
    assert prod.post(f"{LIST}/x/label", json={"label": "right"}).status_code == 404


def test_main_mounts_only_in_dev():
    paths = {getattr(r, "path", "") for r in main.app.routes}
    assert (LIST in paths) == dev_asr.enabled()

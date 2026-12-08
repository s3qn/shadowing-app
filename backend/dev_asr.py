"""Recordings lab. Opt in on a dev server with SHADOW_ASR_LAB=1.
Signed-in admins can review transcriptions, play originals and label results.
"""

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import access
import accounts
import dependencies
from dev_review import enabled

log = logging.getLogger("shadow.dev_asr")
_lock = threading.Lock()

SIGNALS = (
    "avg_logprob", "no_speech_prob", "compression_ratio", "duration",
    "duration_after_vad", "language", "language_probability",
)


def lab_enabled() -> bool:
    return enabled() and os.getenv("SHADOW_ASR_LAB") == "1"


def _require_lab_admin(authorization: str | None = Header(None),
                       x_shadow_device: str = Header(""),
                       x_shadow_admin_key: str = Header("")) -> None:
    if not lab_enabled():
        raise HTTPException(404, "Recordings lab is disabled.")
    dependencies.require_token(authorization)
    principal = dependencies._require_device(x_shadow_device)
    if not accounts.is_user(principal):
        raise HTTPException(403, {"code": "not_admin"})
    access._require_admin(principal, x_shadow_admin_key)


router = APIRouter(dependencies=[Depends(_require_lab_admin)])


def _data_dir() -> Path:
    return Path(os.environ.get("SHADOW_DATA_DIR") or Path(__file__).parent / "data")


def _log_file() -> Path:
    return _data_dir() / "asr-log.jsonl"


def _labels_file() -> Path:
    return _data_dir() / "asr-labels.jsonl"


def _append(path: Path, row: dict) -> None:
    with _lock:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def record(path: str, island_id: str, audio_path: Path, result: dict,
           reason: str | None, lang: str = "") -> None:
    """Append one transcription to the log. Never raises, never writes in prod."""
    if not lab_enabled():
        return
    try:
        probs = [p for p in result.get("word_probs") or [] if isinstance(p, (int, float))]
        words = [w.get("text", "") for w in result.get("words") or []]
        row = {
            "id": uuid.uuid4().hex[:12],
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "path": path,
            "island_id": island_id,
            "audio": str(audio_path),
            "transcript": (result.get("text") or "").strip(),
            "words": [
                {"text": t, "p": probs[i] if i < len(probs) else None}
                for i, t in enumerate(words)
            ],
            "signals": {k: result.get(k) for k in SIGNALS},
            "word_prob_mean": sum(probs) / len(probs) if probs else None,
            "decision": "ok" if reason is None else "rejected",
            "reason": reason,
            "lang": lang or result.get("language") or "",
        }
        _append(_log_file(), row)
    except Exception:
        log.exception("asr log not written")


def _rows() -> list[dict]:
    f = _log_file()
    out: list[dict] = []
    if not f.exists():
        return out
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _labelled() -> dict[str, str]:
    f = _labels_file()
    out: dict[str, str] = {}
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            out[row.get("id")] = row.get("label")
    return out


@router.get("/shadow/dev/asr")
def list_asr(limit: int = 50):
    limit = max(1, min(limit, 200))
    labels = _labelled()
    rows = list(reversed(_rows()))[:limit]
    items = []
    for row in rows:
        row.pop("audio", None)
        items.append({**row, "label": labels.get(row["id"])})
    return {"items": items}


@router.get("/shadow/dev/asr/{asr_id}/audio")
def asr_audio(asr_id: str):
    row = next((r for r in _rows() if r.get("id") == asr_id), None)
    if row is None:
        raise HTTPException(404, "no such entry")
    path = Path(row.get("audio") or "")
    root = _data_dir().resolve()
    if not path.is_file() or root not in path.resolve().parents:
        raise HTTPException(404, "audio is gone")
    return FileResponse(path, media_type="audio/wav")


class LabelBody(BaseModel):
    label: Literal["right", "wrongly_rejected", "wrongly_accepted"]
    note: str | None = Field(default=None, max_length=500)


@router.post("/shadow/dev/asr/{asr_id}/label")
def label_asr(asr_id: str, body: LabelBody):
    row = next((r for r in _rows() if r.get("id") == asr_id), None)
    if row is None:
        raise HTTPException(404, "no such entry")
    _append(_labels_file(), {
        "id": asr_id,
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "label": body.label,
        "note": body.note,
        "decision": row.get("decision"),
        "reason": row.get("reason"),
        "signals": row.get("signals"),
        "word_prob_mean": row.get("word_prob_mean"),
        "lang": row.get("lang"),
    })
    return {"ok": True}

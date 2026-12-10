"""User journeys: which screens each install opens, in what order, and where
it stops. Our own analytics, instead of a third-party SDK.

The app sends small batches of events (a screen view, a first-run step, an
action, an error, a session start or end) to POST /shadow/journey. Nothing in
an event is content the learner typed or said: a screen is a route pattern
(`/island/[id]`, never the id), an error is a status, a code and a path.

The owner reads it all through the dashboard at /shadow/journey/dash, a
static page that asks for SHADOW_JOURNEY_KEY and calls the JSON routes below
with it. With no key set, every read route answers 404, so a server that never
configured the dashboard does not expose it.

Rows live in their own sqlite file (journey.db) beside the others, are kept
KEEP_DAYS, and go with the account on DELETE /shadow/account.
"""

import asyncio
import hmac
import json
import logging
import os
import re
import statistics
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

import dbconn
import dependencies

log = logging.getLogger("shadow.journey")

router = APIRouter()

DATA_DIR = Path(os.getenv("SHADOW_DATA_DIR", Path(__file__).parent / "data"))
DB_PATH = DATA_DIR / "journey.db"
STATIC = Path(__file__).parent / "static"
SCREENS_DIR = STATIC / "journey-screens"

KEEP_DAYS = 180
MAX_BATCH = 100
# Per install per UTC day. A normal day is a few hundred; this stops a loop
# or a hostile client from filling the disk.
DAILY_CAP = 3000
# Over the whole server per UTC day. Ingest works before sign-in, so a client
# that makes up a new install id per batch still cannot fill the disk.
SERVER_DAILY_CAP = 300_000
# An install with no event for this long has left; its last screen is where.
GONE_AFTER_S = 3 * 24 * 3600

KINDS = ("screen", "step", "action", "error", "session_start", "session_end")
NAME_RE = re.compile(r"^[A-Za-z0-9_\-/\[\]#:.()]{1,80}$")
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{6,40}$")

# The first-run path in order. An install counts as reaching a step when it
# reached that step or any later one, so a step it skipped (the account step
# when already signed in) does not read as a drop.
FUNNEL: list[tuple[str, str, str]] = [
    ("open", "session_start", "Opened the app"),
    ("welcome", "screen:/onboarding#welcome", "Welcome"),
    ("account", "screen:/onboarding#account", "Account"),
    ("learn", "screen:/onboarding#learn", "Language to learn"),
    ("understand", "screen:/onboarding#understand", "Language I understand"),
    ("mic", "screen:/onboarding#mic", "Microphone"),
    ("goal", "screen:/onboarding#goal", "Daily goal"),
    ("start", "screen:/onboarding#start", "Let's start"),
    ("home", "step:home", "Guide: Home"),
    ("listen", "step:listen", "Guide: first listen"),
    ("shadow", "step:shadow", "Guide: first shadow"),
    ("practice", "step:practice", "First practice"),
    ("levelup", "step:levelup", "Finished first session"),
    ("done", "step:done", "Guide finished"),
]

# Route pattern -> (label, reference picture in static/journey-screens).
# The pictures are simulator captures of the real screens; a route with no
# picture still shows, as a named card.
SCREENS: dict[str, tuple[str, str]] = {
    "/onboarding#welcome": ("Welcome", "onboarding-welcome.jpg"),
    "/onboarding#account": ("Sign in", "onboarding-account.jpg"),
    "/onboarding#learn": ("Language to learn", "onboarding-learn.jpg"),
    "/onboarding#understand": ("Language I understand", "onboarding-understand.jpg"),
    "/onboarding#mic": ("Microphone", "onboarding-mic.jpg"),
    "/onboarding#goal": ("Daily goal", "onboarding-goal.jpg"),
    "/onboarding#start": ("Let's start", "onboarding-start.jpg"),
    "/": ("Home", "home.jpg"),
    "/island/[id]": ("Island practice", "island.jpg"),
    "/review": ("Review", ""),
    "/podcast": ("Podcasts", ""),
    "/settings": ("Settings", "settings.jpg"),
    "/share": ("Share card", "share.jpg"),
    "/invite": ("Invite", "invite.jpg"),
    "/sign-in": ("Sign in", "onboarding-account.jpg"),
    "/username": ("Pick a username", ""),
    "/phrases": ("Phrases", ""),
    "/leaderboard": ("Leaderboard", ""),
    "/wardrobe": ("Wardrobe", ""),
    "/record": ("Record", ""),
    "#energy": ("Energy sheet", "energy.jpg"),
    "#support": ("Support packs", "support.jpg"),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="milliseconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id          INTEGER PRIMARY KEY,
  owner       TEXT NOT NULL,
  install     TEXT NOT NULL,
  session     TEXT NOT NULL,
  seq         INTEGER NOT NULL,
  kind        TEXT NOT NULL,
  name        TEXT NOT NULL,
  detail      TEXT NOT NULL DEFAULT '',
  at          TEXT NOT NULL,
  received_at TEXT NOT NULL,
  app_version TEXT NOT NULL DEFAULT '',
  platform    TEXT NOT NULL DEFAULT '',
  UNIQUE (install, session, seq)
);
CREATE INDEX IF NOT EXISTS events_install_at ON events (install, at);
CREATE INDEX IF NOT EXISTS events_owner ON events (owner);
CREATE INDEX IF NOT EXISTS events_at ON events (at);
"""

_local = threading.local()
_pruned_at = [0.0]
PRUNE_EVERY_S = 3600
_counts: dict[str, int] = {}
_count_day = [""]
_count_lock = threading.Lock()


def connect():
    # The schema runs on open, so a route or an account deletion that comes
    # before startup (tests, a fresh data dir) still finds the table.
    return dbconn.thread_conn(_local, DB_PATH, "journal_mode = WAL", mkdir=True,
                              setup=lambda conn: conn.executescript(SCHEMA))


def init() -> None:
    prune()


def prune(days: int = KEEP_DAYS) -> int:
    _pruned_at[0] = time.monotonic()
    cut = _iso(_now() - timedelta(days=days))
    with connect() as conn:
        return conn.execute("DELETE FROM events WHERE at < ?", (cut,)).rowcount


def delete_owner(owner: str, install: str = "") -> None:
    """Account deletion: the owner's rows and every row of the installs it
    used, including the ones sent before sign-in. `install` is the deleting
    phone's own id, for rows it sent before any signed-in batch was stored."""
    with connect() as conn:
        installs = [r[0] for r in conn.execute("SELECT DISTINCT install FROM events WHERE owner = ?", (owner,))]
        if install:
            installs.append(install)
        conn.execute("DELETE FROM events WHERE owner = ?", (owner,))
        conn.executemany("DELETE FROM events WHERE install = ?", [(i,) for i in installs])


# --- ingest ---


class Event(BaseModel):
    seq: int = Field(ge=0, le=10_000_000)
    kind: str
    name: str = Field(max_length=80)
    detail: str = Field("", max_length=160)
    t: int = Field(ge=0)  # client clock, ms since the epoch


class Batch(BaseModel):
    install: str = Field(max_length=64)
    session: str = Field(max_length=40)
    app_version: str = Field("", max_length=24)
    platform: str = Field("", max_length=12)
    events: list[Event] = Field(max_length=MAX_BATCH)


def _take(install: str, n: int) -> int:
    """How many of n events this install may still store today."""
    today = _now().strftime("%Y-%m-%d")
    with _count_lock:
        if _count_day[0] != today:
            _count_day[0] = today
            _counts.clear()
        used = _counts.get(install, 0)
        total = _counts.get("", 0)
        ok = max(0, min(n, DAILY_CAP - used, SERVER_DAILY_CAP - total))
        _counts[install] = used + ok
        _counts[""] = total + ok
        return ok


def _clean_detail(detail: str) -> str:
    # One line, printable: it is shown in the dashboard, never run.
    return re.sub(r"[\x00-\x1f\x7f]", " ", detail).strip()[:160]


def record(owner: str, batch: Batch) -> int:
    """Stores a batch; a resend of the same (install, session, seq) is ignored.
    Returns how many rows were new. A client time in the future or older than
    KEEP_DAYS is replaced by the receive time, so one wrong phone clock cannot reorder the
    dashboard."""
    if not dependencies.DEVICE_ID_RE.match(batch.install) or not SESSION_RE.match(batch.session):
        raise HTTPException(400, {"code": "bad_journey"})
    now = _now()
    rows = []
    for e in batch.events:
        if e.kind not in KINDS or not NAME_RE.match(e.name):
            continue
        at = datetime.fromtimestamp(e.t / 1000, timezone.utc) if e.t else now
        # A queue kept offline can be days old; a date in the future or past
        # the keep window is a wrong clock.
        if at > now + timedelta(days=1) or at < now - timedelta(days=KEEP_DAYS):
            at = now
        rows.append((owner, batch.install, batch.session, e.seq, e.kind, e.name, _clean_detail(e.detail),
                     _iso(at), _iso(now), batch.app_version[:24], batch.platform[:12]))
    rows = rows[: _take(batch.install, len(rows))]
    # Retention holds on a server that runs for months without a restart.
    if time.monotonic() - _pruned_at[0] > PRUNE_EVERY_S:
        prune()
    if not rows:
        return 0
    with connect() as conn:
        before = conn.total_changes
        conn.executemany(
            "INSERT OR IGNORE INTO events (owner, install, session, seq, kind, name, detail, at, received_at, "
            "app_version, platform) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        return conn.total_changes - before


@router.post("/shadow/journey")
async def journey_post(
    body: Batch,
    authorization: str | None = Header(None),
    x_shadow_device: str = Header(""),
) -> dict:
    dependencies.require_token(authorization)
    owner = dependencies._require_device(x_shadow_device)
    stored = await asyncio.to_thread(record, owner, body)
    return {"stored": stored}


# --- reading ---


def _parse(at: str) -> datetime:
    return datetime.fromisoformat(at)


def _sessions(events: list[dict]) -> list[list[dict]]:
    """One install's events, time ordered, cut where the session id changes.
    The app starts a new id after 30 minutes in the background, so a long
    stay on one screen (a podcast) stays one session."""
    out: list[list[dict]] = []
    last_sid = ""
    for e in events:
        if not out or e["session"] != last_sid:
            out.append([])
        out[-1].append(e)
        last_sid = e["session"]
    return out


def _screen_visits(session: list[dict]) -> list[dict]:
    """The screens of one session, each with how long it stayed in front:
    until the next screen, the session's end, or its last event."""
    visits = []
    for i, e in enumerate(session):
        if e["kind"] != "screen":
            continue
        end = None
        for later in session[i + 1:]:
            if later["kind"] in ("screen", "session_end"):
                end = later
                break
        end = end or session[-1]
        dwell = max(0.0, (_parse(end["at"]) - _parse(e["at"])).total_seconds())
        visits.append({"name": e["name"], "at": e["at"], "dwell_s": round(dwell, 1)})
    return visits


def _funnel_index(e: dict) -> int:
    key = e["kind"] if e["kind"] == "session_start" else f"{e['kind']}:{e['name']}"
    for i, (_, match, _) in enumerate(FUNNEL):
        if match == key:
            return i
    return -1


def screen_info(name: str) -> dict:
    label, picture = SCREENS.get(name, (name, ""))
    if picture and not (SCREENS_DIR / picture).is_file():
        picture = ""
    return {"name": name, "label": label, "picture": f"screens/{picture}" if picture else ""}


def _all_events(days: int) -> list[dict]:
    cut = _iso(_now() - timedelta(days=days))
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT owner, install, session, seq, kind, name, detail, at, app_version, platform "
            "FROM events WHERE at >= ? ORDER BY install, at, seq", (cut,))]


def _by_install(events: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for e in events:
        out.setdefault(e["install"], []).append(e)
    return out


def _names(owners: list[str]) -> dict[str, str]:
    try:
        import user_profile

        return user_profile.usernames(owners)
    except Exception:  # a missing profile table must not break the dashboard
        return {}


def overview(days: int = 30) -> dict:
    """Everything the dashboard's first view shows, over the last `days`."""
    now = _now()
    installs = _by_install(_all_events(days))
    reached = [0] * len(FUNNEL)
    screens: dict[str, dict] = {}
    errors: dict[tuple[str, str, str], dict] = {}
    gone_on: dict[str, int] = {}
    users = []
    owners = {evs[-1]["owner"] for evs in installs.values()}
    names = _names(sorted(o for o in owners if o.startswith("user_")))
    for install, evs in installs.items():
        best = max((_funnel_index(e) for e in evs), default=-1)
        for i in range(best + 1):
            reached[i] += 1
        sessions = _sessions(evs)
        last_screen = ""
        for s in sessions:
            visits = _screen_visits(s)
            for v in visits:
                row = screens.setdefault(v["name"], {"views": 0, "installs": set(), "exits": 0, "dwell": []})
                row["views"] += 1
                row["installs"].add(install)
                row["dwell"].append(v["dwell_s"])
            if visits:
                screens[visits[-1]["name"]]["exits"] += 1
                last_screen = visits[-1]["name"]
        # Errors grouped by the screen they happened on: the last screen view before each.
        current = ""
        for e in evs:
            if e["kind"] == "screen":
                current = e["name"]
            elif e["kind"] == "error":
                row = errors.setdefault((e["name"], e["detail"], current), {"count": 0, "installs": set()})
                row["count"] += 1
                row["installs"].add(install)
        last = evs[-1]
        idle = (now - _parse(last["at"])).total_seconds()
        gone = idle > GONE_AFTER_S
        if gone and last_screen:
            gone_on[last_screen] = gone_on.get(last_screen, 0) + 1
        steps = [e["name"] for e in evs if e["kind"] == "step"]
        users.append({
            "install": install,
            "owner": last["owner"],
            "username": names.get(last["owner"], ""),
            "first_at": evs[0]["at"],
            "last_at": last["at"],
            "sessions": len(sessions),
            "screens": sum(1 for e in evs if e["kind"] == "screen"),
            "errors": sum(1 for e in evs if e["kind"] == "error"),
            "last_screen": screen_info(last_screen) if last_screen else None,
            "funnel": FUNNEL[best][2] if best >= 0 else "",
            "guide": steps[-1] if steps else "",
            "gone": gone,
            "app_version": last["app_version"],
            "platform": last["platform"],
        })
    users.sort(key=lambda u: u["last_at"], reverse=True)
    screen_rows = []
    for name, row in screens.items():
        info = screen_info(name)
        screen_rows.append({
            **info,
            "views": row["views"],
            "installs": len(row["installs"]),
            "exits": row["exits"],
            "exit_rate": round(row["exits"] / row["views"], 3) if row["views"] else 0,
            "median_s": round(statistics.median(row["dwell"]), 1) if row["dwell"] else 0,
            "gone": gone_on.get(name, 0),
        })
    screen_rows.sort(key=lambda r: (r["gone"], r["exits"], r["views"]), reverse=True)
    error_rows = [
        {"name": k[0], "detail": k[1], "count": v["count"], "installs": len(v["installs"]),
         "screen": screen_info(k[2]) if k[2] else None}
        for k, v in errors.items()
    ]
    error_rows.sort(key=lambda r: (r["installs"], r["count"]), reverse=True)
    funnel = []
    for i, (key, _, label) in enumerate(FUNNEL):
        prev = reached[i - 1] if i else reached[0]
        funnel.append({"key": key, "label": label, "reached": reached[i],
                       "lost": max(0, prev - reached[i]) if i else 0})
    day_ago = _iso(now - timedelta(days=1))
    return {
        "days": days,
        "generated_at": _iso(now),
        "totals": {
            "installs": len(installs),
            "active_24h": sum(1 for u in users if u["last_at"] >= day_ago),
            "sessions": sum(u["sessions"] for u in users),
            "gone": sum(1 for u in users if u["gone"]),
            "errors": sum(u["errors"] for u in users),
        },
        "funnel": funnel,
        "screens": screen_rows,
        "errors": error_rows[:30],
        "users": users[:500],
    }


def timeline(install: str) -> dict:
    """One install's whole story: its sessions, each a strip of screens with
    the time spent on each, and the steps, actions and errors between them."""
    with connect() as conn:
        evs = [dict(r) for r in conn.execute(
            "SELECT owner, install, session, seq, kind, name, detail, at, app_version, platform "
            "FROM events WHERE install = ? AND at >= ? ORDER BY at, seq",
            (install, _iso(_now() - timedelta(days=KEEP_DAYS))))]
    if not evs:
        raise HTTPException(404, {"code": "no_such_install"})
    names = _names([evs[-1]["owner"]])
    out = []
    for s in _sessions(evs):
        visits = _screen_visits(s)
        for v in visits:
            v.update(screen_info(v["name"]))
        out.append({
            "start": s[0]["at"],
            "end": s[-1]["at"],
            "length_s": round((_parse(s[-1]["at"]) - _parse(s[0]["at"])).total_seconds(), 1),
            "screens": visits,
            "events": [{"kind": e["kind"], "name": e["name"], "detail": e["detail"], "at": e["at"]}
                       for e in s if e["kind"] != "screen"],
        })
    return {
        "install": install,
        "owner": evs[-1]["owner"],
        "username": names.get(evs[-1]["owner"], ""),
        "app_version": evs[-1]["app_version"],
        "platform": evs[-1]["platform"],
        "gone": (_now() - _parse(evs[-1]["at"])).total_seconds() > GONE_AFTER_S,
        "sessions": out,
    }


# --- the dashboard (owner only, by key) ---

DASH = "/shadow/journey/dash"


def _key() -> str:
    return os.getenv("SHADOW_JOURNEY_KEY", "").strip()


async def require_key(sent: str) -> None:
    key = _key()
    if not key:
        raise HTTPException(404)
    if not hmac.compare_digest(sent.encode(), key.encode()):
        # Slows guessing without holding the event loop.
        await asyncio.sleep(0.2)
        raise HTTPException(403, {"code": "bad_key"})


def is_dash_path(path: str) -> bool:
    """The dashboard's own routes: opened in a plain browser, so DeviceGuard
    lets them through and the key does the checking."""
    return path == DASH or path.startswith(DASH + "/")


@router.get(DASH, response_class=HTMLResponse)
def dash_page() -> HTMLResponse:
    if not _key():
        raise HTTPException(404)
    return HTMLResponse((STATIC / "journey.html").read_text(encoding="utf-8"))


@router.get(DASH + "/data")
async def dash_data(days: int = 30, x_journey_key: str = Header("")) -> dict:
    await require_key(x_journey_key)
    return await asyncio.to_thread(overview, max(1, min(days, KEEP_DAYS)))


@router.get(DASH + "/user/{install}")
async def dash_user(install: str, x_journey_key: str = Header("")) -> dict:
    await require_key(x_journey_key)
    if not dependencies.DEVICE_ID_RE.match(install):
        raise HTTPException(400, {"code": "bad_install"})
    return await asyncio.to_thread(timeline, install)


@router.get(DASH + "/screens/{picture}")
def dash_screen(picture: str) -> FileResponse:
    """A reference picture of one of the app's own screens. No user data, so
    an <img> can load it without the key; the name must be one in SCREENS."""
    if not _key() or picture not in {p for _, p in SCREENS.values() if p}:
        raise HTTPException(404)
    path = SCREENS_DIR / picture
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


if __name__ == "__main__":
    import sys

    init()
    print(json.dumps(overview(int(sys.argv[1]) if len(sys.argv) > 1 else 30), indent=1, default=str))

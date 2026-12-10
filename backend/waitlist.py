"""The Android waitlist: a public page at /shadow/android with one form.

Google Play keeps pre-registration locked until a new personal account has
passed its closed test, so the waitlist lives here. It also feeds the closed
test: people who tick "test early builds" are the ones Sean adds to the
testers' Google Group.

The page has no script, like the privacy page. The form posts back to the same
path, which stores the row and redirects to the thank-you view (post, then
redirect, so a reload does not post twice). The list leaves the server only
through the export below, run on the machine itself:

    python3 waitlist.py            # CSV of everyone, oldest first
    python3 waitlist.py --testers  # only the people who asked to test
"""

import csv
import html
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

import languages
import store

PATH = "/shadow/android"
_PAGE = (Path(__file__).parent / "static" / "android.html").read_text(encoding="utf-8")

EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
MAX_BODY = 4096
# Per address: enough for a family behind one router, too few to flood the table.
RATE_LIMIT = 5
RATE_WINDOW_S = 3600
# Over the whole server per day, so a botnet cannot fill the disk.
DAILY_CAP = 2000

_hits: dict[str, list[float]] = {}
_day: list = ["", 0]
_lock = threading.Lock()

router = APIRouter()


def _client(request: Request) -> str:
    # cloudflared is the only way in (the app binds 127.0.0.1), so this header is Cloudflare's.
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")


def _allowed(ip: str) -> bool:
    now = time.time()
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    with _lock:
        if _day[0] != today:
            _day[0], _day[1] = today, 0
        recent = [t for t in _hits.get(ip, []) if now - t < RATE_WINDOW_S]
        if len(recent) >= RATE_LIMIT or _day[1] >= DAILY_CAP:
            _hits[ip] = recent
            return False
        recent.append(now)
        _hits[ip] = recent
        _day[1] += 1
        return True


def clean_email(raw: str) -> str | None:
    email = raw.strip().lower()
    return email if len(email) <= 254 and EMAIL_RE.match(email) else None


def lang_choices() -> list[tuple[str, str]]:
    """The languages the app teaches today, then "Something else"."""
    return [(c, languages.NAMES[c]) for c in languages.launch_codes()] + [("other", "Something else")]


def add(email: str, lang: str, tester: bool, source: str) -> None:
    """Insert, or refresh the answers of someone who signs up again. The
    first sign-up time is kept, so the export order stays fair."""
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO waitlist (email, lang, tester, source, created_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(email) DO UPDATE SET lang = excluded.lang, "
            "tester = MAX(tester, excluded.tester), source = waitlist.source",
            (email, lang, int(tester), source, store._now()),
        )


def rows(testers_only: bool = False) -> list[dict]:
    sql = "SELECT email, lang, tester, source, created_at FROM waitlist"
    if testers_only:
        sql += " WHERE tester = 1"
    with store.connect() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY created_at, email")]


def clean_source(raw: str) -> str:
    return re.sub(r"[^a-z0-9_-]", "", raw.lower())[:32]


def render(state: str = "", tester: bool = False, source: str = "") -> str:
    """The page in one of three states: the form, joined, or an error."""
    options = "".join(
        f'<option value="{html.escape(c)}">{html.escape(n)}</option>' for c, n in lang_choices()
    )
    notes = {
        "": "",
        "joined": (
            '<p class="note ok" role="status">You are on the list. We will email you when Echo Tail is on Google Play.'
            + (" We will also send you the link to join the test group." if tester else "")
            + "</p>"
        ),
        "invalid": '<p class="note bad" role="alert">That email address does not look right. Please check it and try again.</p>',
        "busy": '<p class="note bad" role="alert">Too many sign-ups from your network just now. Please try again in an hour.</p>',
    }
    page = _PAGE
    if state == "joined":
        page = re.sub(r"<!--form-->.*?<!--/form-->", "", page, flags=re.S)
    return (page.replace("{{options}}", options).replace("{{note}}", notes.get(state, ""))
            .replace("{{source}}", html.escape(clean_source(source))))


def _page(state: str = "", tester: bool = False, status: int = 200, source: str = "") -> Response:
    return Response(render(state, tester, source), status_code=status, media_type="text/html; charset=utf-8")


@router.get(PATH)
def android_page(joined: str = "", source: str = "") -> Response:
    if joined in ("1", "t"):
        return _page("joined", tester=joined == "t")
    return _page(source=source)


@router.post(PATH)
async def android_join(request: Request) -> Response:
    body = await request.body()
    if len(body) > MAX_BODY:
        return _page("invalid", status=413)
    form = {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}
    # Honeypot: the field is hidden from people, so only a bot fills it. Answer as if it worked.
    if form.get("website"):
        return RedirectResponse(f"{PATH}?joined=1", status_code=303)
    email = clean_email(form.get("email", ""))
    if not email:
        return _page("invalid", status=400, source=form.get("source", ""))
    if not _allowed(_client(request)):
        return _page("busy", status=429, source=form.get("source", ""))
    lang = form.get("lang", "")
    if lang not in {c for c, _ in lang_choices()}:
        lang = "other"
    tester = form.get("tester") == "yes"
    source = clean_source(form.get("source", "")) or "web"
    add(email, lang, tester, source)
    return RedirectResponse(f"{PATH}?joined={'t' if tester else '1'}", status_code=303)


def _export(argv: list[str]) -> int:
    store.init()
    out = csv.writer(sys.stdout)
    out.writerow(["email", "lang", "tester", "source", "created_at"])
    for r in rows(testers_only="--testers" in argv):
        out.writerow([r["email"], r["lang"], r["tester"], r["source"], r["created_at"]])
    return 0


if __name__ == "__main__":
    sys.exit(_export(sys.argv[1:]))

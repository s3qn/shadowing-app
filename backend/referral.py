"""v1.1 invites: a friend opens echotail.sean.build/i/<name>, installs, and
claims the invite in the app. The friend gets FRIEND_GRANT energy at once
(a grant, never capped, never expires). The inviter gets unlimited islands
for UNLIMITED_DAYS once the friend has practised on DAYS_NEEDED different
UTC days since the claim.

Unlimited only skips the energy charge. The hidden daily AI-build budget
(guardrails.USER_AI_BUILDS, 5 new islands a day per principal) and the global
stops still apply, so an invite can never run the AI bill up.

A practice day is read from the friend's progression ledger, so a client
cannot claim it: the day holds a `practiced:` award (45 s of playback on one
island, about 10 passes), a `review:` session, or at least TAKES_PER_DAY take
awards. That is the streak's own rule (10 passes or one finished ladder) as
the server can see it.

Settling is lazy: energy.status and energy.charge call settle() for the
inviter, so the reward lands the next time the inviter opens the app.
"""

import base64
import logging
import re
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

from fastapi import HTTPException

import languages
import progression
import store
import store_energy
import user_profile

log = logging.getLogger("shadow.referral")

DAYS_NEEDED = 3
UNLIMITED_DAYS = 30
FRIEND_GRANT = 50
TAKES_PER_DAY = 10
# A friend is new when their first paid practice day is at most this old.
NEW_FRIEND_DAYS = 7
# The most friends one inviter is paid for: a year of unlimited.
MAX_REWARDS = 12

GRANT_NOTE = "referral"
NAME_RE = re.compile(r"^[a-z0-9_]{3,20}$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(at: datetime) -> str:
    return at.isoformat(timespec="seconds")


def _parse(at: str | None) -> datetime | None:
    if not at:
        return None
    try:
        return datetime.fromisoformat(at)
    except ValueError:
        return None


# --- practice days ---


def _day_of(key: str) -> str | None:
    """The UTC day an award key belongs to, for the keys that count."""
    parts = key.split(":")
    if key.startswith(("practiced:", "take:")):
        return parts[-1]
    if key.startswith("rep:") and len(parts) >= 2:
        return parts[-2]
    if key.startswith("review:") and len(parts) >= 2:
        return parts[1]
    return None


def practice_days(owner: str, since: str) -> list[str]:
    """The sorted UTC days on or after `since` that count as practice."""
    rows = progression.connect().execute(
        "SELECT key FROM awards WHERE owner=? AND (key LIKE 'practiced:%' OR key LIKE 'review:%'"
        " OR key LIKE 'take:%' OR key LIKE 'rep:%')",
        (owner,),
    ).fetchall()
    strong: set[str] = set()
    takes: dict[str, int] = {}
    for r in rows:
        key = r["key"]
        day = _day_of(key)
        if day is None or day < since:
            continue
        if key.startswith(("practiced:", "review:")):
            strong.add(day)
        else:
            takes[day] = takes.get(day, 0) + 1
    strong |= {d for d, n in takes.items() if n >= TAKES_PER_DAY}
    return sorted(strong)


def _first_day(owner: str) -> str | None:
    row = progression.connect().execute(
        "SELECT MIN(SUBSTR(key, 5)) AS d FROM awards WHERE owner=? AND key LIKE 'day:%'", (owner,)
    ).fetchone()
    return row["d"] if row and row["d"] else None


# --- the reward ---


def unlimited_until(device: str) -> str | None:
    """The end of the device's unlimited window, or None when none is running."""
    row = store.connect().execute(
        "SELECT until FROM energy_unlimited WHERE device=?", (device,)
    ).fetchone()
    until = _parse(row["until"]) if row else None
    return _iso(until) if until and until > _now() else None


def _extend(conn, device: str) -> str:
    row = conn.execute("SELECT until FROM energy_unlimited WHERE device=?", (device,)).fetchone()
    start = max(_now(), _parse(row["until"]) or _now()) if row else _now()
    until = _iso(start + timedelta(days=UNLIMITED_DAYS))
    conn.execute(
        "INSERT INTO energy_unlimited (device, until) VALUES (?, ?)"
        " ON CONFLICT(device) DO UPDATE SET until=excluded.until",
        (device, until),
    )
    return until


def settle(inviter: str) -> int:
    """Pays every friend of `inviter` who reached DAYS_NEEDED practice days.
    Returns how many were paid now. A friend is paid once: the UPDATE only
    takes a row whose rewarded_at is still empty."""
    conn = store.connect()
    pending = conn.execute(
        "SELECT friend, claimed_at FROM referrals WHERE inviter=? AND rewarded_at IS NULL",
        (inviter,),
    ).fetchall()
    if not pending:
        return 0
    paid = 0
    for r in pending:
        if len(practice_days(r["friend"], r["claimed_at"][:10])) < DAYS_NEEDED:
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            done = conn.execute(
                "SELECT COUNT(*) AS n FROM referrals WHERE inviter=? AND rewarded_at IS NOT NULL",
                (inviter,),
            ).fetchone()["n"]
            cur = conn.execute(
                "UPDATE referrals SET rewarded_at=? WHERE friend=? AND rewarded_at IS NULL",
                (_iso(_now()), r["friend"]),
            )
            if cur.rowcount and done < MAX_REWARDS:
                until = _extend(conn, inviter)
                paid += 1
                log.info("referral: %s earned unlimited until %s", inviter, until)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return paid


# --- the claim ---


def claim(friend: str, name: str) -> dict:
    """The friend's side: records the invite and pays FRIEND_GRANT once.
    Claiming the same inviter again is a no-op that returns the status."""
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        raise HTTPException(400, {"code": "invite_invalid"})
    row = user_profile.lookup(name)
    if row is None:
        raise HTTPException(404, {"code": "invite_not_found"})
    inviter = row["owner"]
    if inviter == friend:
        raise HTTPException(400, {"code": "invite_self"})
    conn = store.connect()
    have = conn.execute("SELECT inviter FROM referrals WHERE friend=?", (friend,)).fetchone()
    if have is not None:
        if have["inviter"] != inviter:
            raise HTTPException(409, {"code": "invite_used"})
        return status(friend)
    first = _first_day(friend)
    if first and date.fromisoformat(first) < _now().date() - timedelta(days=NEW_FRIEND_DAYS):
        raise HTTPException(409, {"code": "invite_not_new"})
    with conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO referrals (friend, inviter, inviter_name, claimed_at)"
            " VALUES (?, ?, ?, ?)",
            (friend, inviter, row["username"], _iso(_now())),
        )
    if cur.rowcount:
        store_energy.energy_welcome(friend, FRIEND_GRANT, GRANT_NOTE)
        log.info("referral: %s claimed an invite from @%s", friend, row["username"])
    return status(friend)


def status(principal: str) -> dict:
    """Both sides in one answer: who invited this principal, and every
    friend this principal invited with their practice days so far."""
    settle(principal)
    conn = store.connect()
    mine = conn.execute(
        "SELECT inviter_name, claimed_at FROM referrals WHERE friend=?", (principal,)
    ).fetchone()
    friends = conn.execute(
        "SELECT friend, claimed_at, rewarded_at FROM referrals WHERE inviter=? ORDER BY claimed_at",
        (principal,),
    ).fetchall()
    invites = []
    for f in friends:
        days = len(practice_days(f["friend"], f["claimed_at"][:10]))
        invites.append({
            "name": user_profile.get_username(f["friend"]),
            "days": min(days, DAYS_NEEDED),
            "done": f["rewarded_at"] is not None,
        })
    return {
        "username": user_profile.get_username(principal),
        "invited_by": mine["inviter_name"] if mine else None,
        "friend_grant": FRIEND_GRANT,
        "days_needed": DAYS_NEEDED,
        "unlimited_days": UNLIMITED_DAYS,
        "unlimited_until": unlimited_until(principal),
        "invites": invites,
    }


def delete_owner_rows(device: str) -> None:
    with store.connect() as conn:
        conn.execute("DELETE FROM referrals WHERE friend=? OR inviter=?", (device, device))
        conn.execute("DELETE FROM energy_unlimited WHERE device=?", (device,))


# --- the landing page ---

_LANDING = None


def landing_html(name: str, lang: str) -> str | None:
    """The page a friend opens from the invite link, or None when no profile
    carries the handle. `lang` is the inviter's learning language from the
    link; an unknown code drops the language from the headline."""
    global _LANDING
    row = user_profile.lookup(name) if NAME_RE.match((name or "").lower()) else None
    if row is None:
        return None
    if _LANDING is None:
        static = Path(__file__).parent / "static"
        cat = base64.b64encode((static / "invite-cat.png").read_bytes()).decode("ascii")
        _LANDING = (static / "invite.html").read_text(encoding="utf-8").replace(
            "{{cat}}", f"data:image/png;base64,{cat}"
        )
    known = languages.get(lang)
    who = escape(row["username"])
    what = f"shadow {escape(known.name_en)}." if known else "shadow a new language."
    return (
        _LANDING.replace("{{name}}", who)
        .replace("{{what}}", what)
        .replace("{{grant}}", str(FRIEND_GRANT))
        .replace("{{open}}", f"echotail://i/{who}" + (f"?l={known.code}" if known else ""))
    )

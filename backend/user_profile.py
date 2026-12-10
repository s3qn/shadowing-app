"""Public @handle per owner, in its own sqlite file (profile.db).

Named user_profile because `profile` is a stdlib module. The unique index on
LOWER(username) is the arbiter for races: set_username writes and maps the
IntegrityError to UsernameTaken, it never checks first.
"""

import functools
import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import dbconn

DATA_DIR = Path(os.getenv("SHADOW_DATA_DIR", Path(__file__).parent / "data"))
DB_PATH = DATA_DIR / "profile.db"

USERNAME_RE = re.compile(r"^[a-z0-9_]{3,20}$")
_LEET = str.maketrans("013457@$", "oieatsas")
_RESERVED_BASE = (
    "admin", "support", "moderator", "kageneko", "shadow", "shadowing", "staff",
    "null", "everyone", "echotail", "echo", "sean", "owner", "official", "root",
    "system", "mod", "help", "team", "anthropic", "apple", "google", "paypal",
)
# Only brand and role names also block with digit or underscore affixes
# (support1, 12admin). Common words (sean, team, apple) block on exact match.
_AFFIX_RESERVED = frozenset((
    "admin", "support", "moderator", "kageneko", "shadow", "shadowing",
    "echotail", "staff", "official", "anthropic",
))
_RESERVED_VARIANTS = ("_team", "_official", "_support", "_admin", "_staff", "_mod")
RESERVED = frozenset(
    _RESERVED_BASE
    + tuple(b + v for b in ("kageneko", "echotail", "shadow") for v in _RESERVED_VARIANTS)
)
DENYLIST_PATH = Path(__file__).parent / "handle_denylist.txt"


def _fold(n: str) -> str:
    """Lowercase, undo common leetspeak, drop underscores."""
    return n.lower().translate(_LEET).replace("_", "")


def _collapse(s: str) -> str:
    return re.sub(r"(.)\1+", r"\1", s)


@functools.cache
def _denylist() -> tuple[tuple[str, ...], frozenset[str]]:
    sub: list[str] = []
    exact: set[str] = set()
    cur = sub
    for line in DENYLIST_PATH.read_text().splitlines():
        w = line.strip().lower()
        if not w:
            continue
        if w == "[substring]":
            cur = sub
        elif w == "[exact]":
            cur = None
        elif cur is None:
            exact.add(w)
        else:
            cur.append(w)
    return tuple(sub), frozenset(exact)


@functools.cache
def _reserved_folded() -> frozenset[str]:
    return frozenset(_fold(r) for r in RESERVED)


def _blocked(n: str) -> bool:
    """True when the handle is reserved, imitates a reserved one, or is on the denylist."""
    folded = _fold(n)
    reserved = _reserved_folded()
    if n.translate(_LEET) in reserved or (folded in _AFFIX_RESERVED):
        return True
    # Reserved name plus only digits or underscores on either side (support1, 12admin).
    bare = _fold(n.strip("_0123456789"))
    if bare in _AFFIX_RESERVED:
        return True
    sub, exact = _denylist()
    collapsed = _collapse(folded)
    if folded in exact or collapsed in exact:
        return True
    return any(w in folded or w in collapsed for w in sub)

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
  owner TEXT PRIMARY KEY,
  username TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  serial INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS profiles_username_ci ON profiles(LOWER(username));
CREATE TABLE IF NOT EXISTS serial_counter (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  next INTEGER NOT NULL
);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    """Adds the serial column to older databases, then numbers rows that have
    none by creation order. Idempotent: rows with a serial are never touched."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(profiles)")}
    if "serial" not in cols:
        conn.execute("ALTER TABLE profiles ADD COLUMN serial INTEGER")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS profiles_serial ON profiles(serial)")
    missing = conn.execute(
        "SELECT rowid FROM profiles WHERE serial IS NULL ORDER BY created_at ASC, rowid ASC"
    ).fetchall()
    if missing:
        nxt = conn.execute("SELECT COALESCE(MAX(serial), 0) FROM profiles").fetchone()[0] + 1
        for row in missing:
            conn.execute("UPDATE profiles SET serial=? WHERE rowid=?", (nxt, row[0]))
            nxt += 1
    # One-row monotonic counter, seeded once from the current MAX so a deleted
    # newest account never hands its number to the next signup.
    conn.execute(
        "INSERT OR IGNORE INTO serial_counter(id, next)"
        " VALUES(1, (SELECT COALESCE(MAX(serial), 0) + 1 FROM profiles))"
    )
    # Numbers handed out by the backfill above must never be issued again.
    conn.execute(
        "UPDATE serial_counter SET next=MAX(next, (SELECT COALESCE(MAX(serial), 0) + 1 FROM profiles))"
    )
    conn.commit()

_local = threading.local()


class UsernameInvalid(ValueError):
    pass


class UsernameCooldown(ValueError):
    def __init__(self, retry_after_days: int):
        super().__init__(retry_after_days)
        self.retry_after_days = retry_after_days


def _cooldown_days() -> float:
    try:
        return max(0.0, float(os.getenv("SHADOW_USERNAME_COOLDOWN_DAYS", "7")))
    except ValueError:
        return 7.0


class UsernameTaken(ValueError):
    pass


def _setup(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)


def connect() -> sqlite3.Connection:
    return dbconn.thread_conn(
        _local, DB_PATH, "journal_mode = WAL", "busy_timeout = 5000", setup=_setup, mkdir=True,
    )


def init() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)


def normalize(name: str) -> str | None:
    """The stored form of `name`, or None when it is not a valid handle."""
    n = (name or "").strip().lower()
    if not USERNAME_RE.match(n) or n in RESERVED or _blocked(n):
        return None
    return n


def get_username(owner: str) -> str | None:
    row = connect().execute(
        "SELECT username FROM profiles WHERE owner=?", (owner,)
    ).fetchone()
    return row["username"] if row else None


def usernames(owners: list[str]) -> dict[str, str]:
    """Batch lookup. Owners without a row are absent."""
    owners = list(dict.fromkeys(owners))
    out: dict[str, str] = {}
    conn = connect()
    for i in range(0, len(owners), 500):
        chunk = owners[i : i + 500]
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(
            f"SELECT owner, username FROM profiles WHERE owner IN ({marks})", chunk
        ):
            out[row["owner"]] = row["username"]
    return out


def all_usernames() -> dict[str, str]:
    """Every (owner, username) pair. The leaderboard uses it so every named
    user shows up, even one who has not earned any XP yet."""
    conn = connect()
    return {
        row["owner"]: row["username"]
        for row in conn.execute("SELECT owner, username FROM profiles")
    }


def check(owner: str, name: str) -> dict:
    n = normalize(name)
    if n is None:
        return {"valid": False, "available": False, "reason": "invalid"}
    row = connect().execute(
        "SELECT owner FROM profiles WHERE LOWER(username)=?", (n,)
    ).fetchone()
    if row and row["owner"] != owner:
        return {"valid": True, "available": False, "reason": "taken"}
    return {"valid": True, "available": True, "reason": None}


def set_username(owner: str, name: str) -> str:
    n = normalize(name)
    if n is None:
        raise UsernameInvalid(name)
    now = datetime.now(timezone.utc).isoformat()
    conn = connect()
    try:
        with conn:
            exists = conn.execute(
                "SELECT username, updated_at FROM profiles WHERE owner=?", (owner,)
            ).fetchone()
            if exists:
                if exists["username"] == n:
                    return n
                days = _cooldown_days()
                if days > 0:
                    try:
                        last = datetime.fromisoformat(exists["updated_at"])
                    except (TypeError, ValueError):
                        last = None
                    if last is not None:
                        left = last + timedelta(days=days) - datetime.now(timezone.utc)
                        if left.total_seconds() > 0:
                            raise UsernameCooldown(max(1, -(-int(left.total_seconds()) // 86400)))
                conn.execute(
                    "UPDATE profiles SET username=?, updated_at=? WHERE owner=?",
                    (n, now, owner),
                )
            else:
                # Take the number and bump the counter in the same transaction
                # as the insert, so a failed insert hands the number back.
                serial = conn.execute("SELECT next FROM serial_counter WHERE id=1").fetchone()[0]
                conn.execute("UPDATE serial_counter SET next=next+1 WHERE id=1")
                conn.execute(
                    "INSERT INTO profiles(owner, username, created_at, updated_at, serial)"
                    " VALUES(?,?,?,?,?)",
                    (owner, n, now, now, serial),
                )
    except sqlite3.IntegrityError:
        raise UsernameTaken(n) from None
    return n


def lookup(username: str) -> dict | None:
    """A profile by handle, case-insensitive: owner, username, serial, created_at."""
    row = connect().execute(
        "SELECT owner, username, serial, created_at FROM profiles WHERE LOWER(username)=?",
        ((username or "").strip().lower(),),
    ).fetchone()
    return dict(row) if row else None


def delete_owner(owner: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM profiles WHERE owner=?", (owner,))

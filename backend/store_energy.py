"""Energy ledger and grants, plus the per-owner row deletion that settles them.

Split out of store.py. It reaches the shared connection through `import store`.
"""

import sqlite3
from datetime import date

import store

# bl52-energy: the ledger holds one row per charged call (units, and how many
# of them came out of a grant); a refund is the same row negated, so every
# sum nets out. Grants are additive and never expire. A UTC day starts at
# created_at >= "<date>T00:00:00", the same boundary as count_builds_today.

# The device a deleted owner's ledger rows keep: no device id or user id can
# match it, and the rows still count toward today's global total.
ENERGY_DELETED_DEVICE = "deleted"


def _day_start() -> str:
    return store._now()[:10] + "T00:00:00"


def _spent_today(conn: sqlite3.Connection, device: str) -> tuple[int, int]:
    row = conn.execute(
        "SELECT COALESCE(SUM(units),0) AS units, COALESCE(SUM(from_grant),0) AS g"
        " FROM energy_ledger WHERE device=? AND created_at>=?",
        (device, _day_start()),
    ).fetchone()
    return int(row["units"]), int(row["g"])


def _grant_totals(conn: sqlite3.Connection, device: str) -> tuple[int, int]:
    granted = conn.execute(
        "SELECT COALESCE(SUM(amount),0) AS n FROM energy_grants WHERE target_device=?",
        (device,),
    ).fetchone()["n"]
    spent = conn.execute(
        "SELECT COALESCE(SUM(from_grant),0) AS n FROM energy_ledger WHERE device=?",
        (device,),
    ).fetchone()["n"]
    return int(granted), int(spent)


def _global_today(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(units),0) AS n FROM energy_ledger WHERE created_at>=?",
        (_day_start(),),
    ).fetchone()
    return int(row["n"])


def energy_spent_today_by_kind(device: str) -> dict[str, int]:
    """Today's net units per kind for the energy sheet: refunds are negative
    rows, so a kind that nets to zero (or below, for a refund that landed
    after midnight) is dropped."""
    rows = store.connect().execute(
        "SELECT kind, COALESCE(SUM(units),0) AS n FROM energy_ledger"
        " WHERE device=? AND created_at>=? GROUP BY kind",
        (device, _day_start()),
    ).fetchall()
    return {r["kind"]: int(r["n"]) for r in rows if int(r["n"]) > 0}


REFILL_UNITS = 25


def _free_now(conn: sqlite3.Connection, device: str, cap: int, refill: int) -> int:
    """The free (daily) balance as of today. A device with no energy_free row
    starts full at `cap`; otherwise the stored balance gains `refill` for each
    UTC midnight since its `day`, capped at `cap`."""
    row = conn.execute(
        "SELECT balance, day FROM energy_free WHERE device=?", (device,)
    ).fetchone()
    if row is None:
        return cap
    days = (date.fromisoformat(store._now()[:10]) - date.fromisoformat(row["day"])).days
    return min(cap, int(row["balance"]) + refill * max(0, days))


def _set_free(conn: sqlite3.Connection, device: str, balance: int) -> None:
    conn.execute(
        "INSERT INTO energy_free (device, balance, day) VALUES (?, ?, ?)"
        " ON CONFLICT(device) DO UPDATE SET balance=excluded.balance, day=excluded.day",
        (device, balance, store._now()[:10]),
    )


def energy_has_welcome(device: str, note: str = "welcome") -> bool:
    return store.connect().execute(
        "SELECT 1 FROM energy_grants WHERE target_device=? AND note=?", (device, note)
    ).fetchone() is not None


def energy_welcome(device: str, amount: int, note: str = "welcome") -> bool:
    """Writes the one-time welcome grant for `device`, once ever: the insert
    and the check are one statement, so a retry or a second worker cannot
    pay it twice. True when this call wrote it."""
    with store.connect() as conn:
        cur = conn.execute(
            "INSERT INTO energy_grants (target_device, target_username, amount, note,"
            " granted_by, created_at) SELECT ?, '', ?, ?, 'welcome', ?"
            " WHERE NOT EXISTS (SELECT 1 FROM energy_grants WHERE target_device=? AND note=?)",
            (device, amount, note, store._now(), device, note),
        )
        return cur.rowcount > 0


def energy_balances(device: str, daily_max: int, refill: int = REFILL_UNITS) -> tuple[int, int]:
    """(daily_left, granted_left). The free balance accrues `refill` a UTC
    day up to `daily_max` and is spent first; `from_grant` on each ledger
    row records the split, so the grant balance is exact over all time."""
    return _balances(store.connect(), device, daily_max, refill)


def _balances(conn: sqlite3.Connection, device: str, daily_max: int,
              refill: int = REFILL_UNITS) -> tuple[int, int]:
    granted, spent_from_grant = _grant_totals(conn, device)
    return _free_now(conn, device, daily_max, refill), max(0, granted - spent_from_grant)


def energy_spend(device: str, kind: str, units: int, daily_max: int,
                 global_max: int, warn_line: float,
                 refill: int = REFILL_UNITS) -> tuple[str, int, bool, int | None]:
    """Spends `units` in one BEGIN IMMEDIATE transaction, so two workers or
    threads can never both spend the same last units. Returns (code,
    global_after, warn, charge_id): code is "ok" when the row was written, else
    "no_energy" or "global_limit" and nothing was written. `warn` is True
    for the first spend of the UTC day that reaches `warn_line`; the day is
    stored in energy_warned, so a refund that dips under the line does not
    warn again."""
    conn = store.connect()
    conn.execute("BEGIN IMMEDIATE")
    try:
        daily_left, granted_left = _balances(conn, device, daily_max, refill)
        take_daily = min(units, daily_left)
        take_grant = units - take_daily
        before = _global_today(conn)
        after = before + units
        if take_grant > granted_left:
            conn.rollback()
            return "no_energy", before, False, None
        if after > global_max:
            conn.rollback()
            return "global_limit", before, False, None
        charge = conn.execute(
            "INSERT INTO energy_ledger (device, kind, units, from_grant, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (device, kind, units, take_grant, store._now()),
        )
        _set_free(conn, device, daily_left - take_daily)
        warn = False
        if after >= warn_line:
            cur = conn.execute(
                "INSERT OR IGNORE INTO energy_warned (day) VALUES (?)", (store._now()[:10],)
            )
            warn = cur.rowcount > 0
        conn.commit()
        return "ok", after, warn, charge.lastrowid
    except Exception:
        conn.rollback()
        raise


def energy_refund(device: str, charge_id: int, daily_max: int,
                  refill: int = REFILL_UNITS) -> bool:
    """Reverse a specific charge once, keeping the original free and grant split."""
    conn = store.connect()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT kind, units, from_grant FROM energy_ledger WHERE id=? AND device=? AND units>0",
            (charge_id, device),
        ).fetchone()
        if row is None:
            conn.rollback()
            return False
        refund = conn.execute(
            "INSERT INTO energy_ledger (device, kind, units, from_grant, created_at, refund_for)"
            " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(refund_for) DO NOTHING",
            (device, row["kind"], -row["units"], -row["from_grant"], store._now(), charge_id),
        )
        if not refund.rowcount:
            conn.rollback()
            return False
        _set_free(conn, device, min(
            daily_max, _free_now(conn, device, daily_max, refill) + row["units"] - row["from_grant"]))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise


def energy_add_grant(target_device: str, target_username: str, amount: int,
                     note: str, granted_by: str) -> int:
    with store.connect() as conn:
        cur = conn.execute(
            "INSERT INTO energy_grants (target_device, target_username, amount, note,"
            " granted_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (target_device, target_username, amount, note, granted_by, store._now()),
        )
        return int(cur.lastrowid)


def energy_grant_noted(target_device: str, note: str) -> bool:
    """Whether a grant with this exact note exists: an App Store grant that
    landed before its purchase row was marked is not paid twice on retry."""
    with store.connect() as conn:
        return conn.execute(
            "SELECT 1 FROM energy_grants WHERE target_device=? AND note=? LIMIT 1",
            (target_device, note),
        ).fetchone() is not None


def energy_last_grant(device: str) -> dict | None:
    with store.connect() as conn:
        row = conn.execute(
            "SELECT id, amount, created_at FROM energy_grants WHERE target_device=?"
            " ORDER BY id DESC LIMIT 1",
            (device,),
        ).fetchone()
    return dict(row) if row else None


def energy_global_today() -> int:
    """Units charged to every device today: the global daily stop reads this."""
    return _global_today(store.connect())


def delete_owner_rows(device: str) -> None:
    with store.connect() as conn:
        conn.execute(
            "UPDATE energy_ledger SET device=? WHERE device=?", (ENERGY_DELETED_DEVICE, device)
        )
        conn.execute("DELETE FROM energy_grants WHERE target_device=?", (device,))
        conn.execute("DELETE FROM energy_free WHERE device=?", (device,))
        conn.execute("DELETE FROM builds WHERE device=?", (device,))
        conn.execute("DELETE FROM take_scores WHERE device=?", (device,))
        conn.execute("DELETE FROM review_session_lines WHERE device=?", (device,))
        conn.execute("DELETE FROM review_sessions WHERE device=?", (device,))
        conn.execute("DELETE FROM known_lines WHERE device=?", (device,))

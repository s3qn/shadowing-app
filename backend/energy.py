"""bl52-energy: a free energy balance per device that gains REFILL_UNITS (25)
each UTC midnight and caps at DAILY_UNITS (100), plus a one-time
WELCOME_GRANT (50) that never expires, so a new device starts with 150 (three
islands) and then earns one free island every two days. It is spent by the
three routes that make a new island from scratch, with a global daily stop
(GLOBAL_DAILY_UNITS, 30000) and owner grants.

This file is the one source of truth for every energy number. Prod sets no
override (backend/prod.env.example leaves them out on purpose), the client's
fallbacks in src/lib/energy.ts mirror them, and `npm run check:rules` fails
when either drifts. Docs point here instead of repeating the numbers.

Everything is behind SHADOW_ENERGY, on by default (SHADOW_ENERGY=0 turns it
off). With it off `charge` is a no-op, `status` is never called by a route, and
no route sends `no_energy` or `global_limit`.

PRICES is the only price table and holds only the paid kinds, so a stray
charge of a free kind is a loud KeyError in tests instead of a silent spend.
One unit is at most about $0.001 on the cheapest mix, so while the backend
runs on the claude CLI and local whisper the global stop counts calls, never
dollars: 30000 a day is at most about 600 creates or 1000 regenerates.
Module-level constants so tests monkeypatch them without touching the
environment.
"""

import logging
import os
import threading
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

import referral
import store_energy
import suggest

log = logging.getLogger("shadow.energy")

ON = os.getenv("SHADOW_ENERGY", "1") != "0"
# DAILY_UNITS is the cap of the free balance; REFILL_UNITS is added each UTC
# midnight. New devices start at the cap, so the first island is free.
DAILY_UNITS = int(os.getenv("SHADOW_DAILY_UNITS", "100"))
REFILL_UNITS = int(os.getenv("SHADOW_REFILL_UNITS", "25"))
# One-time gift into the granted bucket (never capped, never expires), paid
# once per principal on the first status or charge.
WELCOME_GRANT = int(os.getenv("SHADOW_WELCOME_GRANT", "50"))
GLOBAL_DAILY_UNITS = int(os.getenv("SHADOW_GLOBAL_DAILY_UNITS", "30000"))
WARN_FRACTION = float(os.getenv("SHADOW_ENERGY_WARN", "0.8"))
GRANT_MAX = 1000

# Only a new island costs energy. Explain, phrases, say, word audio, re-voice,
# picks, catch meanings, takes, playback, review and practice cost nothing and
# stay under the hidden daily caps (dependencies.DAILY_CAPS, config.DAILY_SAYS).
# Imports (file, podcast, YouTube) are a flat 100, whatever their length: one
# number to change if Sean wants it per minute.
PRICES = {
    "create": 50,
    "regenerate": 30,
    "import": 100,
}

# Kinds that used to cost energy and are free now. Builds up to 24 gate the
# Say button with canAfford(energy, "say") and fall back to a price of 1 when
# the server omits the kind, so status() sends these as an explicit 0. They
# stay out of PRICES, so charge() still refuses them.
FREE_FOR_OLD_CLIENTS = {"say": 0}

# The last warning relay thread, kept so a test can join it.
_warn_thread: threading.Thread | None = None


def refill_at(now: datetime | None = None) -> str:
    """The next 00:00 UTC as an ISO string: when every daily meter refills."""
    now = now or datetime.now(timezone.utc)
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return nxt.isoformat(timespec="seconds")


def _balances(device: str) -> tuple[int, int]:
    """(daily_left, granted_left); see store_energy.energy_balances."""
    return store_energy.energy_balances(device, DAILY_UNITS, REFILL_UNITS)


def _welcome(device: str) -> None:
    if WELCOME_GRANT > 0:
        store_energy.energy_welcome(device, WELCOME_GRANT)


def status(device: str, owner: bool) -> dict:
    """What the client shows. The owner is never charged and sees a full
    meter. `spent_today` feeds the energy sheet's "Spent today" bar: the
    day's net units per paid kind, so a refunded build is not shown."""
    if owner:
        daily_left, granted_left = DAILY_UNITS, 0
    else:
        _welcome(device)
        daily_left, granted_left = _balances(device)
        referral.settle(device)
    last = store_energy.energy_last_grant(device)
    by_kind = store_energy.energy_spent_today_by_kind(device)
    return {
        "on": True,
        "daily_max": DAILY_UNITS,
        "refill_amount": REFILL_UNITS,
        "daily_left": daily_left,
        "granted_left": granted_left,
        "refill_at": refill_at(),
        "spent_today": {"units": sum(by_kind.values()), "by_kind": by_kind},
        "prices": {**FREE_FOR_OLD_CLIENTS, **PRICES},
        "owner": owner,
        # v1.1 invites: while set, no build is charged. The daily AI-build
        # budget still holds (guardrails.check_budget runs before charge).
        "unlimited_until": None if owner else referral.unlimited_until(device),
        "last_grant": (
            {"id": last["id"], "amount": last["amount"], "at": last["created_at"]}
            if last else None
        ),
    }


def _relay_warning(text: str) -> None:
    suggest._relay_to_discord(text, prefix="")


def charge(device: str, kind: str, owner: bool) -> int | None:
    """Spends PRICES[kind] for the device, or raises 429 before any write.
    Callers run it after their own cap check and before the build-slot
    write, so a refused charge never burns a slot and a cap 429 never burns
    energy. The global stop and the one-a-day warning read the whole
    ledger."""
    global _warn_thread
    if not ON or owner:
        return None
    units = PRICES[kind]
    referral.settle(device)
    if referral.unlimited_until(device):
        return None
    _welcome(device)
    code, after, warn, charge_id = store_energy.energy_spend(
        device, kind, units, DAILY_UNITS, GLOBAL_DAILY_UNITS,
        GLOBAL_DAILY_UNITS * WARN_FRACTION, REFILL_UNITS,
    )
    if code == "no_energy":
        raise HTTPException(
            429, {"code": "no_energy", "refill_at": refill_at(), "need": units}
        )
    if code == "global_limit":
        raise HTTPException(429, {"code": "global_limit", "refill_at": refill_at()})
    if warn:
        text = (
            f"Energy: {round(WARN_FRACTION * 100)}% of today's global budget used"
            f" ({after} of {GLOBAL_DAILY_UNITS} ⚡)"
        )
        log.warning(text)
        _warn_thread = threading.Thread(target=_relay_warning, args=(text,), daemon=True)
        _warn_thread.start()

    return charge_id


def refund(device: str, charge_id: int | None) -> bool:
    """Give back the exact charge when a build fails before it makes any lines."""
    if charge_id is None or not store_energy.energy_refund(device, charge_id, DAILY_UNITS, REFILL_UNITS):
        return False
    log.info("energy: refunded charge %s to %s", charge_id, device)
    return True


def grant(granted_by: str, target_device: str, username: str, amount: int,
          note: str = "", target_owner: bool = False) -> dict:
    """Adds `amount` to the target's grant balance and returns their status.
    Grants never expire; spending one still counts against the global
    budget."""
    if not (1 <= amount <= GRANT_MAX):
        raise HTTPException(400, {"code": "bad_amount"})
    store_energy.energy_add_grant(target_device, username, amount, note, granted_by)
    log.info("energy: %s granted %d to @%s (%s)", granted_by, amount, username, note)
    return status(target_device, target_owner)

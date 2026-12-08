"""bl52-energy: the daily meter, the grant balance, the global stop, the
warning relay, the two routes, and the proof that with SHADOW_ENERGY off
nothing changes. Runs on the throwaway data dir conftest.py points at."""

import asyncio
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

import energy
import main
from routers import progress as progress_r
from routers import words as words_r
import config
import dependencies
import progression
import schedule
import store
import store_energy
import suggest
import user_profile

REAL_PRICES = dict(energy.PRICES)  # before any fixture shrinks them
SMALL_PRICES = {"create": 5, "regenerate": 3, "import": 10}

AUTH = f"Bearer {config.SHADOW_TOKEN}"
OWNER = "00000000-0000-4000-8000-00000000000f"


@pytest.fixture(autouse=True)
def _init_db(monkeypatch, tmp_path):
    # A fresh data dir per test: the global stop sums every device's rows.
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "islands.db")
    store.init()
    progression.init()
    schedule.init()
    user_profile.init()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(energy, "ON", True)
    # The mechanics tests run on small round numbers: a cap of 7 and prices
    # 5/3/10. The real table is asserted in test_prices_are_only_the_three_paid_kinds.
    monkeypatch.setattr(energy, "DAILY_UNITS", 7)
    monkeypatch.setattr(energy, "WELCOME_GRANT", 0)
    monkeypatch.setattr(energy, "PRICES", SMALL_PRICES)
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 1000)
    monkeypatch.setattr(dependencies, "OWNER_DEVICE", OWNER)
    monkeypatch.setattr(dependencies, "OWNER_ALIASES", frozenset())


def _dev() -> str:
    return f"user_{uuid.uuid4().hex}"


def _name() -> str:
    """A fresh handle per test: profiles.db is shared for the whole run."""
    return f"cat_{uuid.uuid4().hex[:8]}"


def _rows(table: str, device: str) -> list[dict]:
    col = "target_device" if table == "energy_grants" else "device"
    with store.connect() as conn:
        return [dict(r) for r in conn.execute(
            f"SELECT * FROM {table} WHERE {col}=? ORDER BY id", (device,))]


def _counts() -> dict[str, int]:
    with store.connect() as conn:
        names = [r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {n: conn.execute(f"SELECT COUNT(*) AS n FROM {n}").fetchone()["n"] for n in names}


def _get(dev, username=""):
    return asyncio.run(progress_r.energy_get(
        username=username, authorization=AUTH, x_shadow_device=dev))


def _grant(dev, username, amount, note=""):
    return asyncio.run(progress_r.energy_grant(
        username=username, amount=amount, note=note, authorization=AUTH, x_shadow_device=dev))


def _progress(dev):
    return asyncio.run(progress_r.get_progress(authorization=AUTH, x_shadow_device=dev))


# --- charging ---

def test_a_charge_spends_daily_first_then_the_grant_with_an_exact_split(on):
    dev = _dev()
    energy.grant(OWNER, dev, "cat", 10)
    energy.charge(dev, "create", False)  # 5 of 7 daily
    energy.charge(dev, "create", False)  # 2 daily + 3 grant
    rows = _rows("energy_ledger", dev)
    assert [(r["kind"], r["units"], r["from_grant"]) for r in rows] == [
        ("create", 5, 0), ("create", 5, 3),
    ]
    st = energy.status(dev, False)
    assert (st["daily_left"], st["granted_left"]) == (0, 7)
    energy.charge(dev, "regenerate", False)  # all 3 from the grant
    assert _rows("energy_ledger", dev)[-1]["from_grant"] == 3
    assert energy.status(dev, False)["granted_left"] == 4


def test_a_charge_past_both_balances_is_429_and_writes_nothing(on, monkeypatch):
    monkeypatch.setattr(energy, "DAILY_UNITS", 8)
    dev = _dev()
    energy.charge(dev, "create", False)
    before = _counts()
    with pytest.raises(HTTPException) as exc_info:
        energy.charge(dev, "create", False)  # needs 5, 3 daily left, no grant
    assert exc_info.value.status_code == 429
    assert exc_info.value.detail["code"] == "no_energy"
    assert exc_info.value.detail["need"] == 5
    assert exc_info.value.detail["refill_at"] == energy.refill_at()
    assert _counts() == before
    # The cheaper call still fits in what is left.
    charge_id = energy.charge(dev, "regenerate", False)
    assert energy.status(dev, False)["daily_left"] == 0


def test_a_cap_429_from_the_slot_helper_writes_no_ledger_row(on, monkeypatch):
    monkeypatch.setattr(dependencies, "DAILY_CREATES", 1)
    dev = _dev()
    dependencies._take_build_slot(dev, "create", "create")
    assert len(_rows("energy_ledger", dev)) == 1
    assert store.count_builds_today(dev, "create") == 1
    with pytest.raises(HTTPException) as exc_info:
        dependencies._take_build_slot(dev, "create", "create")
    assert exc_info.value.detail["code"] == "daily_limit"
    assert len(_rows("energy_ledger", dev)) == 1


def test_a_refused_charge_never_burns_a_build_slot(on):
    dev = _dev()
    energy.charge(dev, "create", False)  # 2 of 7 left
    with pytest.raises(HTTPException) as exc_info:
        dependencies._take_build_slot(dev, "create", "import")  # 10 > 2
    assert exc_info.value.detail["code"] == "no_energy"
    assert store.count_builds_today(dev, "create") == 0
    with pytest.raises(HTTPException) as exc_info:
        dependencies._take_build_slot(dev, "rework", "regenerate")  # 3 > 2
    assert exc_info.value.detail["code"] == "no_energy"
    assert store.count_builds_today(dev, "rework") == 0


def test_the_global_stop_is_429_global_limit_for_the_next_device(on, monkeypatch):
    monkeypatch.setattr(energy, "DAILY_UNITS", 8)
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 8)
    first, second = _dev(), _dev()
    energy.charge(first, "create", False)  # global 5 of 8
    with pytest.raises(HTTPException) as exc_info:
        energy.charge(second, "create", False)  # 5 + 5 > 8
    assert exc_info.value.status_code == 429
    assert exc_info.value.detail == {"code": "global_limit", "refill_at": energy.refill_at()}
    assert _rows("energy_ledger", second) == []
    assert energy.status(second, False)["daily_left"] == 8
    # The first device still has daily units; what fits the budget still goes.
    assert energy.status(first, False)["daily_left"] == 3
    energy.charge(first, "regenerate", False)  # 5 + 3 = 8 fits
    with pytest.raises(HTTPException) as exc_info:
        energy.charge(_dev(), "regenerate", False)
    assert exc_info.value.detail["code"] == "global_limit"


def test_the_global_stop_lets_a_charge_that_exactly_fills_the_budget(on, monkeypatch):
    monkeypatch.setattr(energy, "DAILY_UNITS", 8)
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 8)
    dev = _dev()
    energy.charge(dev, "create", False)
    energy.charge(dev, "regenerate", False)  # 8 of 8
    assert store_energy.energy_global_today() == 8


def test_the_warning_relays_once_when_the_budget_crosses_the_line(on, monkeypatch):
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 10)  # line at 8
    sent, got = [], threading.Event()

    def fake_relay(text, prefix="Feature suggestion: "):
        sent.append((text, prefix))
        got.set()
    monkeypatch.setattr(suggest, "_relay_to_discord", fake_relay)

    a, b = _dev(), _dev()
    energy.charge(a, "create", False)  # 5, under the line
    assert sent == []
    energy.charge(b, "create", False)  # 10, crosses 8
    assert got.wait(2)
    energy._warn_thread.join(2)
    assert sent == [("Energy: 80% of today's global budget used (10 of 10 ⚡)", "")]
    # Nothing else fits today, so the budget stays past the line; the next
    # charge tomorrow starts below it again. A later charge on a bigger
    # budget does not repeat the line either.
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 20)  # line at 16; 10 -> 15 stays under
    energy.charge(_dev(), "create", False)
    energy._warn_thread.join(2)
    assert len(sent) == 1


def test_the_relay_keeps_its_suggestion_prefix_by_default(monkeypatch):
    posted = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setenv("SHADOW_DISCORD_WEBHOOK", "https://example.invalid/hook")
    monkeypatch.setattr(suggest.urllib.request, "urlopen",
                        lambda req, timeout=5: posted.append(req.data) or Resp())
    suggest._relay_to_discord("hello")
    suggest._relay_to_discord("Energy: x", prefix="")
    assert b"Feature suggestion: hello" in posted[0]
    assert b"\"content\": \"Energy: x\"" in posted[1]


# --- status ---

def test_the_owner_is_full_and_never_charged(on):
    for _ in range(5):
        energy.charge(OWNER, "import", True)
        dependencies._take_build_slot(OWNER, "create", "import")
    st = energy.status(OWNER, True)
    assert (st["daily_left"], st["daily_max"], st["granted_left"], st["owner"]) == (7, 7, 0, True)
    assert _rows("energy_ledger", OWNER) == []


def test_a_row_dated_yesterday_does_not_count_and_refill_is_next_midnight(on):
    dev = _dev()
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO energy_ledger (device, kind, units, from_grant, created_at)"
            " VALUES (?, 'create', 5, 0, ?)", (dev, yesterday))
    st = energy.status(dev, False)
    assert st["daily_left"] == 7
    assert st["prices"] == {**energy.PRICES, "say": 0} and st["last_grant"] is None
    assert st["spent_today"] == {"units": 0, "by_kind": {}}
    now = datetime.now(timezone.utc)
    at = datetime.fromisoformat(st["refill_at"])
    assert at.tzinfo is not None and (at.hour, at.minute, at.second) == (0, 0, 0)
    assert now < at <= now + timedelta(days=1)


def test_status_carries_the_last_grant(on):
    dev = _dev()
    energy.grant(OWNER, dev, "cat", 30, "first")
    gid = store_energy.energy_add_grant(dev, "cat", 60, "second", OWNER)
    last = energy.status(dev, False)["last_grant"]
    assert last["id"] == gid and last["amount"] == 60
    assert last["at"][:10] == datetime.now(timezone.utc).isoformat()[:10]
    assert energy.status(dev, False)["granted_left"] == 90


def test_prices_are_only_the_three_paid_kinds(on):
    assert REAL_PRICES == {"create": 50, "regenerate": 30, "import": 100}
    # A stray charge of a free kind is a loud error, never a silent spend.
    for kind in ("say", "phrases", "revoice", "explain", "word", "pick"):
        with pytest.raises(KeyError):
            energy.charge(_dev(), kind, False)


def test_status_prices_say_as_zero_for_old_builds(on):
    # Build 24 gates Say with canAfford(energy, "say") and falls back to a
    # price of 1 when the kind is missing, so after one island (5 of 7 here,
    # 5 of 5 in prod) it would lock Say. The status names it at 0, and
    # charge() still refuses it.
    dev = _dev()
    energy.charge(dev, "create", False)
    st = energy.status(dev, False)
    assert st["daily_left"] == 2 and st["prices"]["say"] == 0
    assert energy.status(OWNER, True)["prices"]["say"] == 0
    with pytest.raises(KeyError):
        energy.charge(dev, "say", False)


def test_free_slots_write_no_ledger_row(on):
    dev = _dev()
    dependencies._take_build_slot(dev, "create")  # phrases build
    dependencies._take_say_slot(dev)
    dependencies._take_use_slot(dev, "pick_sentences")
    assert _rows("energy_ledger", dev) == []
    assert energy.status(dev, False)["daily_left"] == 7
    assert [r["kind"] for r in _rows("builds", dev)] == ["create", "say", "pick_sentences"]
    # A failed free call gives its cap slot back, flag or no flag; the owner
    # took no slot, so nothing to give back.
    dependencies._refund_use_slot(dev, "pick_sentences")
    assert store.count_builds_today(dev, "pick_sentences") == 0
    dependencies._refund_use_slot(OWNER, "pick_sentences")
    assert _rows("builds", OWNER) == []


def test_status_carries_spent_today_by_kind(on):
    dev = _dev()
    assert energy.status(dev, False)["spent_today"] == {"units": 0, "by_kind": {}}
    energy.charge(dev, "create", False)
    assert energy.status(dev, False)["spent_today"] == {"units": 5, "by_kind": {"create": 5}}
    energy.grant(OWNER, dev, "cat", 10)
    charge_id = energy.charge(dev, "regenerate", False)
    assert energy.status(dev, False)["spent_today"] == {
        "units": 8, "by_kind": {"create": 5, "regenerate": 3}}
    # Net of refunds: the refunded kind drops out instead of showing 0.
    assert energy.refund(dev, charge_id)
    assert energy.status(dev, False)["spent_today"] == {"units": 5, "by_kind": {"create": 5}}
    assert energy.status(OWNER, True)["spent_today"] == {"units": 0, "by_kind": {}}


# --- routes ---

def test_grant_by_a_non_owner_is_403_unknown_handle_404_bad_amount_400(on):
    dev, name = _dev(), _name()
    user_profile.set_username(dev, name)
    with pytest.raises(HTTPException) as exc_info:
        _grant(_dev(), name, 30)
    assert (exc_info.value.status_code, exc_info.value.detail) == (403, {"code": "not_owner"})
    with pytest.raises(HTTPException) as exc_info:
        _get(_dev(), name)
    assert exc_info.value.status_code == 403
    with pytest.raises(HTTPException) as exc_info:
        _grant(OWNER, _name(), 30)
    assert (exc_info.value.status_code, exc_info.value.detail) == (404, {"code": "profile_not_found"})
    for bad in (0, 1001, -5):
        with pytest.raises(HTTPException) as exc_info:
            _grant(OWNER, name, bad)
        assert (exc_info.value.status_code, exc_info.value.detail) == (400, {"code": "bad_amount"})
    assert _rows("energy_grants", dev) == []


def test_the_owner_grants_by_handle_and_reads_the_target(on):
    dev, name = _dev(), _name()
    user_profile.set_username(dev, name.upper())
    energy.charge(dev, "create", False)
    out = _grant(OWNER, name, 60, "welcome")
    assert (out["daily_left"], out["granted_left"], out["owner"]) == (2, 60, False)
    row = _rows("energy_grants", dev)[0]
    assert (row["target_username"], row["amount"], row["note"], row["granted_by"]) == (
        name, 60, "welcome", OWNER)
    assert _get(OWNER, name.upper())["granted_left"] == 60
    assert _get(dev)["granted_left"] == 60
    assert _get(OWNER)["daily_left"] == 7 and _get(OWNER)["owner"] is True


def test_get_progress_carries_energy_only_when_on(on, monkeypatch):
    dev = _dev()
    assert _progress(dev)["energy"]["daily_left"] == 7
    monkeypatch.setattr(energy, "ON", False)
    assert "energy" not in _progress(dev)


def test_delete_owner_rows_drops_grants_and_anonymises_the_ledger(on):
    """The ledger rows stay, without the device, so today's global total
    (and so the stop and the 80% line) does not drop on a delete."""
    dev, other = _dev(), _dev()
    energy.grant(OWNER, dev, "cat", 10)
    energy.charge(dev, "create", False)
    energy.grant(OWNER, other, "dog", 10)
    store_energy.delete_owner_rows(dev)
    assert _rows("energy_ledger", dev) == [] and _rows("energy_grants", dev) == []
    assert len(_rows("energy_grants", other)) == 1
    assert [r["units"] for r in _rows("energy_ledger", store_energy.ENERGY_DELETED_DEVICE)] == [5]
    assert store_energy.energy_global_today() == 5


def test_grant_note_is_stripped_and_capped(on):
    dev, name = _dev(), _name()
    user_profile.set_username(dev, name)
    _grant(OWNER, name, 5, "  " + "n" * 300 + "  ")
    assert _rows("energy_grants", dev)[0]["note"] == "n" * 200


# --- refunds and races ---

def test_a_refund_nets_out_the_daily_grant_and_global_totals(on):
    dev = _dev()
    energy.grant(OWNER, dev, "cat", 10)
    energy.charge(dev, "create", False)  # 5 of 7 daily
    charge_id = energy.charge(dev, "create", False)  # 2 daily + 3 grant
    assert energy.refund(dev, charge_id)
    rows = _rows("energy_ledger", dev)
    assert [(r["kind"], r["units"], r["from_grant"]) for r in rows][-1] == ("create", -5, -3)
    st = energy.status(dev, False)
    assert (st["daily_left"], st["granted_left"]) == (2, 10)
    assert store_energy.energy_global_today() == 5


def test_refund_is_a_no_op_for_the_owner_flag_off_or_with_no_charge(on, monkeypatch):
    dev = _dev()
    assert not energy.refund(dev, 0)
    assert not energy.refund(OWNER, energy.charge(OWNER, "create", True))
    monkeypatch.setattr(energy, "ON", False)
    assert not energy.refund(dev, energy.charge(dev, "create", False))
    assert _rows("energy_ledger", dev) == [] and _rows("energy_ledger", OWNER) == []


def test_two_threads_cannot_both_spend_the_last_unit(on, monkeypatch):
    monkeypatch.setattr(energy, "DAILY_UNITS", 3)
    dev = _dev()
    gate = threading.Barrier(2)
    results: list[str] = []

    def spend():
        gate.wait()
        try:
            energy.charge(dev, "regenerate", False)
            results.append("ok")
        except HTTPException as exc:
            results.append(exc.detail["code"])
    threads = [threading.Thread(target=spend) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert sorted(results) == ["no_energy", "ok"]
    assert [r["units"] for r in _rows("energy_ledger", dev)] == [3]


def _explain_word(dev, word="猫"):
    return asyncio.run(words_r.explain_word(
        word=word, sentence_ja=f"{word}がいる。", authorization=AUTH, x_shadow_device=dev))


def _explain_chat(dev, question="why?"):
    body = words_r.ExplainChatBody(sentence_ja="猫がいる。", question=question)
    return asyncio.run(words_r.explain_chat(body, authorization=AUTH, x_shadow_device=dev))


def test_a_failed_explain_word_leaves_the_balance_unchanged(on, monkeypatch):
    dev = _dev()
    monkeypatch.setattr(main.explain, "word_context", lambda *a, **k: "")
    for _ in range(3):
        assert _explain_word(dev) == {"context": ""}
    assert energy.status(dev, False)["daily_left"] == 7
    assert store.count_builds_today(dev, "explain_word") == 0
    assert store_energy.energy_global_today() == 0


def test_a_good_explain_word_is_free(on, monkeypatch):
    dev = _dev()
    monkeypatch.setattr(main.explain, "word_context", lambda *a, **k: "subject")
    assert _explain_word(dev) == {"context": "subject"}
    assert _explain_word(dev) == {"context": "subject"}  # cache hit, no slot
    assert _rows("energy_ledger", dev) == []
    assert energy.status(dev, False)["daily_left"] == 7
    assert store.count_builds_today(dev, "explain_word") == 1


def test_a_failed_explain_chat_leaves_the_balance_unchanged(on, monkeypatch):
    dev = _dev()
    monkeypatch.setattr(main.explain, "chat_answer", lambda *a, **k: "")
    for _ in range(3):
        assert _explain_chat(dev) == {}
    assert energy.status(dev, False)["daily_left"] == 7
    assert store.count_builds_today(dev, "explain") == 0
    assert store_energy.energy_global_today() == 0


def test_a_good_explain_chat_is_free(on, monkeypatch):
    dev = _dev()
    monkeypatch.setattr(main.explain, "chat_answer", lambda *a, **k: '{"summary": "a cat"}')
    assert _explain_chat(dev) == {"summary": "a cat"}
    assert _explain_chat(dev) == {"summary": "a cat"}  # cache hit, no slot
    assert _rows("energy_ledger", dev) == []
    assert energy.status(dev, False)["daily_left"] == 7
    assert store.count_builds_today(dev, "explain") == 1


def test_the_warning_fires_once_a_day_even_after_a_refund_dips_under(on, monkeypatch):
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 10)  # line at 8
    sent = []
    monkeypatch.setattr(energy, "_relay_warning", sent.append)
    a, b = _dev(), _dev()
    energy.charge(a, "create", False)
    charge_id = energy.charge(b, "create", False)  # 10, crosses 8
    energy._warn_thread.join(2)
    assert len(sent) == 1
    assert energy.refund(b, charge_id)  # back to 5
    energy._warn_thread = None
    energy.charge(_dev(), "create", False)  # 10 again
    assert energy._warn_thread is None and len(sent) == 1


# --- flag off: nothing changes ---

def test_flag_off_charge_writes_nothing_and_the_route_says_off(monkeypatch):
    monkeypatch.setattr(energy, "ON", False)
    dev = _dev()
    energy.charge(dev, "import", False)
    for _ in range(3):
        energy.charge(dev, "create", False)  # would be no_energy with the flag on
    assert _rows("energy_ledger", dev) == []
    assert _get(dev) == {"on": False}
    monkeypatch.setattr(dependencies, "OWNER_DEVICE", OWNER)
    name = _name()
    user_profile.set_username(dev, name)
    assert _get(OWNER, name) == {"on": False}
    assert _grant(OWNER, name, 30) == {"on": False}
    assert _rows("energy_grants", dev) == []
    with pytest.raises(HTTPException) as exc_info:
        _grant(_dev(), name, 30)
    assert exc_info.value.status_code == 403


def test_flag_off_the_slot_helpers_and_progress_behave_as_before(monkeypatch):
    """With the flag off a charged slot call is byte-identical to an
    uncharged one: the same builds row, no other table touched, the same
    429 at the cap, and progress has no energy key."""
    monkeypatch.setattr(energy, "ON", False)
    monkeypatch.setattr(dependencies, "DAILY_CREATES", 1)
    dev = _dev()
    before = _counts()
    dependencies._take_build_slot(dev, "create", "import")
    dependencies._take_use_slot(dev, "explain")
    after = _counts()
    assert after == {**before, "builds": before["builds"] + 2}
    assert [r["kind"] for r in _rows("builds", dev)] == ["create", "explain"]
    with pytest.raises(HTTPException) as exc_info:
        dependencies._take_build_slot(dev, "create", "import")
    assert exc_info.value.detail == {"code": "daily_limit", "limit": 1, "kind": "create"}
    assert _counts() == after
    snap = _progress(dev)
    assert "energy" not in snap
    assert set(snap) == set(_progress(_dev()))


# --- accrual: +25 a UTC day, capped at 50, granted stays apart ---

@pytest.fixture
def clock(monkeypatch):
    """store._now() pinned to a fixed UTC day that tests can move forward."""
    state = {"day": datetime(2031, 3, 1, 9, 30, tzinfo=timezone.utc)}
    monkeypatch.setattr(store, "_now", lambda: state["day"].isoformat(timespec="seconds"))

    def advance(days):
        state["day"] += timedelta(days=days)
    return advance


@pytest.fixture
def real(monkeypatch):
    monkeypatch.setattr(energy, "ON", True)
    monkeypatch.setattr(energy, "DAILY_UNITS", 100)
    monkeypatch.setattr(energy, "REFILL_UNITS", 25)
    monkeypatch.setattr(energy, "WELCOME_GRANT", 0)
    monkeypatch.setattr(energy, "PRICES", REAL_PRICES)
    monkeypatch.setattr(energy, "GLOBAL_DAILY_UNITS", 10**6)


def _left(dev):
    st = energy.status(dev, False)
    return st["daily_left"], st["granted_left"]


def test_day_zero_a_new_device_starts_at_100_and_can_make_two_islands(real, clock):
    dev = _dev()
    st = energy.status(dev, False)
    assert (st["daily_left"], st["daily_max"], st["refill_amount"]) == (100, 100, 25)
    energy.charge(dev, "create", False)
    energy.charge(dev, "create", False)
    assert _left(dev) == (0, 0)


def test_four_idle_days_after_an_island_make_two_islands(real, clock):
    dev = _dev()
    energy.charge(dev, "create", False)  # 100 -> 50
    energy.charge(dev, "create", False)  # 50 -> 0
    clock(1)
    assert _left(dev) == (25, 0)
    with pytest.raises(HTTPException) as exc_info:
        energy.charge(dev, "create", False)
    assert exc_info.value.detail["code"] == "no_energy"
    clock(1)
    assert _left(dev) == (50, 0)
    clock(2)
    assert _left(dev) == (100, 0)
    energy.charge(dev, "create", False)
    energy.charge(dev, "create", False)
    assert _left(dev) == (0, 0)


def test_many_idle_days_cap_at_100(real, clock):
    dev = _dev()
    energy.charge(dev, "regenerate", False)  # 70 left
    assert _left(dev) == (70, 0)
    clock(400)
    assert _left(dev) == (100, 0)


def test_spend_then_refill_accrues_from_the_remainder(real, clock):
    dev = _dev()
    energy.charge(dev, "import", False)  # 100 -> 0
    clock(1)
    with pytest.raises(HTTPException):
        energy.charge(dev, "regenerate", False)  # 25 < 30 and no grant
    assert _left(dev) == (25, 0)


def test_spend_then_refill_with_a_partial_balance(real, clock):
    dev = _dev()
    energy.charge(dev, "regenerate", False)  # 100 -> 70
    clock(1)
    assert _left(dev) == (95, 0)
    energy.charge(dev, "regenerate", False)  # 95 -> 65
    clock(1)
    assert _left(dev) == (90, 0)


def test_granted_is_untouched_by_the_refill_and_the_cap(real, clock):
    dev = _dev()
    energy.grant(OWNER, dev, "cat", 300)
    energy.charge(dev, "import", False)  # 100 daily
    energy.charge(dev, "import", False)  # 100 grant
    assert _left(dev) == (0, 200)
    clock(30)
    assert _left(dev) == (100, 200)
    energy.charge(dev, "create", False)  # daily first
    assert _left(dev) == (50, 200)


def test_a_refund_returns_the_daily_part_up_to_the_cap(real, clock):
    dev = _dev()
    charge_id = energy.charge(dev, "create", False)
    assert energy.refund(dev, charge_id)
    assert _left(dev) == (100, 0)


def test_out_of_order_build_refunds_keep_both_buckets_and_bill_success(real):
    dev = _dev()
    energy.grant(OWNER, dev, "cat", 100)
    successful = dependencies._take_build_slot(dev, "create", "create")
    free = dependencies._take_build_slot(dev, "create", "create")
    grant = dependencies._take_build_slot(dev, "create", "create")
    assert _left(dev) == (0, 50)

    dependencies._refund_build_slot(dev, free)
    assert _left(dev) == (50, 50)
    dependencies._refund_build_slot(dev, grant)
    dependencies._refund_build_slot(dev, free)
    assert _left(dev) == (50, 100)
    assert [row["id"] for row in _rows("builds", dev)] == [successful.id]
    assert [row["refund_for"] for row in _rows("energy_ledger", dev) if row["units"] < 0] == [
        free.charge_id, grant.charge_id,
    ]


def test_charge_refund_is_limited_to_the_charged_device(real):
    dev = _dev()
    charge_id = energy.charge(dev, "create", False)
    assert not energy.refund(_dev(), charge_id)
    assert _left(dev) == (50, 0)


# --- the welcome gift ---

def test_welcome_is_given_once_into_the_granted_bucket(real, monkeypatch):
    monkeypatch.setattr(energy, "WELCOME_GRANT", 50)
    dev = _dev()
    assert _left(dev) == (100, 50)
    assert _left(dev) == (100, 50)  # a second status call or a retry
    energy.charge(dev, "create", False)
    assert _left(dev) == (50, 50)
    assert [(r["amount"], r["note"]) for r in _rows("energy_grants", dev)] == [(50, "welcome")]


def test_welcome_survives_the_refill_and_is_spent_after_daily(real, clock, monkeypatch):
    monkeypatch.setattr(energy, "WELCOME_GRANT", 50)
    dev = _dev()
    energy.charge(dev, "import", False)  # all 100 daily
    energy.charge(dev, "create", False)  # all 50 from the welcome gift
    assert _left(dev) == (0, 0)
    energy.grant(OWNER, dev, "cat", 20)
    clock(10)
    assert _left(dev) == (100, 20)
    energy.charge(dev, "import", False)  # 100 daily
    assert _left(dev) == (0, 20)



def test_welcome_is_not_repaid_after_an_energy_call_by_charge_first(real, monkeypatch):
    monkeypatch.setattr(energy, "WELCOME_GRANT", 50)
    dev = _dev()
    energy.charge(dev, "create", False)  # no status call before it
    energy.status(dev, False)
    assert len(_rows("energy_grants", dev)) == 1
    assert energy.status(OWNER, True)["granted_left"] == 0
    assert _rows("energy_grants", OWNER) == []

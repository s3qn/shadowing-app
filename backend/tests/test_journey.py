"""User journeys: ingest, the dashboard's sums and its key."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import journey
import main
import middleware

H = {"Authorization": "Bearer test-token", "X-Shadow-Device": "aaaa1111-0000"}
INSTALL = "aaaa1111-0000-4000-8000-000000000001"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(journey, "DB_PATH", tmp_path / "journey.db")
    monkeypatch.setattr(journey, "_counts", {})
    monkeypatch.setattr(middleware, "REQUIRE_SIGNIN", False)
    journey.init()


def _ms(dt):
    return int(dt.timestamp() * 1000)


def _batch(install, session, events, start=None):
    start = start or journey._now() - timedelta(minutes=10)
    return journey.Batch(install=install, session=session, app_version="1.1.0", platform="ios", events=[
        journey.Event(seq=i, kind=k, name=n, detail=d, t=_ms(start + timedelta(seconds=s)))
        for i, (s, k, n, d) in enumerate(events)
    ])


def test_record_dedupes_a_resent_batch():
    b = _batch(INSTALL, "sess000001", [(0, "session_start", "start", ""), (1, "screen", "/", "")])
    assert journey.record("dev-1", b) == 2
    assert journey.record("dev-1", b) == 0


def test_record_drops_unknown_kinds_and_bad_names():
    b = _batch(INSTALL, "sess000001", [(0, "hack", "x", ""), (1, "screen", "<script>", ""), (2, "screen", "/", "")])
    assert journey.record("dev-1", b) == 1


def test_record_refuses_a_bad_install():
    with pytest.raises(Exception):
        journey.record("dev-1", _batch("NOT AN ID", "sess000001", [(0, "screen", "/", "")]))


def test_daily_cap(monkeypatch):
    monkeypatch.setattr(journey, "DAILY_CAP", 3)
    b = _batch(INSTALL, "sess000001", [(i, "screen", f"/s{i}", "") for i in range(5)])
    assert journey.record("dev-1", b) == 3


def test_wrong_client_clock_is_replaced():
    far = journey._now() - timedelta(days=400)
    journey.record("dev-1", _batch(INSTALL, "sess000001", [(0, "screen", "/", "")], start=far))
    ov = journey.overview(30)
    assert ov["totals"]["installs"] == 1


def _two_people():
    old = journey._now() - timedelta(days=5)
    # A left on the mic step five days ago.
    journey.record("dev-a", _batch(INSTALL, "sessA00001", [
        (0, "session_start", "start", ""), (0, "screen", "/onboarding#welcome", ""),
        (8, "screen", "/onboarding#learn", ""), (20, "screen", "/onboarding#mic", ""),
        (25, "error", "api", "500 /shadow/x"), (60, "session_end", "background", ""),
    ], start=old))
    # B went all the way to the first practice, just now.
    b_install = "bbbb2222-0000-4000-8000-000000000002"
    journey.record("user_b", _batch(b_install, "sessB00001", [
        (0, "session_start", "start", ""), (0, "screen", "/onboarding#welcome", ""),
        (5, "screen", "/onboarding#start", ""), (9, "step", "home", ""), (10, "screen", "/", ""),
        (30, "step", "practice", ""), (31, "screen", "/island/[id]", ""),
    ]))
    return b_install


def test_overview_funnel_counts_skipped_steps_as_reached():
    _two_people()
    ov = journey.overview(30)
    f = {r["key"]: r for r in ov["funnel"]}
    assert f["open"]["reached"] == 2
    assert f["welcome"]["reached"] == 2
    # B skipped account..goal but got further, so it counts there too.
    assert f["mic"]["reached"] == 2
    assert f["goal"]["reached"] == 1 and f["goal"]["lost"] == 1
    assert f["practice"]["reached"] == 1
    assert f["levelup"]["reached"] == 0


def test_overview_names_the_screen_people_left_on():
    _two_people()
    ov = journey.overview(30)
    mic = next(s for s in ov["screens"] if s["name"] == "/onboarding#mic")
    assert mic["gone"] == 1 and mic["exits"] == 1
    assert mic["median_s"] == 40.0  # until the session_end
    assert ov["screens"][0]["name"] == "/onboarding#mic"
    assert ov["totals"]["gone"] == 1
    err = ov["errors"][0]
    assert err["screen"]["name"] == "/onboarding#mic" and err["installs"] == 1


def test_timeline_splits_on_the_session_id_only():
    start = journey._now() - timedelta(hours=3)
    # 40 minutes on one screen in one session stays one session.
    journey.record("dev-a", _batch(INSTALL, "sessA00001", [
        (0, "screen", "/", ""), (10, "screen", "/podcast", ""), (2410, "session_end", "background", ""),
    ], start=start))
    journey.record("dev-a", _batch(INSTALL, "sessA00002", [(0, "screen", "/", "")], start=start + timedelta(hours=2)))
    tl = journey.timeline(INSTALL)
    assert len(tl["sessions"]) == 2
    assert [v["name"] for v in tl["sessions"][0]["screens"]] == ["/", "/podcast"]
    assert tl["sessions"][0]["screens"][0]["dwell_s"] == 10.0
    assert tl["sessions"][0]["screens"][1]["dwell_s"] == 2400.0


def test_delete_owner_takes_the_phone_install_with_no_signed_in_rows():
    journey.record("aaaa1111-0000", _batch(INSTALL, "sessA00001", [(0, "screen", "/onboarding#welcome", "")]))
    journey.delete_owner("user_a", INSTALL)
    assert journey.overview(30)["totals"]["installs"] == 0


def test_delete_owner_takes_the_rows_from_before_sign_in():
    journey.record("dev-a", _batch(INSTALL, "sessA00001", [(0, "screen", "/onboarding#welcome", "")]))
    journey.record("user_a", _batch(INSTALL, "sessA00002", [(0, "screen", "/", "")]))
    journey.delete_owner("user_a")
    assert journey.overview(30)["totals"]["installs"] == 0


def test_post_route_stores():
    c = TestClient(main.app)
    body = {"install": INSTALL, "session": "sess000001", "events": [
        {"seq": 0, "kind": "screen", "name": "/", "t": _ms(journey._now())}]}
    r = c.post("/shadow/journey", json=body, headers=H)
    assert r.status_code == 200 and r.json() == {"stored": 1}
    assert c.post("/shadow/journey", json=body).status_code == 401


def test_dashboard_is_404_without_a_key(monkeypatch):
    monkeypatch.delenv("SHADOW_JOURNEY_KEY", raising=False)
    c = TestClient(main.app)
    assert c.get(journey.DASH).status_code == 404
    assert c.get(journey.DASH + "/data", headers={"X-Journey-Key": ""}).status_code == 404


def test_dashboard_key(monkeypatch):
    monkeypatch.setenv("SHADOW_JOURNEY_KEY", "s3cret-key")
    _two_people()
    c = TestClient(main.app)
    page = c.get(journey.DASH)
    assert page.status_code == 200 and "User journeys" in page.text
    assert "script-src 'unsafe-inline'" in page.headers["content-security-policy"]
    assert c.get(journey.DASH + "/data", headers={"X-Journey-Key": "nope"}).status_code == 403
    r = c.get(journey.DASH + "/data", headers={"X-Journey-Key": "s3cret-key"})
    assert r.status_code == 200 and r.json()["totals"]["installs"] == 2
    u = c.get(f"{journey.DASH}/user/{INSTALL}", headers={"X-Journey-Key": "s3cret-key"})
    assert u.status_code == 200 and u.json()["sessions"][0]["screens"][-1]["name"] == "/onboarding#mic"
    assert c.get(journey.DASH + "/screens/home.jpg").status_code == 200
    assert c.get(journey.DASH + "/screens/..%2Fjourney.html").status_code == 404


def test_errors_on_different_screens_stay_apart():
    journey.record("dev-a", _batch(INSTALL, "sessA00001", [
        (0, "screen", "/", ""), (1, "error", "api", "500 /shadow/x"),
        (2, "screen", "/settings", ""), (3, "error", "api", "500 /shadow/x"),
    ]))
    rows = journey.overview(30)["errors"]
    assert sorted(r["screen"]["name"] for r in rows) == ["/", "/settings"]


def test_server_wide_cap(monkeypatch):
    monkeypatch.setattr(journey, "SERVER_DAILY_CAP", 2)
    other = "cccc3333-0000-4000-8000-000000000003"
    assert journey.record("dev-a", _batch(INSTALL, "sessA00001", [(0, "screen", "/", "")])) == 1
    assert journey.record("dev-c", _batch(other, "sessC00001", [(0, "screen", "/", ""), (1, "screen", "/x", "")])) == 1


def test_post_works_before_sign_in_when_sign_in_is_required(monkeypatch):
    monkeypatch.setattr(middleware, "REQUIRE_SIGNIN", True)
    c = TestClient(main.app)
    body = {"install": INSTALL, "session": "sess000001", "events": [
        {"seq": 0, "kind": "screen", "name": "/onboarding#welcome", "t": _ms(journey._now())}]}
    assert c.post("/shadow/journey", json=body, headers=H).status_code == 200
    # Only this route: everything else still needs a signed-in user.
    assert c.get("/shadow/progress", headers=H).status_code == 401
    assert c.post("/shadow/journey", json=body, headers={**H, "X-Shadow-Device": "nope"}).status_code == 401


def test_ingest_prunes_expired_rows_without_a_restart(monkeypatch):
    old = journey._now() - timedelta(days=journey.KEEP_DAYS - 1)
    journey.record("dev-a", _batch(INSTALL, "sessA00001", [(0, "screen", "/", "")], start=old))
    monkeypatch.setattr(journey, "KEEP_DAYS", 10)
    monkeypatch.setattr(journey, "_pruned_at", [0.0])
    journey.record("dev-a", _batch(INSTALL, "sessA00002", [(0, "screen", "/settings", "")]))
    tl = journey.timeline(INSTALL)
    assert [v["name"] for s in tl["sessions"] for v in s["screens"]] == ["/settings"]

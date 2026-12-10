"""The Android waitlist page and the account deletion page Google Play needs."""

import re

import pytest
from fastapi.testclient import TestClient

import main
import store
import waitlist

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    store.init()
    with store.connect() as conn:
        conn.execute("DELETE FROM waitlist")
    monkeypatch.setattr(waitlist, "_hits", {})
    monkeypatch.setattr(waitlist, "_day", ["", 0])


def _join(follow=False, ip="203.0.113.7", **form):
    data = {"email": "kai@example.com", "lang": "ja", "source": "", **form}
    return client.post("/shadow/android", data=data, headers={"cf-connecting-ip": ip},
                       follow_redirects=follow)


def test_pages_are_public_and_self_contained():
    for path in ("/shadow/android", "/shadow/delete-account"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert resp.headers["content-type"].startswith("text/html")
        assert "<script" not in resp.text
        assert "\u2014" not in resp.text
        assert "prefers-color-scheme" in resp.text
        assert not re.findall(r"(?:src|href)=[\"'](https?://[^\"']*)", resp.text)


def test_only_the_waitlist_page_may_post_a_form():
    assert "form-action 'self'" in client.get("/shadow/android").headers["content-security-policy"]
    for path in ("/shadow/privacy", "/shadow/delete-account", "/shadow/"):
        assert "form-action 'none'" in client.get(path).headers["content-security-policy"], path


def test_form_lists_the_launch_languages_and_keeps_the_source():
    body = client.get("/shadow/android?source=ios").text
    assert '<option value="ja">Japanese</option>' in body
    assert '<option value="other">' in body
    assert 'name="source" value="ios"' in body
    assert "{{" not in body
    hostile = client.get('/shadow/android?source="><b>x').text
    assert "<b>x" not in hostile


def test_join_stores_one_row_and_redirects():
    resp = _join(tester="yes", source="ios")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/shadow/android?joined=t"
    assert waitlist.rows() == [
        {"email": "kai@example.com", "lang": "ja", "tester": 1, "source": "ios",
         "created_at": waitlist.rows()[0]["created_at"]}
    ]
    page = _join(follow=True, email="Mia@Example.com ").text
    assert "You are on the list" in page
    assert "test group" not in page
    assert "<form" not in page
    assert [r["email"] for r in waitlist.rows()] == ["kai@example.com", "mia@example.com"]


def test_signing_up_again_updates_without_losing_the_tester_flag():
    _join(tester="yes", source="ios")
    first = waitlist.rows()[0]["created_at"]
    _join(lang="es", source="reddit")
    (row,) = waitlist.rows()
    assert (row["lang"], row["tester"], row["source"], row["created_at"]) == ("es", 1, "ios", first)
    assert [r["email"] for r in waitlist.rows(testers_only=True)] == ["kai@example.com"]


@pytest.mark.parametrize("email", ["", "no-at-sign", "a@b", "x@y.c", "<a>@b.com", "a@b.com\nBcc: c@d.com"])
def test_bad_email_is_refused_and_not_stored(email):
    resp = _join(email=email)
    assert resp.status_code == 400
    assert "does not look right" in resp.text
    assert waitlist.rows() == []


def test_unknown_language_becomes_other():
    _join(lang="klingon")
    assert waitlist.rows()[0]["lang"] == "other"


def test_honeypot_looks_like_success_but_stores_nothing():
    resp = _join(website="http://spam.example")
    assert resp.status_code == 303
    assert waitlist.rows() == []


def test_rate_limit_per_address_and_per_day(monkeypatch):
    for i in range(waitlist.RATE_LIMIT):
        assert _join(email=f"p{i}@example.com").status_code == 303
    busy = _join(email="late@example.com")
    assert busy.status_code == 429
    assert "try again in an hour" in busy.text
    assert _join(email="other@example.com", ip="198.51.100.2").status_code == 303
    monkeypatch.setattr(waitlist, "DAILY_CAP", len(waitlist.rows()))
    assert _join(email="new@example.com", ip="192.0.2.9").status_code == 429


def test_oversized_body_is_refused():
    resp = client.post("/shadow/android", content=b"email=" + b"a" * 5000,
                       headers={"content-type": "application/x-www-form-urlencoded"})
    assert resp.status_code == 413
    assert waitlist.rows() == []


def test_export_is_csv(capsys):
    _join(tester="yes")
    _join(email="no@example.com")
    assert waitlist._export(["--testers"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "email,lang,tester,source,created_at"
    assert len(out) == 2 and out[1].startswith("kai@example.com,ja,1,web,")


def test_delete_page_matches_what_account_deletion_does():
    body = client.get("/shadow/delete-account").text
    for needle in ("Settings &gt; Delete account", "sean@larch-networks.com", "30 days", "anonymous record"):
        assert needle in body
    assert "/shadow/delete-account" in client.get("/shadow/privacy").text


def test_guard_still_closes_everything_else():
    assert client.post("/shadow/android/x").status_code in (401, 404, 405)
    assert client.get("/shadow/islands").status_code == 401

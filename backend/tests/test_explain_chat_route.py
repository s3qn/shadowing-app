"""Tests for the /shadow/explain-chat route in main.py: specifically the
sqlite cache lookup for a thread's opening turn. Calls the route function
directly (it is a plain async def) rather than through TestClient, same
reasoning as test_register_route.py: no server, no network needed.
"""

import asyncio

import pytest

import main
from routers import words as words_r
import config
import store


@pytest.fixture(autouse=True)
def _init_db():
    store.init()


AUTH = f"Bearer {config.SHADOW_TOKEN}"


def test_explain_chat_corrupt_cache_row_is_treated_as_a_miss(monkeypatch):
    # A row that predates a field rename, or a partial write, leaves JSON
    # sqlite cannot parse. That used to bubble up as a 500 instead of just
    # falling through to a fresh answer.
    store.set_explain_answer("公園を歩きます。", ["歩きます"], "explain this test route", "{not valid json")

    monkeypatch.setattr(
        main.explain, "chat_answer", lambda *a, **k: '{"summary": "fresh answer"}'
    )

    body = words_r.ExplainChatBody(
        sentence_ja="公園を歩きます。", sentence_en="I walk in the park.",
        marked=["歩きます"], question="explain this test route", history=[],
    )

    result = asyncio.run(words_r.explain_chat(body, authorization=AUTH, x_shadow_device="0123456789abcdef"))

    assert result == {"summary": "fresh answer"}


def test_explain_chat_corrupt_cache_row_is_overwritten_with_the_fresh_answer(monkeypatch):
    store.set_explain_answer("公園を歩きます。", ["歩きます"], "explain this test route", "{not valid json")

    monkeypatch.setattr(
        main.explain, "chat_answer", lambda *a, **k: '{"summary": "fresh answer"}'
    )

    body = words_r.ExplainChatBody(
        sentence_ja="公園を歩きます。", sentence_en="I walk in the park.",
        marked=["歩きます"], question="explain this test route", history=[],
    )
    asyncio.run(words_r.explain_chat(body, authorization=AUTH, x_shadow_device="0123456789abcdef"))

    assert store.get_explain_answer("公園を歩きます。", ["歩きます"], "explain this test route") == (
        '{"summary": "fresh answer"}'
    )


def _ask(monkeypatch, question: str, answer: str, native: str = "he") -> tuple[dict, list]:
    calls = []

    def fake(*a, **k):
        calls.append(k)
        return '{"summary": "fresh in ' + k["answer"] + '"}'

    monkeypatch.setattr(main.explain, "chat_answer", fake)
    body = words_r.ExplainChatBody(
        sentence_ja="一文だけの実験だよ。", marked=["実験"], question=question,
        language="ja", native=native, answer=answer,
    )
    out = asyncio.run(words_r.explain_chat(body, authorization=AUTH, x_shadow_device="0123456789abcdef"))
    return out, calls


def test_explain_chat_answers_in_the_interface_language_and_caches_per_language(monkeypatch):
    q = "explain lang route per language"
    out, calls = _ask(monkeypatch, q, "en")
    assert out == {"summary": "fresh in en"} and calls[0]["answer"] == "en"
    # A Hebrew interface never gets the English row, and the other way round.
    out, calls = _ask(monkeypatch, q, "he")
    assert out == {"summary": "fresh in he"} and len(calls) == 1
    out, calls = _ask(monkeypatch, q, "en")
    assert out == {"summary": "fresh in en"} and calls == []


def test_explain_chat_old_client_without_answer_uses_understood_language(monkeypatch):
    out, calls = _ask(monkeypatch, "explain lang route old client", "", native="he")
    assert calls[0]["answer"] == "he"


def test_explain_chat_ignores_rows_from_the_old_understood_language_key(monkeypatch):
    # Rows keyed "he:<question>" came from the weak prompt and can hold a
    # Japanese answer, so they must not be served.
    q = "explain lang route old key"
    store.set_explain_answer("一文だけの実験だよ。", ["実験"], f"he:{q}", '{"summary": "実験です"}')
    out, calls = _ask(monkeypatch, q, "he")
    assert out == {"summary": "fresh in he"} and len(calls) == 1

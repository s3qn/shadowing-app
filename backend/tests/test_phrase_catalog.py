"""Tests for the phrase catalogue and the phrase-island routes. No models or
network: voices.speak and generate.translate_lines are monkeypatched."""

import asyncio
import json
import re
import uuid
from pathlib import Path

import pytest
from fastapi import BackgroundTasks, HTTPException

import main
from tts_registry import Render
from routers import phrases as phrases_r
from routers import create as create_r
import config
import phrase_catalog
import store

AUTH = f"Bearer {config.SHADOW_TOKEN}"
DEV = "dddddddd-0000-4000-8000-000000000004"
JA_VOICE = 2  # not the default voice, so the live build path runs
ES_VOICE = 10011


@pytest.fixture(autouse=True)
def _init_db(monkeypatch, tmp_path):
    # A fresh device per test: a repeat pick on one device returns the old island.
    # A fresh data dir too: _post runs the real build, which saves a shared
    # phrase render that would turn a later test's build into a copy.
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    global DEV
    DEV = f"dddddddd-0000-4000-8000-{uuid.uuid4().hex[:12]}"
    store.init()


async def _fake_speak(text, speaker, speed=1.0):
    return b"RIFF", [], 1.0, ""


async def _fake_render(text, speaker, device="", speed=1.0):
    return Render(b"RIFF", 1.0, voice=speaker)


@pytest.fixture
def fakes(monkeypatch):
    monkeypatch.setattr(main.voices, "speak", _fake_speak)
    monkeypatch.setattr(main.voices, "render", _fake_render)
    calls = []

    def fake_translate(texts, language, native):
        calls.append((list(texts), language, native))
        return [f"he{i}" for i in range(len(texts))]

    monkeypatch.setattr(main.generate, "translate_lines", fake_translate)

    monkeypatch.setattr(main.segment, "align", lambda *a, **k: [])
    monkeypatch.setattr(main.latin, "align", lambda *a, **k: [])
    monkeypatch.setattr(main.transcribe, "transcribe", lambda *a, **k: {"ok": True, "words": []})
    return calls


def _post(topic="greetings", speaker=JA_VOICE, language="ja", native="en"):
    background = BackgroundTasks()
    out = asyncio.run(phrases_r.import_phrases(
        background, topic=topic, speaker=speaker, language=language, native=native,
        authorization=AUTH, x_shadow_device=DEV,
    ))
    for task in background.tasks:
        asyncio.run(task.func(*task.args, **task.kwargs))
    return out


@pytest.mark.parametrize("lang", ["ja", "es", "en"])
def test_catalogue_complete(lang):
    cat = phrase_catalog.catalog(lang)
    assert len(cat["topics"]) == 8
    for topic in cat["topics"]:
        entries = phrase_catalog.phrases(lang, topic["id"])
        assert topic["count"] == len(entries)
        assert all(e["text"].strip() for e in entries)
        if lang != "en":
            assert all(e.get("en", "").strip() for e in entries)


DATA = Path(phrase_catalog.__file__).parent / "phrase_data"
KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def test_split_data_is_valid():
    topics = json.loads((DATA / "topics.json").read_text())
    cats = json.loads((DATA / "categories.json").read_text())
    cat_ids = [c["id"] for c in cats]
    assert len(set(cat_ids)) == len(cat_ids)
    for c in cats:
        assert c["title"] and c["titleHe"] and isinstance(c["order"], int)
    ids = [t["id"] for t in topics]
    assert len(set(ids)) == len(ids)
    for t in topics:
        assert KEBAB.match(t["id"])
        assert t["category"] in cat_ids
        assert t["title"] and t["titleHe"]
        assert isinstance(t["keywords"], list) and isinstance(t["keywordsHe"], list)
        for lang in ("ja", "es", "en"):
            entries = json.loads((DATA / lang / f"{t['id']}.json").read_text())
            texts = [e["text"] for e in entries]
            assert all(x.strip() for x in texts)
            assert len(set(texts)) == len(texts)
    for lang in ("ja", "es", "en"):
        stems = {f.stem for f in (DATA / lang).glob("*.json")}
        assert stems == set(ids)


UI_LANGS = ("he", "fr", "pt", "de", "es", "zh", "ko", "ja", "ar")


def test_every_topic_and_category_is_titled_in_every_ui_language():
    # ET-31: Phrases kept English titles in every interface language but Hebrew.
    for path in ("topics.json", "categories.json"):
        for row in json.loads((DATA / path).read_text()):
            for ui in UI_LANGS:
                field = f"title{ui.capitalize()}"
                assert row.get(field, "").strip(), f"{path} {row['id']} has no {field}"


@pytest.mark.parametrize("ui", UI_LANGS)
def test_catalog_titles_follow_the_ui_language(ui):
    topics = json.loads((DATA / "topics.json").read_text())
    want = {t["id"]: t[f"title{ui.capitalize()}"] for t in topics}
    out = phrase_catalog.catalog("ja", ui)
    assert out["topics"]
    for t in out["topics"]:
        assert t["title"] == want[t["id"]]
        # The Hebrew gloss under another interface language is still sent.
        assert t["titleHe"]
    cats = {c["id"]: c[f"title{ui.capitalize()}"] for c in json.loads((DATA / "categories.json").read_text())}
    assert all(c["title"] == cats[c["id"]] for c in out["categories"])


def test_unknown_ui_language_falls_back_to_english():
    out = phrase_catalog.catalog("ja", "it")
    assert out["topics"][0]["title"] == "Greetings"


def test_search_finds_a_topic_by_its_title_in_any_ui_language():
    assert ids(phrase_catalog.search("es", "ja", "買い物"))[0] == "shopping"
    assert ids(phrase_catalog.search("ja", "de", "einkaufen"))[0] == "shopping"
    assert ids(phrase_catalog.search("ja", "ar", "التسوق"))[0] == "shopping"


def test_island_title_stays_in_the_understood_language():
    # The island title follows `native` (English or Hebrew only), not the UI.
    assert phrase_catalog.title("shopping", "en") == "Shopping"
    assert phrase_catalog.title("shopping", "he") != "Shopping"


def test_catalog_has_category_fields():
    cat = phrase_catalog.catalog("ja")
    assert all(t["category"] for t in cat["topics"])
    assert {c["id"] for c in cat["categories"]} >= {t["category"] for t in cat["topics"]}


def ids(result):
    return [t["id"] for t in result["topics"]]


def test_search_empty_query_returns_all():
    out = phrase_catalog.search("ja", "en", "", "")
    assert ids(out) == [t["id"] for t in phrase_catalog.catalog("ja")["topics"]]
    assert all(t["matchedPhrase"] is None for t in out["topics"])


def test_search_by_query_and_ranking():
    out = phrase_catalog.search("es", "en", "shop")
    assert ids(out)[0] == "shopping"
    # keyword hit ("buy") works without a title match
    assert "shopping" in ids(phrase_catalog.search("es", "en", "  BUY "))
    # Hebrew title matches under any ui language
    assert ids(phrase_catalog.search("ja", "en", "קניות")) == ["shopping"]


def test_search_phrase_text_sets_matched_phrase():
    out = phrase_catalog.search("ja", "en", "おはよう")
    top = out["topics"][0]
    assert top["id"] == "greetings"
    assert top["matchedPhrase"] == "おはようございます。"


def test_search_by_category_and_no_match():
    out = phrase_catalog.search("ja", "en", "", "food")
    assert ids(out) == ["eating-out"]
    assert phrase_catalog.search("ja", "en", "", "nope")["topics"] == []
    assert phrase_catalog.search("ja", "en", "zzzqqq")["topics"] == []
    assert ids(phrase_catalog.search("ja", "en", "shop", "food")) == []


def test_search_ui_language_titles():
    he = phrase_catalog.search("ja", "he", "", "social")
    assert he["topics"][0]["title"] == "ברכות"
    assert {c["id"]: c["title"] for c in he["categories"]}["social"] == "חברה"


def test_search_route():
    out = phrases_r.phrases_search(language="es", ui="en", q="shopping", category="", authorization=AUTH)
    assert ids(out)[0] == "shopping"
    with pytest.raises(HTTPException) as err:
        phrases_r.phrases_search(language="xx", authorization=AUTH)
    assert err.value.status_code == 404
    with pytest.raises(HTTPException) as err:
        phrases_r.phrases_search(language="ja", authorization="Bearer wrong")
    assert err.value.status_code in (401, 403)


def test_unknown_language_and_he_titles():
    with pytest.raises(KeyError):
        phrase_catalog.catalog("xx")
    assert phrase_catalog.catalog("ja", "he")["topics"][0]["title"] == "ברכות"
    assert phrase_catalog.catalog("ja", "en")["topics"][0]["title"] == "Greetings"


def test_route_rejects_bad_input(fakes):
    for kwargs, code in [
        ({"language": "xx"}, 400),
        ({"language": "ja", "native": "ja"}, 400),
        ({"speaker": ES_VOICE}, 400),
        ({"topic": "nope"}, 404),
    ]:
        with pytest.raises(HTTPException) as err:
            _post(**kwargs)
        assert err.value.status_code == code


def test_good_post_builds_ready_island(fakes):
    out = _post()
    island = store.get_island(out["id"])
    assert island["source"] == "phrases"
    assert island["status"] == "ready"
    assert len(island["lines"]) == len(phrase_catalog.phrases("ja", "greetings"))
    assert island["lines"][0]["kana"]
    assert island["lines"][0]["en"]
    assert fakes == []
    assert store.count_builds_today(DEV, "create") == 1


def test_native_he_uses_catalogue_gloss_en_uses_english(fakes):
    he = _post(topic="greetings", native="he")
    entries = phrase_catalog.phrases("ja", "greetings")
    assert fakes == []
    assert [l["en"] for l in store.get_island(he["id"])["lines"]] == [e["he"] for e in entries]
    en = _post(topic="shopping", native="en")
    entries = phrase_catalog.phrases("ja", "shopping")
    assert [l["en"] for l in store.get_island(en["id"])["lines"]] == [e["en"] for e in entries]


@pytest.mark.parametrize("lang", ["ja", "es", "en"])
def test_every_phrase_has_hebrew_gloss(lang):
    for topic in phrase_catalog.catalog(lang)["topics"]:
        for e in phrase_catalog.phrases(lang, topic["id"]):
            assert e.get("he", "").strip()


def test_gloss_follows_native_and_falls_back_to_en():
    entry = {"text": "x", "en": "hello", "he": "שלום"}
    assert phrase_catalog.gloss(entry, "he") == "שלום"
    assert phrase_catalog.gloss(entry, "en") == "hello"
    assert phrase_catalog.gloss({"text": "x", "en": "hello"}, "he") == "hello"


def test_native_he_translates_missing_gloss_and_failure_stays_ready(fakes, monkeypatch):
    real = phrase_catalog.phrases
    monkeypatch.setattr(phrase_catalog, "phrases", lambda lang, topic: [
        {k: v for k, v in e.items() if k != "he"} for e in real(lang, topic)])
    out = _post(topic="greetings", native="he")
    assert fakes and fakes[0][2] == "he"
    assert store.get_island(out["id"])["lines"][0]["en"] == "he0"

    def boom(*a, **k):
        raise RuntimeError("claude down")

    monkeypatch.setattr(main.generate, "translate_lines", boom)
    out2 = _post(topic=phrase_catalog.catalog("ja")["topics"][1]["id"], native="he")
    island = store.get_island(out2["id"])
    assert island["status"] == "ready"
    assert island["lines"][0]["en"] == ""


def test_repeat_pick_returns_same_island_and_regenerate_refused(fakes):
    first = _post(topic="greetings")
    again = asyncio.run(phrases_r.import_phrases(
        BackgroundTasks(), topic="greetings", speaker=JA_VOICE, language="ja", native="en",
        authorization=AUTH, x_shadow_device=DEV,
    ))
    assert again["id"] == first["id"]
    with pytest.raises(HTTPException) as err:
        asyncio.run(create_r.regenerate(
            first["id"], BackgroundTasks(), complexity="complex", count=8,
            authorization=AUTH, x_shadow_device=DEV,
        ))
    assert err.value.status_code == 409


def test_rows_have_he_title_samples_and_added_default():
    for result in (phrase_catalog.catalog("es"), phrase_catalog.search("es")):
        assert result["topics"]
        for t in result["topics"]:
            assert t["titleHe"]
            assert 1 <= len(t["samples"]) <= 3
            assert t["samples"][0] == t["sample"]
            assert t["added"] is False
        assert all(c["titleHe"] for c in result["categories"])


def test_search_marks_added_per_device_and_language(fakes):
    no_header = phrases_r.phrases_search(language="ja", authorization=AUTH)
    assert not any(t["added"] for t in no_header["topics"])
    _post(topic="greetings")
    out = phrases_r.phrases_search(language="ja", authorization=AUTH, x_shadow_device=DEV)
    assert {t["id"] for t in out["topics"] if t["added"]} == {"greetings"}
    cat = phrases_r.phrases_catalog(language="ja", authorization=AUTH, x_shadow_device=DEV)
    assert {t["id"] for t in cat["topics"] if t["added"]} == {"greetings"}
    es = phrases_r.phrases_search(language="es", authorization=AUTH, x_shadow_device=DEV)
    assert not any(t["added"] for t in es["topics"])

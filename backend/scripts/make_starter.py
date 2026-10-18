"""Build pre-baked phrase templates (backend/starter/phrases/<lang>/<topic>/).

    SHADOW_DATA_DIR=<scratch> python backend/scripts/make_starter.py --lang ja --topic greetings
    SHADOW_DATA_DIR=<scratch> python backend/scripts/make_starter.py --all
    SHADOW_DATA_DIR=<scratch> python backend/scripts/make_starter.py --intro [--lang ja]

Synthesises the catalogue's phrases into a scratch island (VOICEVOX for ja,
Kokoro for es and en) through the same path as _build_phrases, then writes
island.json and 0.wav..N.wav from it. Run once per combination and commit the
output; the app never calls this."""

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if not os.environ.get("SHADOW_DATA_DIR"):
    sys.exit("set SHADOW_DATA_DIR to a scratch directory")

import generate  # noqa: E402
import main  # noqa: E402
import phrase_catalog  # noqa: E402
import segment  # noqa: E402
import store  # noqa: E402
import voices  # noqa: E402

LANGS = ("ja", "en", "es")

# (text, en gloss, he gloss) for the 3-line first-run island, graded by length.
INTRO: dict[str, list[tuple[str, str, str]]] = {
    "ja": [
        ("こんにちは。", "Hello.", "שלום."),
        ("どこの出身ですか。", "Where are you from?", "מאיפה אתה?"),
        ("明日は友達と一緒に日本語を勉強します。",
         "Tomorrow I will study Japanese with a friend.", "מחר אלמד יפנית עם חבר."),
    ],
    "en": [
        ("Good morning.", "Good morning.", "בוקר טוב."),
        ("Where are you from?", "Where are you from?", "מאיפה אתה?"),
        ("Tomorrow I'm going to study English with a friend.",
         "Tomorrow I'm going to study English with a friend.", "מחר אלמד אנגלית עם חבר."),
    ],
    "es": [
        ("Buenos días.", "Good morning.", "בוקר טוב."),
        ("¿De dónde eres?", "Where are you from?", "מאיפה אתה?"),
        ("Mañana voy a estudiar español con un amigo.",
         "Tomorrow I'm going to study Spanish with a friend.", "מחר אלמד ספרדית עם חבר."),
    ],
}
INTRO_TITLE = {"en": "First steps", "he": "צעדים ראשונים"}


async def build(lang: str, topic: str) -> None:
    store.init()
    entries = phrase_catalog.phrases(lang, topic)
    texts = [e["text"] for e in entries]
    en = [e.get("en", "") for e in entries]
    he = await asyncio.to_thread(generate.translate_lines, texts, lang, "he")
    speaker = voices.default_speaker(lang)
    island_id = store.create_island("simple", speaker, language=lang, source="phrases")
    lines = [
        {"ja": t, "kana": segment.reading(t) if lang == "ja" else "", "romaji": "", "en": en[i]}
        for i, t in enumerate(texts)
    ]
    made = await main._synthesize_lines(island_id, lines, speaker, lang)
    if made != len(lines):
        sys.exit(f"{lang}/{topic}: only {made} of {len(lines)} lines synthesised")
    island = store.get_island(island_id)
    out = Path(__file__).resolve().parent.parent / "starter" / "phrases" / lang / topic
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, line in enumerate(island["lines"]):
        rows.append({
            "ja": line["ja"], "kana": line["kana"], "romaji": line["romaji"],
            "gloss": {"en": en[i], "he": he[i] if i < len(he) else ""},
            "duration": line["duration"], "timeline": line["timeline"], "words": line["words"],
        })
        shutil.copyfile(store.line_audio_path(island_id, i), out / f"{i}.wav")
    (out / "island.json").write_text(
        json.dumps({"language": lang, "topic": topic, "lines": rows},
                   ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote", out)


async def build_intro(lang: str) -> None:
    store.init()
    rows_in = INTRO[lang]
    speaker = voices.default_speaker(lang)
    island_id = store.create_island("simple", speaker, language=lang, source="starter")
    lines = [
        {"ja": t, "kana": segment.reading(t) if lang == "ja" else "", "romaji": "", "en": en}
        for t, en, _ in rows_in
    ]
    made = await main._synthesize_lines(island_id, lines, speaker, lang)
    if made != len(lines):
        sys.exit(f"intro/{lang}: only {made} of {len(lines)} lines synthesised")
    island = store.get_island(island_id)
    out = Path(__file__).resolve().parent.parent / "starter" / "intro" / lang
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, line in enumerate(island["lines"]):
        rows.append({
            "ja": line["ja"], "kana": line["kana"], "romaji": line["romaji"],
            "gloss": {"en": rows_in[i][1], "he": rows_in[i][2]},
            "duration": line["duration"], "timeline": line["timeline"], "words": line["words"],
        })
        shutil.copyfile(store.line_audio_path(island_id, i), out / f"{i}.wav")
    (out / "island.json").write_text(
        json.dumps({"language": lang, "title": INTRO_TITLE, "lines": rows},
                   ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote", out)


async def build_all() -> None:
    for lang in LANGS:
        for topic in phrase_catalog.catalog(lang)["topics"]:
            await build(lang, topic["id"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=LANGS)
    ap.add_argument("--topic")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--intro", action="store_true")
    a = ap.parse_args()
    if a.intro:
        async def _intro() -> None:
            for lang in ([a.lang] if a.lang else LANGS):
                await build_intro(lang)
        asyncio.run(_intro())
    elif a.all:
        asyncio.run(build_all())
    elif a.lang and a.topic:
        asyncio.run(build(a.lang, a.topic))
    else:
        ap.error("give --lang and --topic, or --all")

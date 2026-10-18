"""Build pre-baked phrase templates (backend/starter/phrases/<lang>/<topic>/).

    SHADOW_DATA_DIR=<scratch> python backend/scripts/make_starter.py --lang ja --topic greetings
    SHADOW_DATA_DIR=<scratch> python backend/scripts/make_starter.py --all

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


async def build_all() -> None:
    for lang in LANGS:
        for topic in phrase_catalog.catalog(lang)["topics"]:
            await build(lang, topic["id"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=LANGS)
    ap.add_argument("--topic")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    if a.all:
        asyncio.run(build_all())
    elif a.lang and a.topic:
        asyncio.run(build(a.lang, a.topic))
    else:
        ap.error("give --lang and --topic, or --all")

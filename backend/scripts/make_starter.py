"""Build one starter template (backend/starter/<lang>/<set>/).

    SHADOW_DATA_DIR=<scratch> python backend/scripts/make_starter.py --lang ja --set 1

Synthesises the fixed lines into a scratch island (VOICEVOX for ja, Kokoro for
es and en), then writes island.json and 0.wav..2.wav from it. Run once per
combination and commit the output; the app never calls this."""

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

import main  # noqa: E402
import segment  # noqa: E402
import store  # noqa: E402
import voices  # noqa: E402

TITLES = {1: {"en": "First steps", "he": "צעדים ראשונים"},
          2: {"en": "Good morning", "he": "בוקר טוב"}}
HE = {1: ["שלום", "תודה", "נתראה מחר"], 2: ["בוקר טוב", "מה שלומך?", "אני בסדר"]}
LINES = {
    ("ja", 1): ["こんにちは", "ありがとう", "また明日"],
    ("ja", 2): ["おはようございます", "お元気ですか", "元気です"],
    ("en", 1): ["Hello.", "Thank you.", "See you tomorrow."],
    ("en", 2): ["Good morning.", "How are you?", "I am fine."],
    ("es", 1): ["Hola.", "Gracias.", "Hasta mañana."],
    ("es", 2): ["Buenos días.", "¿Cómo estás?", "Estoy bien."],
}
EN = {1: ["Hello", "Thank you", "See you tomorrow"],
      2: ["Good morning", "How are you?", "I am fine"]}


async def build(lang: str, set_no: int) -> None:
    store.init()
    texts = LINES[(lang, set_no)]
    speaker = voices.default_speaker(lang)
    island_id = store.create_island("simple", speaker, language=lang, source="starter")
    lines = [
        {"ja": t, "kana": segment.reading(t) if lang == "ja" else "", "romaji": "", "en": EN[set_no][i]}
        for i, t in enumerate(texts)
    ]
    made = await main._synthesize_lines(island_id, lines, speaker, lang)
    if made != len(lines):
        sys.exit(f"only {made} of {len(lines)} lines synthesised")
    island = store.get_island(island_id)
    out = Path(__file__).resolve().parent.parent / "starter" / lang / str(set_no)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, line in enumerate(island["lines"]):
        rows.append({
            "ja": line["ja"], "kana": line["kana"], "romaji": line["romaji"],
            "gloss": {"en": EN[set_no][i], "he": HE[set_no][i]},
            "duration": line["duration"], "timeline": line["timeline"], "words": line["words"],
        })
        shutil.copyfile(store.line_audio_path(island_id, i), out / f"{i}.wav")
    (out / "island.json").write_text(
        json.dumps({"language": lang, "set": set_no, "title": TITLES[set_no], "lines": rows},
                   ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", required=True, choices=["ja", "es", "en"])
    ap.add_argument("--set", type=int, required=True, choices=[1, 2])
    a = ap.parse_args()
    asyncio.run(build(a.lang, a.set))

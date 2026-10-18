"""Pre-baked phrase topics, seeded from committed templates.

backend/starter/phrases/<lang>/<topic>/island.json holds the topic's lines and
0.wav..N.wav their audio (made once by scripts/make_starter.py). Seeding copies
them into a normal phrases island, so the first run opens with no synthesis
wait."""

import json
import shutil
from pathlib import Path

import phrase_catalog
import store
import voices

TEMPLATE_DIR = Path(__file__).resolve().parent / "starter" / "phrases"
INTRO_DIR = Path(__file__).resolve().parent / "starter" / "intro"


def has_template(language: str, topic: str) -> bool:
    """True when a baked template exists. The topic is checked against the
    catalogue first, so no unchecked text reaches the path."""
    try:
        phrase_catalog.phrases(language, topic)
    except KeyError:
        return False
    return (TEMPLATE_DIR / language / topic / "island.json").is_file()


def _seed(src: Path, template: dict, device: str, language: str, native: str,
          speaker: int, source: str, source_name: str, title: str) -> str:
    """Create a ready island from a template directory."""
    island_id = store.create_island(
        "simple", speaker, language=language, native=native,
        source=source, source_name=source_name, device=device,
    )
    for idx, line in enumerate(template["lines"]):
        store.add_line(
            island_id, idx,
            {**line, "en": line["gloss"].get(native) or line["gloss"].get("en", "")},
            line["duration"], line["timeline"], line["words"],
        )
        shutil.copyfile(src / f"{idx}.wav", store.line_audio_path(island_id, idx))
    store.set_ready(island_id, title)
    return island_id


def seed_topic(device: str, language: str, native: str, topic: str, speaker: int) -> str:
    """Create a ready phrases island for `topic` from its template."""
    src = TEMPLATE_DIR / language / topic
    template = json.loads((src / "island.json").read_text(encoding="utf-8"))
    return _seed(src, template, device, language, native, speaker,
                 "phrases", topic, phrase_catalog.title(topic, native))


def has_intro(language: str) -> bool:
    """True when the 3-line first-run starter island is baked for `language`."""
    return language in ("ja", "en", "es") and (INTRO_DIR / language / "island.json").is_file()


def seed_intro(device: str, language: str, native: str) -> str:
    """Create the first-run starter island from its template."""
    src = INTRO_DIR / language
    template = json.loads((src / "island.json").read_text(encoding="utf-8"))
    title = template["title"].get(native) or template["title"]["en"]
    return _seed(src, template, device, language, native, voices.default_speaker(language),
                 "starter", "intro", title)

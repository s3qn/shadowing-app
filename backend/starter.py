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

TEMPLATE_DIR = Path(__file__).resolve().parent / "starter" / "phrases"


def has_template(language: str, topic: str) -> bool:
    """True when a baked template exists. The topic is checked against the
    catalogue first, so no unchecked text reaches the path."""
    try:
        phrase_catalog.phrases(language, topic)
    except KeyError:
        return False
    return (TEMPLATE_DIR / language / topic / "island.json").is_file()


def seed_topic(device: str, language: str, native: str, topic: str, speaker: int) -> str:
    """Create a ready phrases island for `topic` from its template."""
    src = TEMPLATE_DIR / language / topic
    template = json.loads((src / "island.json").read_text(encoding="utf-8"))
    island_id = store.create_island(
        "simple", speaker, language=language, native=native,
        source="phrases", source_name=topic, device=device,
    )
    for idx, line in enumerate(template["lines"]):
        store.add_line(
            island_id, idx,
            {**line, "en": line["gloss"].get(native) or line["gloss"].get("en", "")},
            line["duration"], line["timeline"], line["words"],
        )
        shutil.copyfile(src / f"{idx}.wav", store.line_audio_path(island_id, idx))
    store.set_ready(island_id, phrase_catalog.title(topic, native))
    return island_id

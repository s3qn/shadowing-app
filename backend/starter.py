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
INTRO_SOME_DIR = Path(__file__).resolve().parent / "starter" / "intro-some"
# The level pick on Let's start: "new" seeds intro, "some" seeds intro-some.
INTRO_LEVELS = ("new", "some")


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


def intro_name(level: str) -> str:
    """The starter island's source_name for a level pick."""
    return "intro" if level == "new" else "intro-some"


def _intro_dir(level: str) -> Path:
    return INTRO_DIR if level == "new" else INTRO_SOME_DIR


def has_intro(language: str, level: str = "new") -> bool:
    """True when the 3-line first-run starter island is baked for `language`
    at `level`."""
    return (language in ("ja", "en", "es") and level in INTRO_LEVELS
            and (_intro_dir(level) / language / "island.json").is_file())


def seed_intro(device: str, language: str, native: str, level: str = "new") -> str:
    """Create the first-run starter island from the template for `level`."""
    src = _intro_dir(level) / language
    template = json.loads((src / "island.json").read_text(encoding="utf-8"))
    title = template["title"].get(native) or template["title"]["en"]
    return _seed(src, template, device, language, native, voices.default_speaker(language),
                 "starter", intro_name(level), title)

"""First-run practice island, seeded from a committed template.

backend/starter/<lang>/<set>/island.json holds three short lines and
0.wav..2.wav hold their audio (made once by scripts/make_starter.py).
Seeding copies them, so there is no synthesis wait."""

import json
import shutil
from pathlib import Path

import store
import voices

TEMPLATE_DIR = Path(__file__).resolve().parent / "starter"


def _find(device: str, language: str, set_no: int) -> str | None:
    name = f"{language}:{set_no}"
    for island in store.list_islands(device):
        if island.get("source") == "starter" and island.get("source_name") == name:
            return island["id"]
    return None


def seed(device: str, language: str, native: str, set_no: int) -> str:
    """Return this device's starter island for (language, set), creating it
    on the first call."""
    existing = _find(device, language, set_no)
    if existing:
        return existing
    src = TEMPLATE_DIR / language / str(set_no)
    template = json.loads((src / "island.json").read_text(encoding="utf-8"))
    island_id = store.create_island(
        "simple", voices.default_speaker(language), language=language, native=native,
        source="starter", source_name=f"{language}:{set_no}", device=device,
    )
    for idx, line in enumerate(template["lines"]):
        store.add_line(
            island_id, idx,
            {**line, "en": line["gloss"].get(native) or line["gloss"].get("en", "")},
            line["duration"], line["timeline"], line["words"],
        )
        shutil.copyfile(src / f"{idx}.wav", store.line_audio_path(island_id, idx))
    store.set_ready(island_id, template["title"].get(native) or template["title"]["en"])
    return island_id

"""Before/after timing for the whisper pool: N takes arrive at once, each a
fast single-line transcription like a scored take, and every pool shape
reports the wait from arrival to result.

    .venv/bin/python scripts/asr_bench.py                 # 2x4 (old) vs the new default
    .venv/bin/python scripts/asr_bench.py --takes 40 --pools 2x4 4x2 3x2

Needs the whisper model on disk (WHISPER_MODEL, default medium). Run it on an
idle box: a live backend on the same cores skews every number.
"""

import argparse
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import transcribe  # noqa: E402

CLIPS = sorted((Path(__file__).resolve().parent.parent / "starter" / "intro-some").glob("*/*.wav"))
LANG = {"zh": "zh", "he": "he", "ar": "ar"}


def run(pool: str, takes: int) -> dict:
    from faster_whisper import WhisperModel

    workers, threads = (int(x) for x in pool.split("x"))
    model = WhisperModel(transcribe.WHISPER_MODEL_SIZE, device="cpu", compute_type="int8",
                         num_workers=workers, cpu_threads=threads)
    clips = [CLIPS[i % len(CLIPS)] for i in range(takes)]

    def one(clip: Path) -> float:
        t0 = time.monotonic()
        segments, _ = model.transcribe(str(clip), language=LANG.get(clip.parent.name, clip.parent.name),
                                       beam_size=1, temperature=0.0,
                                       condition_on_previous_text=False, without_timestamps=True)
        list(segments)
        return time.monotonic() - t0

    one(clips[0])  # warm-up, not counted
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=takes) as ex:
        waits = sorted(ex.map(one, clips))
    wall = time.monotonic() - start
    return {
        "pool": pool, "takes": takes,
        "p50": statistics.median(waits), "p95": waits[int(0.95 * (len(waits) - 1))],
        "max": waits[-1], "per_min": takes / wall * 60,
    }


def main() -> None:
    default = "{}x{}".format(*transcribe.pool_size())
    ap = argparse.ArgumentParser()
    ap.add_argument("--takes", type=int, default=20)
    ap.add_argument("--pools", nargs="+", default=["2x4", default])
    args = ap.parse_args()
    print(f"{len(CLIPS)} clips, {args.takes} takes at once, {transcribe._cores()} cores")
    print("pool    p50 s   p95 s   max s   takes/min")
    for pool in dict.fromkeys(args.pools):
        r = run(pool, args.takes)
        print(f"{r['pool']:<7} {r['p50']:6.1f}  {r['p95']:6.1f}  {r['max']:6.1f}  {r['per_min']:8.1f}")


if __name__ == "__main__":
    main()

"""Local speech-to-text with faster-whisper.

Ported from the working module in AI-Social-Content-Generator, keeping the two
properties that matter: a lazy singleton so the model load cost is paid once per
process, and a never-raises contract so a bad recording degrades to an empty
transcript instead of a 500.

Measured on this machine: model load ~8s, then ~22s for a 1-minute clip at
medium/cpu/int8. The medium and small models are already in the HuggingFace
cache, so there is no download on first run.

BLOCKING. Callers must use asyncio.to_thread, or the whole API freezes for the
duration of the transcription.
"""

import json
import logging
import os
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager, nullcontext
from pathlib import Path

import lang_text
import pauses

log = logging.getLogger(__name__)

WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL", "medium")
WHISPER_DEVICE = "cpu"
WHISPER_COMPUTE_TYPE = "int8"
# CTranslate2 workers share one copy of the weights, so each extra worker
# costs only its decode buffers, not another model. One take decodes fastest
# on about two threads; more threads per take left half of an 8-core box idle
# in the 2026-12-10 load test (2 workers x 4 threads, 330-490% of 800% CPU).
# So the default is one worker per two cores, capped by free RAM, each with
# cores / workers threads. SHADOW_WHISPER_WORKERS and SHADOW_WHISPER_THREADS
# override either.
# Measured 2026-12-10 on the 8-core box: 4 workers peaked 1.6 GB above 2,
# so about 800 MB each under load, not the near-zero an idle pool shows.
WORKER_RAM_MB = 800
# Free RAM the workers may not count on: the medium model itself (~1.5 GB,
# loaded after this is read), the 1.2 GB floor the box keeps free, and slack.
RAM_RESERVE_MB = 3200
MAX_DEFAULT_WORKERS = 6


def _cores() -> int:
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


def _available_ram_mb() -> int | None:
    """MemAvailable from /proc/meminfo, or None off Linux."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def default_workers(cores: int, ram_mb: int | None) -> int:
    """One worker per two cores, at most MAX_DEFAULT_WORKERS, and only as
    many as the RAM above RAM_RESERVE_MB can hold. Never under 1."""
    workers = min(MAX_DEFAULT_WORKERS, max(1, cores // 2))
    if ram_mb is not None:
        workers = min(workers, max(1, (ram_mb - RAM_RESERVE_MB) // WORKER_RAM_MB))
    return max(1, workers)


def _env_int(name: str) -> int | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        log.warning("%s=%r is not a whole number, using the default", name, raw)
        return None
    if value < 1:
        log.warning("%s=%r is under 1, using the default", name, raw)
        return None
    return value


def pool_size(cores: int | None = None, ram_mb: int | None = None) -> tuple[int, int]:
    """(workers, threads per worker) for the default model, env first."""
    cores = cores or _cores()
    workers = _env_int("SHADOW_WHISPER_WORKERS") or default_workers(
        cores, ram_mb if ram_mb is not None else _available_ram_mb())
    threads = _env_int("SHADOW_WHISPER_THREADS") or max(1, cores // workers)
    return workers, threads


WHISPER_WORKERS, WHISPER_THREADS = pool_size()

# --- queue guard ---
# The default model's workers are handed out here rather than inside
# CTranslate2, so the backend knows how many calls are waiting and how long a
# call holds a worker. A take only needs whisper for its content part: when
# the expected wait for a free worker passes SHADOW_ASR_MAX_WAIT_S, the take is
# scored on timing and pitch alone instead of waiting minutes. A count guard
# (3 calls per worker) skipped 104 of 150 takes in the 25-user test, so the
# guard looks at time, not depth. SHADOW_ASR_MAX_WAIT_S=0 turns it off.
MAX_WAIT_S = float(os.getenv("SHADOW_ASR_MAX_WAIT_S", "45") or 0)
# Starting guess for how long one call holds a worker, before any is timed.
SERVICE_S_START = 4.0
# A long import holds a worker for minutes; one sample counts at most this
# much, so it cannot make the guard skip every take for the next while.
SERVICE_SAMPLE_CAP_S = 20.0
SERVICE_ALPHA = 0.2
_GATE = threading.BoundedSemaphore(WHISPER_WORKERS)
_STATE_LOCK = threading.Lock()
_WAITING = 0
_RUNNING = 0
_SERVICE_S = SERVICE_S_START


@contextmanager
def _worker_slot():
    """Holds one default-model worker for the body, counting the wait."""
    global _WAITING, _RUNNING, _SERVICE_S
    with _STATE_LOCK:
        _WAITING += 1
    _GATE.acquire()
    with _STATE_LOCK:
        _WAITING -= 1
        _RUNNING += 1
    t0 = time.monotonic()
    try:
        yield
    finally:
        held = min(time.monotonic() - t0, SERVICE_SAMPLE_CAP_S)
        with _STATE_LOCK:
            _RUNNING -= 1
            _SERVICE_S += SERVICE_ALPHA * (held - _SERVICE_S)
        _GATE.release()


def inflight() -> int:
    """Default-model calls holding or waiting for a worker."""
    return _WAITING + _RUNNING


def expected_wait_s() -> float:
    """How long a call made now would wait for a free worker: none while one
    is free, else its place in line over the workers times the average hold."""
    if _RUNNING < WHISPER_WORKERS and _WAITING == 0:
        return 0.0
    return (_WAITING + 1) / WHISPER_WORKERS * _SERVICE_S


def busy() -> bool:
    """True when an optional transcription (a take's content check) would
    wait longer than MAX_WAIT_S, so it should be skipped."""
    if MAX_WAIT_S <= 0:
        return False
    return expected_wait_s() > MAX_WAIT_S


HE_MODEL_ID = "ivrit-ai/whisper-large-v3-turbo-ct2"
# The Hebrew model is about 1.0-1.1 GB resident, so it unloads after this much
# idle time.
# The medium model is the hot path for takes and is never unloaded.
IVRIT_IDLE_S = 600

# Loaded models by name: "medium" (default) and "he" (ivrit).
_MODELS: dict = {}
# Two first transcriptions at once would otherwise both load the ~8s model.
_LOCK = threading.Lock()
# Guarded by _LOCK: transcriptions running on the ivrit model and the idle timer.
_HE_USERS = 0
_HE_TIMER: threading.Timer | None = None
# Bumped on every re-arm, so a timer that fired just before a cancel sees a
# newer generation and does nothing.
_HE_GEN = 0
# Detection only counts when the winner of Hebrew vs English is this sure, or
# leads the other by HE_EN_MARGIN with at least HE_EN_MIN_P.
HE_EN_CONFIDENT_P = 0.6
HE_EN_MIN_P = 0.3
HE_EN_MARGIN = 0.25


def _get_model(name: str = "medium"):
    """Lazy singleton per model name. The load happens once, on first use."""
    model = _MODELS.get(name)
    if model is not None:
        return model
    with _LOCK:
        model = _MODELS.get(name)
        if model is not None:
            return model
        from faster_whisper import WhisperModel

        start = time.monotonic()
        if name == "he":
            size, workers, threads = HE_MODEL_ID, 1, 0
        else:
            size, workers, threads = WHISPER_MODEL_SIZE, WHISPER_WORKERS, WHISPER_THREADS
        model = WhisperModel(
            size,
            device=WHISPER_DEVICE,
            compute_type=WHISPER_COMPUTE_TYPE,
            num_workers=workers,
            cpu_threads=threads,
        )
        _MODELS[name] = model
        log.info(
            "whisper loaded (%s/%s/%s, %d workers x %d threads) in %.1fs",
            size,
            WHISPER_DEVICE,
            WHISPER_COMPUTE_TYPE,
            workers,
            threads,
            time.monotonic() - start,
        )
    return model


def _he_begin() -> None:
    """Marks an ivrit transcription as running so the idle unload waits."""
    global _HE_USERS
    with _LOCK:
        _HE_USERS += 1


def _he_end() -> None:
    """Ends an ivrit use and re-arms the idle-unload timer."""
    global _HE_USERS, _HE_TIMER, _HE_GEN
    with _LOCK:
        _HE_USERS = max(0, _HE_USERS - 1)
        if _HE_TIMER is not None:
            _HE_TIMER.cancel()
        _HE_GEN += 1
        _HE_TIMER = threading.Timer(IVRIT_IDLE_S, _unload_he_if_idle, args=(_HE_GEN,))
        _HE_TIMER.daemon = True
        _HE_TIMER.start()


def _unload_he_if_idle(gen: int | None = None) -> bool:
    """Frees the ivrit model when no transcription is using it. A timer passes
    its generation; a stale one (re-armed since) does nothing. Returns True
    when the model was freed."""
    global _HE_TIMER
    with _LOCK:
        if gen is not None and gen != _HE_GEN:
            return False
        if _HE_USERS > 0 or "he" not in _MODELS:
            return False
        del _MODELS["he"]
        _HE_TIMER = None
    import gc

    gc.collect()
    # glibc keeps freed heap pages; without the trim RSS barely drops
    # (measured 1089 -> 1019 MB without, -> 149 MB with).
    if sys.platform.startswith("linux"):
        try:
            import ctypes

            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            log.exception("malloc_trim failed")
    log.info("ivrit model unloaded after idle")
    return True


def detect_he_en(audio_path: Path) -> str | None:
    """Tells Hebrew from English in the first 30 s using the loaded medium
    model's encoder (one pass, no transcription). Returns "he" or "en" only
    when confident (see HE_EN_CONFIDENT_P), so callers keep their own default
    on a weak lean; None when the clip is neither or unsure. Never raises."""
    try:
        from faster_whisper.audio import decode_audio

        audio = decode_audio(str(audio_path), sampling_rate=16000)[: 16000 * 30]
        with _worker_slot():
            res = _get_model().detect_language(audio)
        probs = dict(res[2]) if len(res) > 2 and res[2] else {}
        p_he = float(probs.get("he", 0.0))
        p_en = float(probs.get("en", 0.0))
        lang, p, other = ("he", p_he, p_en) if p_he >= p_en else ("en", p_en, p_he)
        if p >= HE_EN_CONFIDENT_P:
            return lang
        if p >= HE_EN_MIN_P and p - other >= HE_EN_MARGIN:
            return lang
        return None
    except Exception:
        log.exception("language detection failed for %s", audio_path)
        return None


def warm_up() -> None:
    """Loads the model ahead of the first take, for a startup thread. Never
    raises."""
    try:
        _get_model()
    except Exception:
        log.exception("whisper warm-up failed")


# --- unclear speech ---
# One decision for every recording that becomes content. Hard rejects first,
# then a soft score (two points reject). Numbers come from
# research/unclear-speech.md; the hallucination phrases live in
# whisper_hallucinations.json so they can grow without a code change.
MIN_LETTERS = 2
MIN_SPEECH_S = 0.4
MAX_COMPRESSION = 2.4
UNCLEAR_NO_SPEECH = 0.8
UNCLEAR_LOGPROB = -1.5
UNCLEAR_LOGPROB_HE = -1.8
SOFT_REJECT_POINTS = 2
MIN_WORDS_FOR_WORD_P = 3
MAX_LETTERS_PER_S = 25.0
MAX_CJK_PER_S = 12.0
BLOCKLIST_OK_SPEECH_S = 1.5
BLOCKLIST_OK_NO_SPEECH = 0.3
CJK_LANGS = ("ja", "zh", "ko")
_BLOCKLIST_PATH = Path(__file__).with_name("whisper_hallucinations.json")
_BLOCKLIST: dict[str, frozenset[str]] | None = None


def _norm(text: str) -> str:
    """Lowercase, NFKC, letters and digits only: "Thanks for watching!" and
    "thanks for watching" compare equal."""
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in folded if ch.isalnum())


def _blocklist() -> dict[str, frozenset[str]]:
    global _BLOCKLIST
    if _BLOCKLIST is None:
        try:
            raw = json.loads(_BLOCKLIST_PATH.read_text("utf-8"))
        except (OSError, ValueError):
            log.exception("hallucination blocklist unreadable")
            raw = {}
        _BLOCKLIST = {k: frozenset(_norm(p) for p in v if _norm(p)) for k, v in raw.items()}
    return _BLOCKLIST


def _blocked(signals: dict, langs: set[str]) -> bool:
    """The whole transcript, or every non-empty segment, is a listed phrase."""
    phrases = frozenset().union(*(_blocklist().get(code, frozenset()) for code in langs))
    if not phrases:
        return False
    if _norm(signals.get("text") or "") in phrases:
        return True
    segs = [_norm(s.get("text") or "") for s in signals.get("segments") or []]
    segs = [s for s in segs if s]
    return bool(segs) and all(s in phrases for s in segs)


def unclear_reason(signals: dict, lang: str = "", auto_detected: bool = False) -> str | None:
    """Why a recording cannot be used, or None when it is clear enough. `signals`
    is a `transcribe()` result; a missing signal is neutral, so a result with
    only text and two scores still works. Pure, no model needed. Logs one line
    per decision for tuning."""
    text = (signals.get("text") or "").strip()
    lang = lang or signals.get("language") or ""
    logprob = float(signals.get("avg_logprob", 0.0) or 0.0)
    no_speech = float(signals.get("no_speech_prob", 0.0) or 0.0)
    compression = float(signals.get("compression_ratio", 0.0) or 0.0)
    speech_s = signals.get("duration_after_vad")
    total_s = signals.get("duration")
    probs = [p for p in signals.get("word_probs") or [] if isinstance(p, (int, float))]
    lang_prob = signals.get("language_probability")
    letters = sum(1 for ch in text if ch.isalnum())
    cjk = lang in CJK_LANGS or (signals.get("language") or "") in CJK_LANGS
    he = lang == "he"
    langs = {c for c in (lang, signals.get("language") or "") if c}
    hit = _blocked(signals, langs) if letters else False

    reason = None
    points: list[str] = []
    if letters < MIN_LETTERS:
        reason = "empty"
    elif speech_s is not None and speech_s < MIN_SPEECH_S:
        reason = "vad"
    elif hit and not he and not (
        speech_s is not None and speech_s >= BLOCKLIST_OK_SPEECH_S and no_speech < BLOCKLIST_OK_NO_SPEECH
    ):
        reason = "blocklist"
    elif compression > MAX_COMPRESSION:
        reason = "compression"
    elif no_speech > UNCLEAR_NO_SPEECH:
        reason = "no_speech"
    elif logprob < (UNCLEAR_LOGPROB_HE if he else UNCLEAR_LOGPROB):
        reason = "logprob"
    else:
        if hit:
            points.append("blocklist")
        if logprob < -1.0:
            points.append("logprob")
        if no_speech > 0.5:
            points.append("no_speech")
        if len(probs) >= MIN_WORDS_FOR_WORD_P:
            if sum(probs) / len(probs) < 0.55:
                points.append("wp_mean")
            if min(probs) < 0.05 and sum(1 for p in probs if p < 0.3) * 2 >= len(probs):
                points.append("wp_min")
        if auto_detected and lang_prob is not None and lang_prob < 0.6:
            points.append("lang_prob")
        if speech_s is not None and total_s and speech_s / total_s < 0.25 and speech_s < 2:
            points.append("speech_ratio")
        if speech_s:
            rate = letters / speech_s
            if rate > (MAX_CJK_PER_S if cjk else MAX_LETTERS_PER_S):
                points.append("rate")
        if len(points) >= SOFT_REJECT_POINTS:
            reason = "score:" + "+".join(points)

    log.info(
        "unclear? reason=%s points=%s lang=%s auto=%s letters=%d speech_s=%s lp=%.2f nsp=%.2f cr=%.2f "
        "wp_n=%d lang_p=%s",
        reason, "+".join(points) or "-", lang, auto_detected, letters,
        "?" if speech_s is None else f"{speech_s:.1f}", logprob, no_speech, compression,
        len(probs), "?" if lang_prob is None else f"{float(lang_prob):.2f}",
    )
    return reason


def is_unclear(result: dict) -> bool:
    """True when `unclear_reason` finds a reason. Kept for callers that only need the verdict."""
    return unclear_reason(result) is not None


def transcribe(
    audio_path: Path,
    language: str | None = None,
    word_timestamps: bool = False,
    vad: bool = False,
    fast: bool = False,
    initial_prompt: str | None = None,
    model: str = "default",
) -> dict:
    """Transcribe a local audio file.

    With language=None whisper detects the language itself, so Sean can talk
    about his day in Hebrew or English without telling the app which. The
    detected language is returned so the generator can be told.
    `initial_prompt` is a short sentence in the pinned language that steers
    the script and spelling (Simplified characters, Hangul, accents); the
    text comes back in the script the lines use (`lang_text.normalize_transcript`).

    `word_timestamps` also asks whisper for per-word timing, carried on each
    segment's `"words"` and flattened onto the top-level `"words"` list (both
    `[{"start", "end", "text"}, ...]`), for the import pipeline's aligner.
    `vad` filters silence before transcription, useful on a whole imported
    file rather than a short recording. `fast` is for a take of one line:
    greedy decoding, no temperature fallback and no timestamp tokens, the
    cheapest settings that still read a clear line correctly.

    Returns {"ok": bool, "text": str, "language": str,
    "segments": [{"start", "end", "text", "words"}, ...], "words": [...]}.
    `ok` is False on a missing file, a whisper crash or a model load
    failure; every other field is then empty. Never raises.

    `model="he"` uses the ivrit Hebrew model; if it cannot load, the default
    model runs with language="he" instead.
    """
    he_used = False
    try:
        if not audio_path.exists():
            log.warning("transcribe: missing file %s", audio_path)
            return {"ok": False, "text": "", "language": "", "segments": [], "words": []}

        if model == "he":
            _he_begin()
            he_used = True
            try:
                wm = _get_model("he")
            except Exception:
                log.exception("ivrit model failed to load, using the default model")
                wm = _get_model()
                language = "he"
        else:
            wm = _get_model()
        start = time.monotonic()
        kwargs = {"language": language, "vad_filter": vad, "word_timestamps": word_timestamps}
        if word_timestamps:
            kwargs["condition_on_previous_text"] = False
        if fast:
            kwargs.update(beam_size=1, temperature=0.0, condition_on_previous_text=False,
                          without_timestamps=not word_timestamps)
        if initial_prompt:
            kwargs["initial_prompt"] = initial_prompt
        # The ivrit model has its own single worker; only the default one is gated.
        gate = nullcontext() if wm is _MODELS.get("he") else _worker_slot()
        with gate:
            try:
                segments, info = wm.transcribe(str(audio_path), **kwargs)
                segments = list(segments)
            except Exception:
                if not (kwargs.get("vad_filter") or kwargs.get("word_timestamps")):
                    raise
                # A model without alignment heads or the VAD asset (the ivrit
                # model is untested with either): decode plain, signals still work.
                log.exception("transcribe: vad/word timestamps failed, retrying plain")
                word_timestamps = False
                kwargs.update(vad_filter=False, word_timestamps=False)
                segments, info = wm.transcribe(str(audio_path), **kwargs)
                segments = list(segments)
        heard = getattr(info, "language", None) or language or ""

        def script(s: str) -> str:
            return lang_text.normalize_transcript(s, heard)

        seg_list = []
        words: list[dict] = []
        word_probs: list[float] = []
        weights: list[float] = []
        no_speech: list[float] = []
        logprobs: list[float] = []
        compression = 0.0
        for s in segments:
            weights.append(max(float(s.end) - float(s.start), 0.01))
            no_speech.append(float(getattr(s, "no_speech_prob", 0.0) or 0.0))
            logprobs.append(float(getattr(s, "avg_logprob", 0.0) or 0.0))
            compression = max(compression, float(getattr(s, "compression_ratio", 0.0) or 0.0))
            seg_words = [
                {"start": float(w.start), "end": float(w.end), "text": script(w.word)}
                for w in (s.words or [])
            ] if word_timestamps else []
            if word_timestamps:
                word_probs.extend(float(getattr(w, "probability", 1.0) or 0.0) for w in (s.words or []))
            seg_list.append({
                "start": float(s.start),
                "end": float(s.end),
                "text": script(s.text.strip()),
                "words": seg_words,
            })
            words.extend(seg_words)
        total_w = sum(weights)
        text = " ".join(s["text"] for s in seg_list if s["text"]).strip()
        if word_timestamps and words:
            try:
                from faster_whisper.audio import decode_audio

                samples = decode_audio(str(audio_path), sampling_rate=16000)
                pauses.snap_words(words, pauses.find_pauses(samples, 16000))
            except Exception:
                log.exception("pause snapping skipped for %s", audio_path)

        log.info(
            "transcribed %s in %.1fs lang=%s chars=%d segments=%d",
            audio_path.name,
            time.monotonic() - start,
            getattr(info, "language", "?"),
            len(text),
            len(seg_list),
        )
        return {
            "ok": True,
            "text": text,
            "language": getattr(info, "language", "") or "",
            "segments": seg_list,
            "words": words,
            "no_speech_prob": sum(v * w for v, w in zip(no_speech, weights)) / total_w if no_speech else 0.0,
            "avg_logprob": sum(v * w for v, w in zip(logprobs, weights)) / total_w if logprobs else 0.0,
            "compression_ratio": compression,
            "word_probs": word_probs,
            "language_probability": getattr(info, "language_probability", None),
            "duration": getattr(info, "duration", None),
            "duration_after_vad": getattr(info, "duration_after_vad", None) if kwargs.get("vad_filter") else None,
        }
    except Exception:
        log.exception("transcribe failed for %s", audio_path)
        return {"ok": False, "text": "", "language": "", "segments": [], "words": []}
    finally:
        if he_used:
            _he_end()

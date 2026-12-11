"""Tests for transcribe.py's word timestamp and VAD plumbing.

The real model takes ~8s to load and is slow on this CPU, so every test here
monkeypatches transcribe._get_model with a fake whose .transcribe() records
its kwargs and returns canned segments. No network, no model load.
"""

from types import SimpleNamespace

import pytest

import transcribe


def _fake_segment():
    return SimpleNamespace(
        start=0.0,
        end=1.5,
        text=" 今日は",
        words=[
            SimpleNamespace(start=0.1, end=0.5, word="今日"),
            SimpleNamespace(start=0.5, end=0.7, word="は"),
        ],
    )


class _FakeModel:
    def __init__(self):
        self.calls = []

    def transcribe(self, path, **kwargs):
        self.calls.append(kwargs)
        return iter([_fake_segment()]), SimpleNamespace(language="ja")


@pytest.fixture
def fake_model(monkeypatch):
    model = _FakeModel()
    monkeypatch.setattr(transcribe, "_get_model", lambda: model)
    return model


@pytest.fixture
def audio_path(tmp_path):
    path = tmp_path / "a.wav"
    path.touch()
    return path


def test_word_timestamps_true_carries_words_on_segment_and_flat_list(fake_model, audio_path):
    result = transcribe.transcribe(audio_path, language="ja", word_timestamps=True)

    assert result["segments"][0]["words"] == [
        {"start": 0.1, "end": 0.5, "text": "今日"},
        {"start": 0.5, "end": 0.7, "text": "は"},
    ]
    assert result["words"] == [
        {"start": 0.1, "end": 0.5, "text": "今日"},
        {"start": 0.5, "end": 0.7, "text": "は"},
    ]


def test_word_timestamps_true_passes_expected_kwargs_to_model(fake_model, audio_path):
    transcribe.transcribe(audio_path, language="ja", word_timestamps=True)

    kwargs = fake_model.calls[0]
    assert kwargs["word_timestamps"] is True
    assert kwargs["condition_on_previous_text"] is False


def test_initial_prompt_reaches_the_model_only_when_given(fake_model, audio_path):
    transcribe.transcribe(audio_path, language="zh", initial_prompt="你好，今天我们聊聊工作。")
    assert fake_model.calls[-1]["initial_prompt"] == "你好，今天我们聊聊工作。"
    transcribe.transcribe(audio_path, language="zh")
    assert "initial_prompt" not in fake_model.calls[-1]


def test_zh_text_and_words_come_back_simplified(monkeypatch, audio_path):
    seg = SimpleNamespace(start=0.0, end=1.0, text=" 我們在學校", words=[
        SimpleNamespace(start=0.0, end=0.5, word="我們"),
        SimpleNamespace(start=0.5, end=1.0, word="在學校"),
    ])

    class Model:
        def transcribe(self, path, **kwargs):
            return iter([seg]), SimpleNamespace(language="zh")

    monkeypatch.setattr(transcribe, "_get_model", lambda: Model())
    result = transcribe.transcribe(audio_path, language="zh", word_timestamps=True)
    assert result["text"] == "我们在学校"
    assert [w["text"] for w in result["words"]] == ["我们", "在学校"]


def test_defaults_have_no_words_and_no_vad(fake_model, audio_path):
    result = transcribe.transcribe(audio_path)

    assert result["words"] == []
    assert result["segments"][0]["words"] == []
    kwargs = fake_model.calls[0]
    assert kwargs["vad_filter"] is False
    assert kwargs["word_timestamps"] is False
    assert "condition_on_previous_text" not in kwargs


def test_vad_true_passes_vad_filter(fake_model, audio_path):
    transcribe.transcribe(audio_path, vad=True)

    assert fake_model.calls[0]["vad_filter"] is True


def test_missing_file_returns_empty_shape_without_calling_model(fake_model, tmp_path):
    missing = tmp_path / "missing.wav"

    result = transcribe.transcribe(missing, word_timestamps=True)

    assert result == {"ok": False, "text": "", "language": "", "segments": [], "words": []}
    assert fake_model.calls == []


def test_successful_run_reports_ok(fake_model, audio_path):
    assert transcribe.transcribe(audio_path)["ok"] is True


def test_run_that_hears_nothing_is_ok_with_empty_words(monkeypatch, audio_path):
    class _SilentModel:
        def transcribe(self, path, **kwargs):
            return iter([]), SimpleNamespace(language="ja")

    monkeypatch.setattr(transcribe, "_get_model", lambda: _SilentModel())
    result = transcribe.transcribe(audio_path, language="ja", word_timestamps=True, vad=True)
    assert result == {"ok": True, "text": "", "language": "ja", "segments": [], "words": [], "no_speech_prob": 0.0, "avg_logprob": 0.0,
                      "compression_ratio": 0.0, "word_probs": [], "language_probability": None,
                      "duration": None, "duration_after_vad": None}


def test_whisper_crash_is_not_ok_and_does_not_raise(monkeypatch, audio_path):
    class _BrokenModel:
        def transcribe(self, path, **kwargs):
            def segments():
                raise RuntimeError("decoder blew up")
                yield
            return segments(), SimpleNamespace(language="ja")

    monkeypatch.setattr(transcribe, "_get_model", lambda: _BrokenModel())
    result = transcribe.transcribe(audio_path, language="ja", word_timestamps=True)
    assert result == {"ok": False, "text": "", "language": "", "segments": [], "words": []}


def test_model_load_failure_is_not_ok_and_does_not_raise(monkeypatch, audio_path):
    def boom():
        raise OSError("model files missing")

    monkeypatch.setattr(transcribe, "_get_model", boom)
    assert transcribe.transcribe(audio_path)["ok"] is False


def test_words_are_snapped_to_pauses(fake_model, audio_path, monkeypatch):
    import faster_whisper.audio

    monkeypatch.setattr(faster_whisper.audio, "decode_audio", lambda *a, **k: [0.0])
    monkeypatch.setattr(transcribe.pauses, "find_pauses", lambda *a, **k: [(0.45, 0.55)])
    result = transcribe.transcribe(audio_path, language="ja", word_timestamps=True)

    assert result["words"][1]["start"] == 0.55
    assert result["words"][0]["end"] == 0.45
    assert result["segments"][0]["words"][1]["start"] == 0.55


def test_decode_failure_leaves_words_unchanged(fake_model, audio_path, monkeypatch):
    import faster_whisper.audio

    def boom(*a, **k):
        raise RuntimeError("bad audio")

    monkeypatch.setattr(faster_whisper.audio, "decode_audio", boom)
    result = transcribe.transcribe(audio_path, language="ja", word_timestamps=True)

    assert result["ok"] is True
    assert result["words"][1]["start"] == 0.5
    assert result["words"][0]["end"] == 0.5


def test_fast_uses_greedy_decoding(fake_model, audio_path):
    transcribe.transcribe(audio_path, language="ja", fast=True)

    kwargs = fake_model.calls[0]
    assert kwargs["beam_size"] == 1
    assert kwargs["temperature"] == 0.0
    assert kwargs["without_timestamps"] is True
    assert kwargs["condition_on_previous_text"] is False


def test_default_call_keeps_whisper_defaults(fake_model, audio_path):
    transcribe.transcribe(audio_path, language="ja")

    assert "beam_size" not in fake_model.calls[0]


def test_model_gets_two_workers(monkeypatch):
    import sys
    from types import ModuleType

    seen = {}
    fake = ModuleType("faster_whisper")
    fake.WhisperModel = lambda *a, **k: seen.update(k) or object()
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    monkeypatch.setattr(transcribe, "_MODELS", {})
    # The pool size comes from this box's free RAM at import time, so pin it:
    # the test checks the model gets the pool's workers, not how much RAM the
    # machine running pytest happens to have free.
    monkeypatch.setattr(transcribe, "WHISPER_WORKERS", 2)
    transcribe.warm_up()
    assert seen["num_workers"] == 2


def test_warm_up_does_not_start_when_the_var_is_unset(monkeypatch):
    import main

    monkeypatch.delenv("SHADOW_WHISPER_WARM", raising=False)
    assert main._whisper_warm_up_wanted() is False


def test_warm_up_is_off_under_pytest_even_when_opted_in(monkeypatch):
    import main

    monkeypatch.setenv("SHADOW_WHISPER_WARM", "1")
    assert main._whisper_warm_up_wanted() is False

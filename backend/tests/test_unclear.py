"""transcribe.unclear_reason: hard rejects, the soft score, the blocklist."""

import pytest

import transcribe

CLEAR = {"text": "今日はいい天気ですから、公園へ散歩に行きます", "language": "ja", "avg_logprob": -0.26,
         "no_speech_prob": 0.01, "compression_ratio": 0.85, "duration_after_vad": 4.4, "duration": 4.4,
         "word_probs": [0.94, 0.9, 0.95, 0.8, 0.53, 0.99], "language_probability": 0.99}


def _r(**over):
    return {**CLEAR, **over}


def test_clear_sentence_passes():
    assert transcribe.unclear_reason(CLEAR, "ja") is None


def test_clear_short_take_passes_without_word_scores():
    r = {"text": "はい", "language": "ja", "avg_logprob": -0.3, "no_speech_prob": 0.02,
         "duration_after_vad": 0.8, "duration": 1.0, "word_probs": [0.1, 0.02]}
    assert transcribe.unclear_reason(r, "ja") is None


@pytest.mark.parametrize("over,reason", [
    ({"text": "。"}, "empty"),
    ({"text": ""}, "empty"),
    ({"duration_after_vad": 0.3}, "vad"),
    ({"compression_ratio": 2.6}, "compression"),
    ({"no_speech_prob": 0.85}, "no_speech"),
    ({"avg_logprob": -1.6}, "logprob"),
])
def test_each_hard_reject(over, reason):
    assert transcribe.unclear_reason(_r(**over), "ja") == reason


def test_hebrew_logprob_floor_is_lower():
    r = _r(language="he", avg_logprob=-1.6, text="שלום מה שלומך היום")
    assert transcribe.unclear_reason(r, "he") is None
    assert transcribe.unclear_reason({**r, "avg_logprob": -1.9}, "he") == "logprob"


def test_one_soft_point_passes_two_reject():
    one = _r(avg_logprob=-1.2)
    assert transcribe.unclear_reason(one, "ja") is None
    two = _r(avg_logprob=-1.2, word_probs=[0.4, 0.5, 0.3, 0.6])
    assert transcribe.unclear_reason(two, "ja") == "score:logprob+wp_mean"


def test_word_points_skipped_under_three_words():
    r = _r(avg_logprob=-1.2, word_probs=[0.1, 0.1])
    assert transcribe.unclear_reason(r, "ja") is None


def test_lang_prob_counts_only_when_auto_detected():
    r = _r(avg_logprob=-1.2, language_probability=0.4)
    assert transcribe.unclear_reason(r, "ja", auto_detected=False) is None
    assert transcribe.unclear_reason(r, "ja", auto_detected=True) == "score:logprob+lang_prob"


def test_cjk_rate_limit_differs():
    text = "あ" * 30
    r = _r(text=text, duration_after_vad=2.0, duration=2.0, avg_logprob=-1.2)
    assert transcribe.unclear_reason(r, "ja") == "score:logprob+rate"  # 15 chars/s over 12
    en = _r(text="a" * 30, language="en", duration_after_vad=2.0, duration=2.0, avg_logprob=-1.2)
    assert transcribe.unclear_reason(en, "en") is None  # 15 letters/s under 25


@pytest.mark.parametrize("text,lang", [
    ("ご視聴ありがとうございました。", "ja"),
    ("Thanks for watching!", "en"),
    ("  thank you for watching ", "en"),
])
def test_blocklist_whole_transcript_rejects(text, lang):
    r = {"text": text, "language": lang, "avg_logprob": -0.4, "no_speech_prob": 0.4,
         "duration_after_vad": 1.0, "duration": 2.0}
    assert transcribe.unclear_reason(r, lang) == "blocklist"


def test_blocklist_hit_inside_a_longer_sentence_is_fine():
    r = {"text": "Thanks for watching my little brother play", "language": "en", "avg_logprob": -0.4,
         "no_speech_prob": 0.05, "duration_after_vad": 3.0, "duration": 3.0}
    assert transcribe.unclear_reason(r, "en") is None


def test_blocklist_all_segments_reject():
    r = {"text": "Thank you. Bye.", "language": "en", "avg_logprob": -0.4, "no_speech_prob": 0.4,
         "segments": [{"text": "Thank you."}, {"text": "Bye."}]}
    assert transcribe.unclear_reason(r, "en") == "blocklist"


def test_short_clear_thank_you_passes_with_good_scores():
    r = {"text": "Thank you.", "language": "en", "avg_logprob": -0.2, "no_speech_prob": 0.02,
         "duration_after_vad": 1.6, "duration": 2.0}
    assert transcribe.unclear_reason(r, "en") is None


def test_hebrew_blocklist_is_only_a_point():
    r = {"text": "תודה רבה", "language": "he", "avg_logprob": -0.4, "no_speech_prob": 0.1,
         "duration_after_vad": 1.0, "duration": 1.0}
    assert transcribe.unclear_reason(r, "he") is None
    assert transcribe.unclear_reason({**r, "avg_logprob": -1.2}, "he") == "score:blocklist+logprob"


def test_decision_logs_one_line(caplog):
    with caplog.at_level("INFO", logger="transcribe"):
        transcribe.unclear_reason(CLEAR, "ja")
    assert sum("unclear?" in m for m in caplog.messages) == 1

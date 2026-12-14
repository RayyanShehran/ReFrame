import io
import json
import urllib.error

import pytest

import local_vision as vision


def test_mode_is_off_unless_the_setting_turns_it_on(monkeypatch):
    monkeypatch.delenv("REFRAME_ACCURATE_CAPTIONS", raising=False)
    assert not vision.enabled()
    for value in ("local", "on", "1", "TRUE"):
        monkeypatch.setenv("REFRAME_ACCURATE_CAPTIONS", value)
        assert vision.enabled()
    monkeypatch.setenv("REFRAME_ACCURATE_CAPTIONS", "off")
    assert not vision.enabled()


def test_only_a_loopback_ollama_is_ever_called(monkeypatch):
    monkeypatch.delenv("REFRAME_OLLAMA_URL", raising=False)
    assert vision.base_url() == "http://127.0.0.1:11434"
    monkeypatch.setenv("REFRAME_OLLAMA_URL", "http://localhost:11500/")
    assert vision.base_url() == "http://localhost:11500"
    for remote in ("http://192.168.1.5:11434", "https://ollama.example.com", "ftp://127.0.0.1"):
        monkeypatch.setenv("REFRAME_OLLAMA_URL", remote)
        with pytest.raises(ValueError, match="loopback"):
            vision.base_url()


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_absent_ollama_or_model_is_a_clean_skip_with_a_clear_message(monkeypatch):
    monkeypatch.delenv("REFRAME_OLLAMA_URL", raising=False)

    def refused(request, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(vision.urllib.request, "urlopen", refused)
    ok, message = vision.available()
    assert not ok and "Ollama is not running" in message
    tags = {"models": [{"name": "llava:7b"}]}
    monkeypatch.setattr(
        vision.urllib.request, "urlopen", lambda r, timeout: Reply(json.dumps(tags).encode())
    )
    ok, message = vision.available()
    assert not ok and "ollama pull qwen2.5vl:3b" in message
    tags["models"].append({"name": "qwen2.5vl:3b"})
    assert vision.available() == (True, "")


def test_a_read_sends_the_crop_and_prompt_to_the_local_model_only(monkeypatch):
    monkeypatch.delenv("REFRAME_OLLAMA_URL", raising=False)
    sent = {}

    def chat(request, timeout):
        sent["url"], sent["body"] = request.full_url, json.loads(request.data)
        return Reply(json.dumps({"message": {"content": " No, I'm serious, Soph. \n"}}).encode())

    monkeypatch.setattr(vision.urllib.request, "urlopen", chat)
    assert vision.read(b"png bytes", vision.LINE_PROMPT, 30) == "No, I'm serious, Soph."
    assert sent["url"] == "http://127.0.0.1:11434/api/chat"
    assert sent["body"]["model"] == "qwen2.5vl:3b"
    assert sent["body"]["options"]["temperature"] == 0
    message = sent["body"]["messages"][0]
    assert message["content"] == vision.LINE_PROMPT and message["images"]
    assert "NONE" in vision.LINE_PROMPT and "watermark" in vision.LINE_PROMPT


def test_lines_without_letters_are_dropped():
    assert vision.has_letters("but who knows")
    assert vision.has_letters("...and (197)")  # has letters: left to the confirmation guard
    for invented in ("100", "12:25", "...", "", "NONE "[:0]):
        assert not vision.has_letters(invented)


def test_whole_word_sequence_matches_ignore_case_punctuation_and_line_breaks():
    one_line = "Okay. But I'm never gonna do any of that, anyway."
    two_lines = "Okay. But I'm never gonna\ndo any of that, anyway."
    assert vision.words(one_line) == vision.words(two_lines)
    assert vision.confirms(one_line, two_lines)
    assert vision.confirms("I know that I'll love", "i know that i'll love!")
    assert not vision.confirms("but who", "but what")  # a different word is not a match


def test_a_word_by_word_reveal_confirms_by_growing_the_same_words():
    assert vision.confirms("Always gonna love you", "Always gonna love you too.")
    assert vision.confirms("May", "Maybe") is False  # a longer word is not the same words
    assert vision.confirms("Maybe we", "Maybe we get married")
    assert not vision.confirms("and I like", "I like th")  # lost its first word
    assert not vision.confirms("Always gonna love you too", "Always gonna love")  # shrank
    assert not vision.confirms("", "anything")


def test_a_line_is_confirmed_by_any_line_of_a_whole_frame_read():
    frame = "Okay. But I'm never gonna\ndo any of that, anyway.\nWell, that's okay, too."
    assert vision.confirms("Well, that's okay, too.", frame)
    assert vision.confirms("do any of that, anyway. Well", frame)  # across a line break
    assert not vision.confirms("that's okay", frame)  # must start where a line starts
    assert not vision.confirms("Well, that's fine", frame)


def test_ocr_or_handwriting_agreement_within_three_seconds_skips_the_extra_read():
    main = [(120, "Always"), (300, "Think I'll take that"), (900, "Maybe we")]
    assert vision.main_agrees("always", 135, main)
    assert vision.main_agrees("Think i'll take that", 390, main)  # exactly 3 s away
    assert not vision.main_agrees("Think i'll take that", 391, main)
    assert not vision.main_agrees("Maybe we get", 900, main)  # different words

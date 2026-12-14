"""Optional local vision model for "accurate captions" (Ollama, qwen2.5vl:3b).

Off by default: REFRAME_ACCURATE_CAPTIONS=local turns it on. It only ever calls an Ollama server
on this machine (REFRAME_OLLAMA_URL, loopback only, default http://127.0.0.1:11434): no network
calls and no API keys. Model setup is explicit (`ollama pull qwen2.5vl:3b`); nothing downloads.
The guards here are pure functions; automatic_captions decides where readings may be used.
"""

import base64
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

MODEL = "qwen2.5vl:3b"
SETTING = "REFRAME_ACCURATE_CAPTIONS"
URL_SETTING = "REFRAME_OLLAMA_URL"
DEFAULT_URL = "http://127.0.0.1:11434"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}

LINE_PROMPT = (
    "This image is a crop around one line of text burned into a short video. "
    "Transcribe exactly the on-screen caption or subtitle text you can see, keeping its words, "
    "capitalization and punctuation. Ignore usernames, watermarks, logos and text that belongs "
    "to the scene (signs, newspapers, clothing). Transcribe only characters that are visible: do "
    "not complete partly drawn, cut off or hidden words. If the image shows no caption text, "
    "reply NONE. Reply with the caption text only, nothing else."
)
FRAME_PROMPT = (
    "This image is one whole frame of a short video. Transcribe exactly the burned-in caption or "
    "subtitle text you can see, keeping its words, capitalization and punctuation, one caption "
    "line per output line, top to bottom. Ignore usernames, watermarks, logos and text that "
    "belongs to the scene (signs, newspapers, clothing). Transcribe only characters that are "
    "visible: do not complete partly drawn, cut off or hidden words. If the frame shows no "
    "caption text, reply NONE. Reply with the caption text only, nothing else."
)


def enabled():
    return os.environ.get(SETTING, "").strip().casefold() in {"local", "on", "1", "true"}


def base_url():
    url = os.environ.get(URL_SETTING, "").strip() or DEFAULT_URL
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in LOOPBACK:
        raise ValueError(f"{URL_SETTING} must be a loopback http address (this machine only).")
    return url.rstrip("/")


def available(timeout=2):
    """(True, "") when Ollama answers locally and the model is pulled; else (False, reason)."""
    try:
        url = base_url()
        with urllib.request.urlopen(
            urllib.request.Request(f"{url}/api/tags"), timeout=timeout
        ) as r:
            names = {m.get("name") for m in json.loads(r.read()).get("models", [])}
    except ValueError as error:
        return False, f"Accurate captions skipped: {error}"
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return False, "Accurate captions skipped: Ollama is not running on this computer."
    if MODEL not in names:
        return False, f"Accurate captions skipped: run `ollama pull {MODEL}` first."
    return True, ""


def read(png, prompt, timeout):
    """One image through the local model; returns its text reply (stripped)."""
    body = json.dumps(
        {
            "model": MODEL,
            "stream": False,
            "keep_alive": "10m",
            "options": {"temperature": 0, "num_predict": 128},
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                    "images": [base64.standard_b64encode(png).decode("ascii")],
                }
            ],
        }
    ).encode()
    request = urllib.request.Request(
        f"{base_url()}/api/chat", body, {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())["message"]["content"].strip()


def has_letters(text):
    """Guard 1: a reading with no letter (e.g. "100", "12:25") is never a caption."""
    return any(c.isalpha() for c in text)


def words(text):
    """The reading's word sequence: case, punctuation and line breaks ignored."""
    return tuple(re.findall(r"[^\W_]+", text.casefold().replace("’", "'").replace("'", "")))


def confirms(first, second):
    """Guard 2: a second reading confirms the first when it has the same words, or the same words
    followed by later ones (a word-by-word reveal). The words may start on any line of the
    second reading, since a whole-frame read also returns the caption's other lines."""
    a, lines = words(first), second.split("\n")
    return bool(a) and any(words("\n".join(lines[k:]))[: len(a)] == a for k in range(len(lines)))


def main_agrees(text, frame, readings, window=90):
    """True when OCR or the handwriting model read the same words within 3 s (90 frames)."""
    key = words(text)
    return bool(key) and any(
        abs(other - frame) <= window and words(seen) == key for other, seen in readings
    )

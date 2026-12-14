"""Accurate captions: the local vision model fills only the gaps main leaves (no real model)."""

import shutil
import subprocess
import threading
import time

import pytest

import automatic_captions as automatic
import captions
import color_analysis as color
import font_assets as fonts
import local_vision
from tests.test_video_render import local as local  # noqa: F401
from tests.test_video_render import prepared

LINE = automatic.match.Rectangle(x=0.2, y=0.7, width=0.6, height=0.06)


def fake_decode(frames):
    Image = pytest.importorskip("PIL.Image")  # crops are PNGs; CI installs no optional extras

    return {f: Image.new("RGB", (640, 360), (f % 255, 40, 40)) for f in frames}


def run_fill(texts, main=(), reads=120, confirms=40, gaps=None, rect=LINE):
    """texts: {frame: model reply}; returns (accepted, stats, frames the model was asked)."""
    asked = []

    def read_text(frame, rect, png, prompt):
        asked.append(frame)
        return texts.get(frame, "NONE")

    gaps = sorted({f for f in texts if f % 15 == 0}) if gaps is None else gaps
    accepted, stats = automatic.vision_fill(
        gaps,
        lambda f: [rect],
        fake_decode,
        read_text,
        list(main),
        total=3000,
        reads=reads,
        confirms=confirms,
    )
    return accepted, stats, asked


def texts_of(accepted):
    return {f: [row[1] for row in rows] for f, rows in accepted.items()}


def test_lines_read_on_two_frames_are_kept_and_no_letter_lines_dropped():
    accepted, stats, asked = run_fill({300: "but who knows", 315: "but who knows", 450: "100"})
    assert texts_of(accepted) == {300: ["but who knows"], 315: ["but who knows"]}
    assert stats["dropped_no_letters"] == 1 and stats["confirm_reads"] == 0
    assert sorted(asked) == [300, 315, 450]


def test_guards_apply_to_each_line_of_a_reading():
    accepted, stats, asked = run_fill(
        {300: "Okay. But I'm never gonna\nWell, that's okay, too.", 315: "Well that's okay too"}
    )
    # The shared line is read on two frames; the other needs (and fails) its extra read.
    assert texts_of(accepted) == {300: ["Well, that's okay, too."], 315: ["Well that's okay too"]}
    assert stats["confirm_reads"] == 1 and stats["rejected_unconfirmed"] == 1
    assert sorted(asked) == [300, 308, 315]


def test_whole_frame_lines_need_ocr_agreement():
    # Scene text read on two whole frames (a birthday sign) is not a caption.
    texts = {390: "Happy Birthday!", 420: "HAPPY BIRTHDAY\nbut who knows"}
    accepted, stats, asked = run_fill(texts, main=[(450, "but who knows")], rect=None)
    assert texts_of(accepted) == {420: ["but who knows"]}
    assert stats["rejected_scene_text"] == 2 and stats["confirm_reads"] == 0
    assert sorted(asked) == [390, 420]


def test_ocr_agreement_skips_the_extra_read():
    accepted, stats, asked = run_fill({120: "Always"}, main=[(135, "always")])
    assert texts_of(accepted) == {120: ["Always"]}
    assert stats["confirmed_by_main"] == 1 and stats["confirm_reads"] == 0 and asked == [120]


def test_a_single_frame_line_is_confirmed_by_one_extra_read_0_25_s_later():
    accepted, stats, asked = run_fill(
        {
            255: "Maybe we get married one day",
            263: "Maybe we get married\none day",  # same words, other line breaks
            135: "Always gonna love you",
            143: "Always gonna love you too",  # word-by-word reveal
            285: "...and (197)",
            293: "NONE",  # invented on an empty crop: not confirmed
            540: "but what",
            548: "but who",  # a different word: not confirmed
        },
        gaps=[135, 255, 285, 540],
    )
    assert texts_of(accepted) == {
        135: ["Always gonna love you"],
        255: ["Maybe we get married one day"],
    }
    assert stats["confirm_reads"] == 4 and stats["rejected_unconfirmed"] == 2
    assert sorted(asked) == [135, 143, 255, 263, 285, 293, 540, 548]


def test_model_reads_are_capped_per_video():
    texts = {f: f"line {f}" for f in range(0, 3000, 15)}
    accepted, stats, asked = run_fill(texts, reads=10, confirms=3)
    assert stats["reads"] == 10 and stats["confirm_reads"] == 3 and len(asked) == 13
    assert len(accepted) == 0  # every line differs, and only 3 could be confirmed


def test_readings_fill_only_the_gaps_main_leaves():
    a = automatic.Detection("Main caption", LINE, 90)
    b = automatic.Detection("Later main caption", LINE, 90)
    dropped = automatic.Detection("Dropped by main", LINE, 90)
    v = automatic.Detection("Recovered", LINE, 90, recognizer="vision")
    w = automatic.Detection("Recovered more", LINE, 90, recognizer="vision")
    changes = [(0, a), (60, dropped), (120, b)]
    segments = [(60, 75, v), (75, 90, v), (90, 100, w)]
    merged = automatic.merge_vision(changes, segments, 300)
    assert [(f, d.text if d else None) for f, d in merged] == [
        (0, "Main caption"),
        (60, "Recovered"),
        (90, "Recovered more"),
        (100, "Dropped by main"),  # what main showed resumes; the cue loop drops it again
        (120, "Later main caption"),
    ]
    assert automatic.merge_vision(changes, [], 300) == changes


def test_gaps_are_the_time_main_captions_leave_free():
    covered = [(40, 80), (100, 200)]
    assert automatic.free_pieces(covered, 30, 45) == [(30, 40)]
    assert automatic.free_pieces(covered, 75, 90) == [(80, 90)]  # a sliver after a caption
    assert automatic.free_pieces(covered, 45, 60) == []
    grid = [0, 15, 30, 45, 60, 75, 90, 105, 195]
    assert automatic.gap_frames(covered, grid, 205) == [0, 15, 30, 75, 90, 195]


def caption_project(local):
    """A 2 s clip with one printed caption from 0.2 s to 1.1 s; returns a detect() runner."""
    client, directory, _ = local
    fixture = directory / "vision-input.mp4"
    stage = directory / "vision-subtitle"
    stage.mkdir()
    face = fonts.builtin("poppins-bold")
    track = captions.Track(
        schema_version=2,
        enabled=True,
        cues=[
            captions.Cue(
                start=0.2,
                end=1.1,
                text="FIRST VISIBLE WORDS",
                appearance=captions.Appearance(
                    style=captions.Style(font=face.choice, size_percent=10.0, color="yellow"),
                    font_binding=face,
                ),
            )
        ],
    )
    ready = fonts.prepare_track("fixture", track, stage, time.monotonic() + 20)
    subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x204020:s=640x360:r=30:d=2",
            "-vf",
            captions.subtitle_filter(track, stage, 640, 360, ready[:2]),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(fixture),
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )
    saved, _, _ = prepared(client, directory, fixture)
    pid = saved["id"]
    if not automatic.ocr.inspect_capability(stage, time.monotonic() + 10)["available"]:
        pytest.skip("Pinned OCR executable/assets absent")

    def detect(name):
        output = directory / name
        output.mkdir()
        return automatic.detect(
            pid, color.source(pid), output, threading.Event(), time.monotonic() + 600
        )

    return detect


def test_accurate_captions_skip_cleanly_when_ollama_is_absent(local, monkeypatch):
    """Mode on but no local model: exactly the mode-off result, plus one clear notice."""
    detect = caption_project(local)
    monkeypatch.delenv(local_vision.SETTING, raising=False)
    off_cues, off_notes, off = detect("vision-off")
    monkeypatch.setenv(local_vision.SETTING, "local")
    monkeypatch.setattr(
        local_vision, "available", lambda: (False, "Accurate captions skipped: test.")
    )
    monkeypatch.setattr(local_vision, "read", lambda *a: pytest.fail("no model call"))
    on_cues, on_notes, on = detect("vision-on")
    assert [(c.start, c.end, c.text) for c in on_cues] == [
        (c.start, c.end, c.text) for c in off_cues
    ]
    assert "Accurate captions skipped: test." in on_notes
    assert not any("Accurate captions" in note for note in off_notes)
    assert on["vision"]["status"] == "unavailable" and off["vision"]["status"] == "off"


def test_a_slow_or_stuck_model_keeps_mains_result(local, monkeypatch):
    """A model that times out, or a model stage out of time, never changes main's captions."""
    detect = caption_project(local)
    off_cues, _, _ = detect("vision-off")
    monkeypatch.setenv(local_vision.SETTING, "local")
    monkeypatch.setattr(local_vision, "available", lambda: (True, ""))

    def stuck(*a):
        raise TimeoutError("timed out")

    monkeypatch.setattr(local_vision, "read", stuck)
    original = automatic.vision_fill
    monkeypatch.setattr(
        automatic,
        "vision_fill",
        lambda gaps, crops_for, *rest, **kw: original(
            gaps, lambda f: [automatic.VISION_DEFAULT_LINE], *rest, **kw
        ),
    )
    cues, notes, evidence = detect("vision-stuck")
    assert [(c.start, c.end, c.text) for c in cues] == [(c.start, c.end, c.text) for c in off_cues]
    assert evidence["vision"]["status"] == "stopped early"
    assert any("stopped early" in note for note in notes)

    def out_of_time(*a, **kw):
        raise automatic.engine.ProbeTimeout("deadline")

    monkeypatch.setattr(automatic, "vision_fill", out_of_time)
    cues, _, evidence = detect("vision-late")
    assert [(c.start, c.end, c.text) for c in cues] == [(c.start, c.end, c.text) for c in off_cues]
    assert evidence["vision"]["status"] == "stopped early"


def test_accurate_captions_fill_a_gap_and_reuse_cached_readings(local, monkeypatch):
    """Mocked model: gaps get a caption, main's cue stays, and reruns hit the cache."""
    detect = caption_project(local)
    off_cues, _, _ = detect("vision-off")
    calls = []
    monkeypatch.setenv(local_vision.SETTING, "local")
    monkeypatch.setattr(local_vision, "available", lambda: (True, ""))
    monkeypatch.setattr(local_vision, "read", lambda *a: calls.append(a) or "HELLO THERE")
    original = automatic.vision_fill
    # Blank gaps have no ink signal, so ask about a caption line as if discovery found one.
    monkeypatch.setattr(
        automatic,
        "vision_fill",
        lambda gaps, crops_for, *rest, **kw: original(
            gaps, lambda f: [automatic.VISION_DEFAULT_LINE], *rest, **kw
        ),
    )
    cues, notes, evidence = detect("vision-on")
    filled = [c for c in cues if c.text == "HELLO THERE"]
    main = [(c.start, c.end, c.text) for c in cues if c.text != "HELLO THERE"]
    assert filled and main == [(c.start, c.end, c.text) for c in off_cues]
    assert all(c.end <= m[0] or c.start >= m[1] for c in filled for m in main)
    vision = evidence["vision"]
    assert vision["status"] == "ran" and vision["reads"] == len(calls) + vision["cached"]
    assert any("Accurate captions" in note for note in notes)
    before = len(calls)
    _, _, again = detect("vision-again")
    assert len(calls) == before and again["vision"]["cached"] == again["vision"]["reads"]

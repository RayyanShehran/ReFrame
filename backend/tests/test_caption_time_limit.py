"""The caption reader's last steps: no repeated work, stoppable, and never the end of a Generate."""

import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

import automatic_captions as automatic
import color_analysis as color
from tests.test_automatic_captions import detection
from tests.test_last_picture import no_text as no_text  # noqa: F401
from tests.test_last_picture import read_captions, video
from tests.test_video_render import local as local  # noqa: F401

LIMIT = "Caption reading ran out of time"


def check(cache, signatures=None, layouts=None, **limits):
    return automatic.completion_evidence(
        cache, signatures or {}, layouts or {}, {}, {}, set(cache), 0, 300, set(), **limits
    )


def lettering(frames, copies):
    """The same areas noted again and again, as every earlier reading is checked in each picture."""
    boxes = [detection("Words").rectangle.model_copy(update={"y": y}) for y in (0.2, 0.4, 0.6)]
    shapes = [bytes([255, 0, 0, 0]), bytes([0, 255, 0, 0]), bytes([0, 0, 255, 0])]
    rows = {
        f: [(box.model_copy(), bytes(shapes[(i + f) % 3])) for i, box in enumerate(boxes)] * copies
        for f in frames
    }
    return rows, {f: [(box, "uncertain") for box in boxes] for f in frames}


def test_repeated_areas_give_the_same_answer_without_repeated_comparisons(monkeypatch):
    frames = range(0, 60, 3)
    compared = []
    real = automatic.glyph_similarity
    monkeypatch.setattr(
        automatic, "glyph_similarity", lambda a, b: compared.append(1) or real(a, b)
    )
    once = check({f: [] for f in frames}, *lettering(frames, 1))
    needed = len(compared)
    compared.clear()
    repeated = check({f: [] for f in frames}, *lettering(frames, 30))
    assert needed and len(compared) == needed
    assert repeated["unresolved_regions"] == once["unresolved_regions"]
    assert repeated["status"] == once["status"] == "partial"


def test_repeated_areas_are_still_counted_one_by_one():
    frames = (0, 15)
    rows, layouts = lettering(frames, 30)
    scenery = {f: [(box, "scenery") for box, _ in layouts[f]] for f in frames}
    assert check({f: [] for f in frames}, rows, scenery)["resolved"] == {"non_text_scenery": 180}


def test_out_of_time_is_incomplete_even_when_every_reading_is_good():
    cache = {f: [detection("Clear words")] for f in (0, 15, 30)}
    assert check(cache)["status"] == "complete"
    result = check(cache, deadline=time.monotonic() - 1)
    assert result["status"] == "partial"
    assert result["reason"].startswith(LIMIT)
    assert [(r["start"], r["end"], r["reason"]) for r in result["unresolved_regions"]] == [
        (0, 10, "evidence_limit")
    ]
    automatic.captions.CompletionEvidence.model_validate(result)


def test_time_is_checked_between_pictures_and_keeps_what_was_found(monkeypatch):
    weak = detection("Unclear words")
    weak.minimum_confidence = 40
    calls = []

    def guard(stop, deadline):
        calls.append(deadline)
        if len(calls) == 3:
            raise automatic.engine.ProbeTimeout

    monkeypatch.setattr(automatic.color, "guard", guard)
    result = check({f: [weak] for f in (0, 15, 90, 105)}, deadline=5)
    assert calls == [5, 5, 5]
    assert [r["reason"] for r in result["unresolved_regions"]] == [
        "unreadable_caption",
        "evidence_limit",
    ]
    assert result["unresolved_regions"][1]["start"] == 3


def test_cancel_stops_the_final_step():
    stop = threading.Event()
    stop.set()
    with pytest.raises(automatic.engine.RetrievalFailure) as error:
        check({0: [detection("Clear words")]}, stop=stop)
    assert error.value.code == "interrupted"


@pytest.fixture
def two_captions(no_text, monkeypatch):  # noqa: F811
    """A dark second reads FIRST CAPTION WORDS and a brighter one SECOND CAPTION WORDS."""
    run = automatic.engine.run_command

    def recognize(args, *rest, **kwargs):
        result = run(args, *rest, **kwargs)
        if args[0] != "no-text-recognizer":
            return result
        from PIL import Image

        with Image.open(args[1]) as image:
            bright = image.convert("L").resize((1, 1)).getpixel((0, 0)) > 90
        word = "SECOND" if bright else "FIRST"
        rows = "".join(
            f"5\t1\t1\t1\t1\t{i + 1}\t{200 + i * 200}\t300\t180\t40\t95\t{text}\n"
            for i, text in enumerate((word, "CAPTION", "WORDS"))
        )
        return subprocess.CompletedProcess(args, 0, result.stdout + rows.encode(), b"")

    monkeypatch.setattr(automatic.engine, "run_command", recognize)
    monkeypatch.setattr(automatic.match, "read", lambda *_: {"revision": 1})


def two_part_video(path):
    second = "drawbox=c=0x909090:t=fill:enable='gte(t,1)'"
    return video(path, "30", 60, "-vf", second, picture="color=c=0x202020:s=640x360")


def test_a_slow_final_step_keeps_the_captions_as_incomplete(local, two_captions, monkeypatch):  # noqa: F811
    real, given = automatic.completion_evidence, {}

    def too_slow(*args, **kwargs):
        given.update(kwargs)
        return real(*args, **{**kwargs, "deadline": time.monotonic() - 1})

    monkeypatch.setattr(automatic, "completion_evidence", too_slow)
    began = time.monotonic()
    cues, notes, evidence = read_captions(local, two_part_video(local[1] / "two.mp4"))
    assert [c.text for c in cues] == ["FIRST CAPTION WORDS", "SECOND CAPTION WORDS"]
    assert evidence["completion"]["status"] == "partial" and evidence["unreadable_samples"] == 1
    assert any(note.startswith(LIMIT) for note in notes)
    assert isinstance(given["stop"], threading.Event)
    # It ends before the whole reading's limit (120 s here), so the last source check still fits.
    assert given["deadline"] <= began + 120 - automatic.SOURCE_CHECK_SECONDS + 5


def test_captions_prepared_before_time_ran_out_are_kept(local, two_captions, monkeypatch):  # noqa: F811
    path = two_part_video(local[1] / "two.mp4")
    late = [0]
    monkeypatch.setattr(
        automatic,
        "time",
        SimpleNamespace(monotonic=lambda: time.monotonic() + late[0], sleep=time.sleep),
    )
    real = automatic.fit_width

    def slow(*args):
        late[0] = 1000
        return real(*args)

    monkeypatch.setattr(automatic, "fit_width", slow)
    cues, notes, evidence = read_captions(local, path)
    assert [c.text for c in cues] == ["FIRST CAPTION WORDS"]
    assert evidence["completion"]["status"] == "partial"
    region = evidence["completion"]["unresolved_regions"][-1]
    assert region["reason"] == "evidence_limit" and region["start"] == pytest.approx(1, abs=0.04)
    assert any(note.startswith(LIMIT) for note in notes)


def test_a_caption_begun_in_time_may_finish(local, two_captions, monkeypatch):  # noqa: F811
    """One caption's font measuring takes a few seconds on a busy PC; that must not end it all."""
    given = {}
    real = automatic.appearance.render_sample

    def measured(*args, **kwargs):
        given.setdefault("deadline", args[7])
        return real(*args, **kwargs)

    monkeypatch.setattr(automatic.appearance, "render_sample", measured)
    path = two_part_video(local[1] / "two.mp4")
    began = time.monotonic()
    assert len(read_captions(local, path)[0]) == 2
    # The reading has 120 s here and captions are due 10 s before that: 110 s, plus 4 s.
    assert 114 <= given["deadline"] - began <= 119
    # What is left still covers the final step and the last source check.
    assert automatic.CUE_SECONDS + automatic.SOURCE_CHECK_SECONDS <= 6


def test_cancel_during_the_final_step_stops_the_reading(local, two_captions, monkeypatch):  # noqa: F811
    client, directory, _ = local
    from tests.test_video_render import prepared

    saved, _, _ = prepared(client, directory, two_part_video(directory / "two.mp4"))
    stage = directory / "caption-stage"
    stage.mkdir()
    stop = threading.Event()
    real, finished = automatic.completion_evidence, []

    def cancelled(*args, **kwargs):
        stop.set()
        result = real(*args, **kwargs)
        finished.append(result)
        return result

    monkeypatch.setattr(automatic, "completion_evidence", cancelled)
    with pytest.raises(automatic.engine.RetrievalFailure) as error:
        automatic.detect(
            saved["id"], color.source(saved["id"]), stage, stop, time.monotonic() + 120
        )
    assert error.value.code == "interrupted" and not finished

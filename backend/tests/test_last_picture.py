"""Pictures are asked for by time; none may be asked for after a video's real last picture."""

import json
import math
import shutil
import subprocess
import threading
import time
import uuid
from types import SimpleNamespace

import pytest

import automatic_captions as automatic
import color_analysis as color
import edit_plan
import frame_preview
import generation
import grading
import reference_motion
import video_render as render
from references import ReferenceError
from tests.test_video_render import local as local  # noqa: F401
from tests.test_video_render import prepared

NTSC = "24000/1001"
# (frame rate, pictures): where the last picture is, compared with the last 1/30 s step asked for.
ENDINGS = [
    pytest.param(NTSC, 48, id="23.976-just-before"),
    pytest.param(NTSC, 47, id="23.976-after"),
    pytest.param("15", 30, id="15-one-step-before"),
    pytest.param("30", 60, id="30-exactly-on"),
    pytest.param("60", 120, id="60-after"),
    pytest.param(NTSC, 12, id="23.976-half-a-second"),
    pytest.param(NTSC, 2, id="23.976-two-pictures"),
    pytest.param("30", 1, id="30-one-picture"),
    pytest.param("60", 2, id="60-two-pictures"),
]


def video(path, rate, pictures, *extra, picture="testsrc2=s=128x72"):
    """A real clip; by default its picture changes every frame."""
    subprocess.run(
        [
            *(shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "lavfi"),
            *("-i", f"{picture}:r={rate}", "-frames:v", str(pictures)),
            *("-c:v", "libx264", "-pix_fmt", "yuv420p", *extra, str(path)),
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )
    return path


@pytest.fixture
def no_text(monkeypatch):
    """The real caption reader with a text recognizer that finds no words."""
    monkeypatch.setattr(
        automatic.ocr,
        "inspect_capability",
        lambda *_: {"available": True, "engine_version": "test", "assets_commit": "a" * 40},
    )
    monkeypatch.setattr(automatic.ocr, "executable", lambda: "no-text-recognizer")
    monkeypatch.setattr(automatic.handwriting, "available", lambda: False)
    monkeypatch.setattr(automatic.local_vision, "enabled", lambda: False)
    run = automatic.engine.run_command
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num"
        "\tleft\ttop\twidth\theight\tconf\ttext\n"
        "1\t1\t0\t0\t0\t0\t0\t0\t960\t540\t-1\t\n"
    ).encode()

    def recognize(args, *rest, **kwargs):
        if args[0] == "no-text-recognizer":
            return subprocess.CompletedProcess(args, 0, header, b"")
        return run(args, *rest, **kwargs)

    monkeypatch.setattr(automatic.engine, "run_command", recognize)


def read_captions(local, path):
    client, directory, _ = local
    saved, _, _ = prepared(client, directory, path)
    stage = directory / "caption-stage"
    stage.mkdir()
    return automatic.detect(
        saved["id"], color.source(saved["id"]), stage, threading.Event(), time.monotonic() + 120
    )


@pytest.mark.parametrize("rate,pictures", ENDINGS)
def test_caption_reading_reaches_the_end_of_every_video(local, no_text, rate, pictures):
    cues, _, evidence = read_captions(local, video(local[1] / "ending.mp4", rate, pictures))
    assert cues == []
    completion = evidence["completion"]
    assert completion["observed_discovery_frames"] == completion["discovery_frames"]
    assert not any(r["reason"] == "unobserved_interval" for r in completion["unresolved_regions"])


def spoil(path, pictures):
    """Overwrite the stored data of these pictures ("all" for every one), so they cannot decode."""
    listed = subprocess.run(
        [
            *(shutil.which("ffprobe"), "-v", "error", "-select_streams", "v:0"),
            *("-show_entries", "packet=pos,size", "-of", "json", str(path)),
        ],
        check=True,
        capture_output=True,
        timeout=20,
    ).stdout
    packets = json.loads(listed)["packets"]
    with path.open("r+b") as file:
        for i, packet in enumerate(packets):
            if pictures == "all" or i in pictures:
                file.seek(int(packet["pos"]))
                file.write(b"\xff" * int(packet["size"]))
    return path


def intra(path, pictures=90):
    """Every picture stands alone, so a spoiled one leaves its neighbours readable."""
    return video(path, "30", pictures, "-g", "1", "-bf", "0")


def test_one_unreadable_picture_is_skipped_and_disclosed(local, no_text):
    path = spoil(intra(local[1] / "one-bad.mp4"), {45})
    _, notes, evidence = read_captions(local, path)
    assert "1 reference picture(s) could not be read" in notes[0] and "1.5 s" in notes[0]
    completion = evidence["completion"]
    assert completion["observed_discovery_frames"] == completion["discovery_frames"] == 6
    assert not any(r["reason"] == "unobserved_interval" for r in completion["unresolved_regions"])


def test_pictures_beside_an_unreadable_one_are_still_read(tmp_path):
    path = spoil(intra(tmp_path / "one-bad.mp4"), {45})
    deadline = time.monotonic() + 60
    stream, _, _ = render.probe(path, tmp_path, deadline)
    seen = automatic.discovery_images(
        {"path": path}, stream, [43, 44, 45, 46], (64, 36), tmp_path, threading.Event(), deadline
    )
    assert [frame for frame, _ in seen] == [43, 44, 46]


def test_a_longer_unreadable_part_is_reported_as_incomplete(local, no_text):
    path = spoil(intra(local[1] / "gap.mp4"), set(range(28, 62)))
    _, notes, evidence = read_captions(local, path)
    completion = evidence["completion"]
    assert completion["status"] == "partial" and evidence["unreadable_samples"]
    assert "could not be read" in completion["reason"]
    assert "reference picture(s) could not be read" in notes[0]


def test_all_pictures_unreadable_never_counts_as_a_caption_reading(local, no_text):
    path = spoil(intra(local[1] / "all-bad.mp4", 45), "all")
    with pytest.raises(ReferenceError) as error:
        read_captions(local, path)
    # This code keeps "Retry caption reading" and "Continue without captions" on the page.
    assert error.value.code == "caption_unreadable"
    assert "captions were not read" in error.value.message


def test_an_unreadable_picture_does_not_move_or_invent_a_caption_change():
    from tests.test_automatic_captions import detection

    line = detection("Observed words")

    def reading(bad):
        def read(frame):
            if frame in bad:
                raise automatic.UnreadablePicture
            return [line] if frame >= 20 else []

        return read

    assert automatic.track(reading(set()), [0, 15, 30, 45], set())[-1][0] == 20
    # The change is reported at a picture that was read, and an unread grid picture adds none.
    changes = automatic.track(reading({15, 18, 22}), [0, 15, 30, 45], set())
    assert [bool(d) for _, d in changes] == [False, True] and changes[-1][0] in range(20, 31)


@pytest.mark.parametrize("rate,pictures", ENDINGS)
def test_length_in_steps_matches_the_pictures_ffmpeg_gives(tmp_path, rate, pictures):
    path = video(tmp_path / "ending.mp4", rate, pictures)
    _, _, duration = render.probe(path, tmp_path, time.monotonic() + 20)

    def given(fps):
        raw = subprocess.run(
            [
                *(shutil.which("ffmpeg"), "-v", "error", "-i", str(path), "-vf"),
                f"setpts=PTS-STARTPTS,fps={fps}:round=near,scale=16:16,format=gray",
                *("-fps_mode", "passthrough", "-f", "rawvideo", "-"),
            ],
            check=True,
            capture_output=True,
            timeout=20,
        ).stdout
        return len(raw) // 256

    whole = SimpleNamespace(start=0.0, end=duration)
    assert reference_motion.steps(whole, 30, duration) == given(30)
    assert reference_motion.steps(whole, 10, duration) == given(10)
    assert edit_plan.frames(duration) == given(30)  # whole-video caption previews


@pytest.mark.parametrize("rate,pictures", [(NTSC, 48), ("15", 30), ("30", 60), ("60", 120)])
def test_colour_of_a_one_frame_slot_at_the_end(tmp_path, rate, pictures):
    path = video(tmp_path / "ending.mp4", rate, pictures)
    deadline = time.monotonic() + 30
    _, _, duration = render.probe(path, tmp_path, deadline)
    total = math.floor(duration * 30 + 1e-5)
    assert len(grading.sample(path, ((total - 1) / 30, total / 30), tmp_path, deadline))


def test_picture_times_leave_out_pictures_an_edit_list_cuts_off(tmp_path):
    whole = video(tmp_path / "whole.mp4", "30", 60)
    cut = tmp_path / "cut.mp4"
    subprocess.run(
        [
            *(shutil.which("ffmpeg"), "-v", "error", "-ss", "0.5", "-i", str(whole)),
            *("-c", "copy", str(cut)),
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )
    deadline = time.monotonic() + 20
    stream, _, duration = render.probe(cut, tmp_path, deadline)
    times = frame_preview.picture_times(cut, stream, tmp_path, deadline)
    assert len(times) == 45 and times[-1] == pytest.approx(duration - 1 / 30, abs=0.002)


def test_unexpected_failures_say_what_to_do_next():
    captions, other = (
        generation.unexpected("Recreating captions"),
        generation.unexpected("Rendering"),
    )
    assert "not read" in captions and "continue without captions" in captions
    assert "Rendering" in other and "Retry generation" in other
    assert "Details" not in captions + other


def caption_step(local, path):
    """The caption step of Generate with the real reader's own result, not a stand-in for it."""
    client, directory, _ = local
    saved, _, _ = prepared(client, directory, path)
    operation = generation.Operation(
        operation_id=str(uuid.uuid4()), options=generation.Request(captions="reference")
    )
    generation.staging(operation.operation_id).mkdir(parents=True)
    deadline = time.monotonic() + 120
    return operation, lambda: generation.prepare_captions(
        saved["id"], "reference", threading.Event(), deadline, operation
    )


def test_generate_saves_a_complete_caption_reading(local, no_text, monkeypatch):
    operation, run = caption_step(
        local, video(local[1] / "ending.mp4", NTSC, 48, picture="color=c=0x204020:s=128x72")
    )
    kept = {}
    monkeypatch.setattr(
        generation.sequence,
        "read",
        lambda *_: SimpleNamespace(sequence=SimpleNamespace(revision=1)),
    )
    monkeypatch.setattr(
        generation.captions,
        "save",
        lambda *_, visible_binding, **__: kept.update(b=visible_binding),
    )
    run()
    assert kept["b"].completion.status == "no_captions" and operation.caption_review is None


def test_generate_keeps_an_incomplete_reading_for_review(local, no_text):
    path = spoil(intra(local[1] / "gap.mp4"), set(range(28, 62)))
    operation, run = caption_step(local, path)
    with pytest.raises(ReferenceError) as error:
        run()
    assert error.value.code == "caption_partial" and "could not be read" in error.value.message
    assert operation.caption_review.evidence.completion.status == "partial"

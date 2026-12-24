"""Plain black in the reference: found, turned into slots, drawn, and kept by Re-analyse."""

import shutil
import threading
import time

import pytest

import pacing_analysis as pacing

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is required")


def parts(*runs):
    """black_parts of runs of (black share, frames)."""
    found = pacing.black_parts([share for share, count in runs for _ in range(count)])
    return [(event.start_frame, event.frames) for event in found]


def test_plain_black_is_found_at_the_start_middle_and_end():
    assert parts((1, 8), (0.3, 30)) == [(0, 8)]
    assert parts((0.3, 30), (1, 8), (0.3, 30)) == [(30, 8)]
    assert parts((0.3, 30), (1, 8)) == [(30, 8)]
    assert parts((1, 6), (0.3, 30), (1, 7), (0.3, 30), (1, 8)) == [(0, 6), (36, 7), (73, 8)]
    assert parts((1, 40)) == [(0, 40)]


def test_plain_black_needs_five_frames():
    assert parts((0.3, 30), (1, 4), (0.3, 30)) == []
    assert parts((0.3, 30), (1, 5), (0.3, 30)) == [(30, 5)]


def test_a_dark_night_scene_is_not_black():
    # handwritten 736: the blackest frames of eight references outside black itself.
    assert parts((0.3, 30), (0.888, 57), (0.3, 30)) == []
    assert parts((0.3, 30), (0.998, 57), (0.3, 30)) == []
    # Black next to such a scene is still black.
    assert parts((0.888, 40), (1, 8), (0.888, 40)) == [(40, 8)]


def test_only_the_fully_black_part_of_a_fade_is_black():
    down = [(share, 1) for share in (0.3, 0.4, 0.5, 0.65, 0.85, 0.95, 0.99)]
    assert parts((0.3, 30), *down, (1, 6), *down[::-1], (0.3, 30)) == [(37, 6)]
    assert parts((0.3, 30), *down, (1, 3), *down[::-1], (0.3, 30)) == []


def test_title_cards_and_logos_on_black_are_not_plain_black():
    # The text leaves the picture 90% black or more, before, after or on both sides.
    assert parts((0.3, 30), (1, 8), (0.98, 90), (0.3, 30)) == []
    assert parts((0.3, 30), (0.93, 90), (1, 8), (0.3, 30)) == []
    assert parts((0.95, 60), (1, 8), (0.95, 60)) == []
    assert parts((0.95, 60), (0.3, 30)) == []


def source():
    return pacing.color.Source(
        video_id="1", canonical_url="https://www.tiktok.com/@a/video/1", media_sha256="0" * 64
    )


def test_analyses_saved_before_it_load_without_black():
    from tests.test_edit_plan import pacing_blueprint

    saved = pacing_blueprint(source(), (1, 1)).model_dump(mode="json")
    assert saved.pop("blacks") == []
    assert pacing.Blueprint.model_validate(saved).blacks == []


def analysed(path, directory):
    from tests.test_pacing_analysis import source_for

    return pacing.pipeline(source_for(path), directory, threading.Event(), time.monotonic() + 60)[1]


@needs_ffmpeg
@pytest.mark.parametrize("fps", [30, 60])
def test_real_black_is_found_on_its_exact_frames(tmp_path, fps):
    np = pytest.importorskip("numpy")
    from tests.test_camera_motion import encode, scene

    black = np.zeros_like(scene(1, 1)[0])
    shots = [scene(1, 20), [black] * 9, scene(2, 20), [black] * 4, scene(3, 20), [black] * 6]
    frames = [frame for shot in shots for frame in shot for _ in range(fps // 30)]
    path = encode(tmp_path / "gap.mp4", frames, rate=fps)
    result = analysed(path, tmp_path / "stage")
    assert [(e.start_frame, e.frames) for e in result.blacks] == [(20, 9), (73, 6)]
    # The four black frames stay a flash, as before.
    assert [(e.type, e.start_frame, e.frames) for e in result.flashes] == [("black", 49, 4)]

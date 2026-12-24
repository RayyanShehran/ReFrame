"""Cuts hidden by a light leak: moved to where the picture changes, and left alone when unclear."""

import shutil
import threading
import time

import pytest

import beats
import pacing_analysis as pacing
import sequence as sequences

np = pytest.importorskip("numpy")  # Optional visual extra; CI installs it (conftest.py).

import clip_library  # noqa: E402
import framing  # noqa: E402
from tests.test_blur_detection import smear  # noqa: E402
from tests.test_camera_motion import encode, scene  # noqa: E402
from tests.test_pacing_analysis import source_for  # noqa: E402
from tests.test_reanalysis import measures, project, rerun, save, stored  # noqa: E402
from tests.test_video_render import local as local  # noqa: E402, F401

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is required")
LEAK = (0.2, 0.5, 0.8, 0.88, 0.88, 0.8, 0.6, 0.3)  # Strength per frame.


def lit(frames, start, strengths=LEAK, light=250):
    """The frames with a leak from `start`: that much of every pixel is light."""
    out = [frame.astype(float) for frame in frames]
    for i, strength in enumerate(strengths, start):
        out[i] = out[i] * (1 - strength) + light * strength
    return [frame.astype(np.uint8) for frame in out]


def shots(*counts, pan=0.02, level=70):
    """Different dark shots of these lengths, in slow motion, with a real video's contrast."""
    return [f for n, count in enumerate(counts, 1) for f in scene(n, count, 2, level, pan)]


def leaks(frames, cuts, keep=(), flashes=()):
    return pacing.leak_cuts(np, np.stack(frames).astype(np.float32), cuts, keep, flashes)


@pytest.mark.parametrize("cut", [32, 34, 36])
def test_a_leak_over_a_cut_gets_one_cut_where_the_picture_changes(cut):
    frames = lit(shots(cut, 70 - cut), 30)
    # The leak's own cuts, at its start and end, go; those further away are not touched.
    assert leaks(frames, [25, 29, 39, 45]) == ([cut], [29, 39])
    assert leaks(frames, []) == ([cut], [])
    assert leaks(frames, [cut]) == ([], [])
    assert leaks(frames, [cut + 1]) == ([], [])  # A frame off is the same cut.


def test_a_leak_inside_one_shot_changes_nothing():
    frames = lit(scene(1, 70, level=70, pan=0.05), 30)
    assert leaks(frames, []) == ([], [])
    assert leaks(frames, [31, 36]) == ([], [])  # Unclear, so today's cuts stay.


def test_frames_with_no_picture_left_are_passed_over():
    solid = (0.5, 0.9, 1, 1, 1, 0.9, 0.5)
    assert leaks(lit(scene(1, 70, level=70), 30, solid), [32]) == ([], [])
    frames = lit(shots(33, 37), 30, solid)
    added, _ = leaks(frames, [])
    assert added == [35]  # The first frame that shows the new shot again.
    assert leaks(frames, [32]) == ([], [])  # Or the cut found where the picture went.


def test_a_leak_that_hides_its_picture_to_the_end_of_the_video_is_left_alone():
    frames = lit(shots(33, 7), 30, (*LEAK, 0.3, 0.3))
    assert leaks(frames, [31]) == ([], [])
    assert leaks(lit(shots(4, 60), 0), [2]) == ([], [])


def test_another_real_cut_close_by_stays():
    frames = lit(shots(34, 6, 30), 30)
    assert leaks(frames, [31, 40])[1] == [31]
    # Even one the leak still lies on.
    frames = lit(shots(33, 4, 33), 30)
    assert 37 not in leaks(frames, [31, 33, 37])[1]
    assert 33 not in leaks(frames, [31, 33, 37])[1]


def test_a_long_bright_scene_is_not_a_leak():
    # As n9's collage: a third of a second longer than any leak, with real cuts in it.
    frames = lit(shots(30, 17, 30), 30, (0.8,) * 17)
    assert leaks(frames, [30, 40, 47]) == ([], [])


def test_a_bright_opening_of_a_shot_keeps_its_cut():
    # As fk90 201: overexposed, then settling.
    frames = lit(shots(30, 40), 30, (0.8, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1))
    assert leaks(frames, [30]) == ([], [])


def test_coloured_lights_are_not_a_leak():
    # A red stage light, on gray frames, comes and goes; and a bright shot between dark ones.
    frames = lit(scene(1, 70, level=70), 30, (0.4,) * 8, light=90)
    assert leaks(frames, [31]) == ([], [])
    frames = scene(1, 30, level=60) + scene(2, 10, level=150) + scene(3, 30, level=60)
    assert leaks(frames, [30, 40]) == ([], [])


def test_cuts_at_a_flash_or_blur_stay():
    frames = lit(shots(34, 36), 30)
    flash = pacing.FlashEvent(type="white", start_frame=32, frames=2, peak=250)
    assert leaks(frames, [31, 34], flashes=[flash]) == ([], [])
    # The flash gives the cut; only a cut after it that shows no change goes.
    assert leaks(frames, [34, 37], flashes=[flash]) == ([], [37])
    assert leaks(frames, [31], keep=[31]) == ([34], [])
    # Next to a cut that stays there is no second one.
    assert leaks(frames, [32], keep=[32]) == ([], [])


def test_black_bars_do_not_hide_the_change():
    frames = [frame.copy() for frame in lit(shots(34, 36), 30)]
    for frame in frames:
        frame[:9], frame[-9:] = 0, 0
        frame[9] //= 2  # The bar's edge, scaled down.
    assert leaks(frames, [31])[0] == [34]


def test_odd_pictures_are_left_alone():
    assert leaks([np.zeros((96, 54), np.uint8)] * 40, [20]) == ([], [])
    assert leaks([np.full((8, 8), 100 + i % 2 * 100, np.uint8) for i in range(40)], [20]) == (
        [],
        [],
    )
    narrow = [frame[:30] for frame in lit(shots(34, 36), 30)]
    assert set(leaks(narrow, [31])[0]) <= {33, 34, 35}


def analysed(tmp_path, frames, rate=30):
    path = encode(tmp_path / "leak.mp4", frames, rate=rate)
    return pacing.pipeline(
        source_for(path), tmp_path / "stage", threading.Event(), time.monotonic() + 60
    )[1]


def starts(blueprint, mode="original"):
    slots, _, total = sequences.reference_slots(blueprint, mode, 0)
    assert slots[-1].output_end_frame == total
    assert all(a.output_end_frame == b.output_start_frame for a, b in zip(slots, slots[1:]))
    return [slot.output_start_frame for slot in slots]


@needs_ffmpeg
@pytest.mark.parametrize("rate", [30, 60])
def test_a_real_analysis_cuts_the_leak_once(tmp_path, monkeypatch, rate):
    frames = [f for f in lit(shots(34, 36, 30), 30) for _ in range(rate // 30)]
    found = analysed(tmp_path, frames, rate)
    assert starts(found) == [0, 34, 70]
    assert found.flashes == found.blurs == found.blacks == []
    # Every detected cut is still listed, and the saved analysis loads again.
    assert set(found.scdet_cut_timestamps) <= set(found.candidate_cut_timestamps)
    assert pacing.Blueprint.model_validate_json(found.model_dump_json()) == found


@needs_ffmpeg
def test_other_effects_next_to_a_leak_are_as_without_the_step(tmp_path, monkeypatch):
    # A flash, plain black, a blurred cut and a double cut, each a few frames from a leak.
    frames = shots(34, 26, 30, 30) + scene(1, 30, level=60) + scene(2, 30, level=105)
    frames[56:60] = [np.full_like(frames[0], 245)] * 4
    frames[84:90] = [np.zeros_like(frames[0])] * 6
    for i in (118, 119, 120, 121):
        frames[i] = np.clip(smear(frames[i].astype(float), 4, 0), 0, 255).astype(np.uint8)
    blurred = np.clip(smear(smear(frames[150].astype(float), 6, 0), 6, 1) + 40, 0, 255)
    frames[150] = blurred.astype(np.uint8)
    frames = lit(lit(lit(frames, 30), 100), 130)
    found = analysed(tmp_path, frames)
    monkeypatch.setattr(pacing, "leak_cuts", lambda *_: ([], []))
    (tmp_path / "again").mkdir()
    without = analysed(tmp_path / "again", frames)
    assert len(found.flashes) == len(found.blacks) == len(found.blurs) == 1
    for name in ("flashes", "blurs", "blacks", "rhythm", "scdet_cut_timestamps"):
        assert getattr(found, name) == getattr(without, name)
    assert any(t > 4.9 for t in without.double_cut_timestamps)
    assert set(without.double_cut_timestamps) <= set(found.double_cut_timestamps)
    after = [start for start in starts(without) if start > 40]
    assert [start for start in starts(found) if start > 40] == after
    assert [start for start in starts(found) if start <= 40] == [0, 34]


def test_a_new_cut_never_makes_a_61st_slot(monkeypatch):
    from tests.test_double_cuts import analysed as detect

    frames = np.stack(lit(shots(34, 36), 30)).astype(np.float32)
    monkeypatch.setattr(beats, "MAX_SLOTS", 2)
    assert detect(monkeypatch, frames, [])[0] == [34]
    detected, *_, skipped = detect(monkeypatch, frames, [15])
    assert (detected, skipped) == ([15], [])
    # Moving a cut adds no slot.
    detected, *_, skipped = detect(monkeypatch, frames, [31])
    assert (detected, skipped) == ([31, 34], [31 / 30])


def test_without_numpy_the_scdet_cuts_stay(monkeypatch):
    import camera_motion

    monkeypatch.setattr(camera_motion, "numpy", lambda: None)
    result = pacing.detect_more(None, None, 0, pacing.Timings(), [0.5, 1.5], 3)
    assert result[-2:] == ([0.5, 1.5], [])


def test_old_projects_change_only_after_reanalyse(local, monkeypatch):
    # Main's cuts at 25 and 36 around a leak whose picture changes at 30.
    old = (25 / 30, 11 / 30, 54 / 30)
    client, pid, slots = project(local, old)
    assert [s["output_start_frame"] for s in slots] == [0, 25, 36]
    slots = save(client, pid, [s | {"source_start_frame": 10} for s in slots])["slots"]
    choices = {s["id"]: framing.SlotChoices(horizontal=0.1 * n) for n, s in enumerate(slots, 1)}
    framing.save(pid, framing.SaveRequest(expected_revision=0, slots=choices))
    before = stored(pid)
    assert client.get(f"/api/projects/{pid}/sequence").json()["status"] == "ready"
    assert stored(pid) == before  # Opening it changes nothing.

    lengths = (25 / 30, 5 / 30, 6 / 30, 54 / 30)
    found = dict(double_cut_timestamps=[25 / 30, sum(lengths[:3])])
    measures(monkeypatch, pid, lengths, **found)
    summary = rerun(client, pid)["summary"]
    assert summary["needs_footage"] == []
    after = sequences.read(pid).sequence.slots
    assert [(s.reference_start_frame, s.reference_end_frame) for s in after] == [(0, 30), (30, 90)]
    clip = clip_library.read(pid).clips[0].id
    assert [s.clip_id for s in after] == [clip, clip]
    # Each slot follows the shot it shows: the same source frame at the same reference frame.
    assert [s.source_start_frame - s.reference_start_frame for s in after] == [10, 10 - 36]
    framed = framing.read(pid).settings.slots
    assert [framed[s.id] for s in after] == [choices[slots[0]["id"]], choices[slots[2]["id"]]]
    assert not rerun(client, pid)["summary"]["changed"]


def test_beat_snapping_moves_the_new_cut_like_any_other():
    from tests.test_double_cuts import slots_of

    rhythm = beats.Rhythm(
        tempo_bpm=120.0, strength=0.9, clear=True, beats=[0.5 * n for n in range(1, 8)]
    )
    # Cuts at 28 and 30: the leak's own at 28 is skipped, the picture changes on a beat at 30.
    lengths, skip = (28 / 30, 2 / 30, 1), [28 / 30]
    found = slots_of(lengths, "reference", 1 / 30, rhythm, double_cut_timestamps=skip)
    assert [s.output_start_frame for s in found] == [0, 29]

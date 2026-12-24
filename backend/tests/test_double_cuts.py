"""One transition detected as several close cuts, and cuts on a video's last frame."""

import threading
import time

import pytest

import beats
import pacing_analysis as pacing
import sequence as sequences

np = pytest.importorskip("numpy")  # Optional visual extra; CI installs it (conftest.py).


def changing(steps, count=40):
    """Flat frames whose picture changes by steps[i] at frame i, up and down in turn."""
    levels, level, sign = [], 100.0, 1
    for i in range(count):
        if i in steps:
            level, sign = level + sign * steps[i], -sign
        levels.append(np.full((8, 8), level, np.float32))
    return np.stack(levels)


def doubles(steps, cuts=None, flashes=(), count=40):
    times = [cut / 30 for cut in cuts or steps]
    found = pacing.double_cuts(np, changing(steps, count), times, count / 30, flashes)
    assert set(found) < set(times)  # At least one always stays, unchanged.
    return [round(t * 30) for t in found]


@pytest.mark.parametrize("gap", [1, 2])
def test_of_two_close_cuts_the_bigger_change_stays(gap):
    assert doubles({10: 80, 10 + gap: 30}) == [10 + gap]  # C 179/180: a blurred first frame.
    assert doubles({10: 30, 10 + gap: 36}) == [10]  # B 153/155: a warp before the cut.


def test_cuts_three_frames_apart_are_both_real():
    assert doubles({10: 80, 13: 30}) == []
    assert doubles({10: 30, 13: 80}) == []


def test_of_equal_changes_the_first_stays():
    assert doubles({10: 50, 11: 50}) == [11]
    assert doubles({10: 50, 12: 50}) == [12]
    assert doubles({10: 50, 11: 50, 12: 50}) == [11, 12]


def test_a_chain_loses_only_cuts_next_to_one_that_stays():
    assert doubles({10: 30, 11: 80, 12: 40}) == [10, 12]
    assert doubles({10: 30, 12: 80, 14: 40}) == [10, 14]
    # The ends are four frames apart: two transitions with a weaker cut between them.
    assert doubles({10: 80, 12: 30, 14: 70}) == [12]
    # 12 goes next to 10. That frees 14, which stays; 16 goes next to it.
    assert doubles({10: 90, 12: 80, 14: 70, 16: 60}) == [12, 16]
    # Equal changes all the way: the first, then every cut three or more frames on.
    assert doubles({i: 50 for i in range(10, 20)}) == [11, 12, 14, 15, 17, 18]


def test_cuts_at_a_flash_are_left_to_the_flash():
    flash = pacing.FlashEvent(type="white", start_frame=10, frames=2, peak=230)
    assert doubles({10: 120, 11: 80, 12: 60}, flashes=[flash]) == []
    # 15 is not at the flash and is judged with the others that are not.
    assert doubles({10: 120, 14: 90, 15: 80, 16: 30}, flashes=[flash]) == [16]


def test_a_cut_too_close_to_an_end_never_replaces_a_usable_one():
    assert doubles({2: 90, 4: 30}) == [2]
    assert doubles({36: 30, 38: 90}) == [38]


def test_doubles_are_measured_on_the_frame_the_slots_use():
    # 60 fps: 10.5 frames at 30 fps is frame 11 in the slots and in FFmpeg's fps filter.
    frames = changing({11: 30, 12: 80})
    assert pacing.double_cuts(np, frames, [21 / 60, 24 / 60], 40 / 30) == [21 / 60]


def analysed(monkeypatch, frames, detected, scdet=()):
    import camera_motion

    monkeypatch.setattr(camera_motion, "decode", lambda *_: frames)
    monkeypatch.setattr(camera_motion, "cut_frames", lambda *_: list(detected))
    monkeypatch.setattr(pacing, "reference_audio", lambda *_: None)
    return pacing.detect_more(
        None, None, float("inf"), pacing.Timings(), list(scdet), len(frames) / 30
    )


def test_a_cut_on_the_last_frame_needs_scdet(monkeypatch):
    frames = changing({10: 80, 38: 50, 39: 60})
    assert analysed(monkeypatch, frames, [10, 39])[0] == [10]
    assert analysed(monkeypatch, frames, [10, 38])[0] == [10, 38]  # The last but one stays.
    assert analysed(monkeypatch, frames, [10, 39], [39 / 30])[0] == [10, 39]


def test_the_detected_cuts_are_kept_and_the_doubles_listed(monkeypatch):
    frames = changing({10: 60, 11: 20, 20: 30, 22: 36})
    detected, *_, found = analysed(monkeypatch, frames, [10, 20, 22], [10 / 30, 11 / 30])
    assert detected == [10, 20, 22]
    assert found == [11 / 30, 20 / 30]


def test_the_list_defaults_to_empty_and_holds_only_candidate_cuts():
    from tests.test_edit_plan import pacing_blueprint

    source = pacing.color.Source(
        video_id="1", canonical_url="https://www.tiktok.com/@a/video/1", media_sha256="0" * 64
    )
    saved = pacing_blueprint(source, (1, 1)).model_dump(mode="json")
    assert saved.pop("double_cut_timestamps") == []  # As in blueprints saved before the list.
    assert pacing.Blueprint.model_validate(saved).double_cut_timestamps == []
    with pytest.raises(ValueError, match="Double cuts must be candidate cuts"):
        pacing_blueprint(source, (1, 1), double_cut_timestamps=[0.5])


def test_a_real_cut_onto_a_blurred_frame_is_one_cut(tmp_path):
    from tests.test_blur_detection import smear
    from tests.test_camera_motion import encode, scene
    from tests.test_pacing_analysis import source_for

    # As in C: the new shot's first frame is blurred and brighter than the rest of it.
    frames = scene(1, 20, level=60) + scene(2, 20, level=105)
    frames[20] = np.clip(smear(smear(frames[20], 6, 0), 6, 1) + 40, 0, 255).astype(np.uint8)
    path = encode(tmp_path / "double.mp4", frames)
    _, result = pacing.pipeline(
        source_for(path), tmp_path / "stage", threading.Event(), time.monotonic() + 30
    )
    assert [round(t * 30) for t in result.candidate_cut_timestamps] == [20, 21]
    assert [round(t * 30) for t in result.double_cut_timestamps] == [21]


def slots_of(lengths, mode="original", offset=0.0, rhythm=None, **found):
    from tests.test_edit_plan import pacing_blueprint

    source = pacing.color.Source(
        video_id="1", canonical_url="https://www.tiktok.com/@a/video/1", media_sha256="0" * 64
    )
    blueprint = pacing_blueprint(source, lengths, rhythm, **found)
    return sequences.reference_slots(blueprint, mode, offset)[0]


def starts(slots):
    return [slot.output_start_frame for slot in slots]


def test_slots_change_at_the_cut_that_stays():
    for lengths in ((1, 1 / 30, 1), (1, 2 / 30, 1)):
        first, second = 1, 1 + lengths[1]
        later = 30 + round(lengths[1] * 30)
        assert starts(slots_of(lengths)) == [0, later]  # Saved before the list: the later cut.
        assert starts(slots_of(lengths, double_cut_timestamps=[second])) == [0, 30]
        assert starts(slots_of(lengths, double_cut_timestamps=[first])) == [0, later]
        # The length never changes, and no slot is empty.
        for found in ([], [first], [second]):
            slots = slots_of(lengths, double_cut_timestamps=found)
            assert slots[-1].output_end_frame == slots_of(lengths)[-1].output_end_frame
            assert all(slot.duration_frames >= 3 for slot in slots)


def test_slots_keep_both_real_cuts_of_a_chain():
    # Cuts at 30, 32 and 34; the one between two real cuts is skipped.
    lengths = (1, 2 / 30, 2 / 30, 1)
    assert starts(slots_of(lengths)) == [0, 34]
    assert starts(slots_of(lengths, double_cut_timestamps=[1 + 2 / 30])) == [0, 30, 34]


def test_a_blur_covers_its_own_frames_when_the_second_cut_is_skipped():
    # fk 813/814: one blurred frame before the cut and two after it.
    blur = pacing.BlurEvent(cut_frame=30, before=1, after=2, strength=6.5)
    before, after = slots_of((1, 1 / 30, 1), blurs=[blur], double_cut_timestamps=[1 + 1 / 30])
    assert (before.output_end_frame, before.blur_out.frames) == (30, 1)
    assert (after.output_start_frame, after.blur_in.frames) == (30, 2)


def test_a_flash_still_makes_its_own_cut():
    flash = pacing.FlashEvent(type="white", start_frame=30, frames=1, peak=230)
    before, after = slots_of((1, 1 / 30, 1), flashes=[flash])
    assert starts([before, after]) == [0, 31] and before.flash.frames == 1


def test_a_kept_cut_snaps_to_the_beat():
    rhythm = beats.Rhythm(
        tempo_bpm=120, strength=0.9, clear=True, beats=[0.5 * k for k in range(1, 9)]
    )
    lengths = (1, 1 / 30, 1 - 1 / 30, 1)
    slots = slots_of(lengths, "reference", 1 / 30, rhythm, double_cut_timestamps=[1 + 1 / 30])
    assert starts(slots) == [0, 29, 59]

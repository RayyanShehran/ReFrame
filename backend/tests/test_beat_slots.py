import pytest

import beats
import pacing_analysis as pacing
import projects
import sequence as sequences
from tests.test_edit_plan import seed_pacing
from tests.test_video_render import local as local  # noqa: F401
from tests.test_video_render import prepared


def generated(
    client,
    directory,
    lengths,
    monkeypatch,
    music=("reference", 0.0),
    rhythm=None,
    flashes=(),
    blurs=(),
):
    saved, _, _ = prepared(client, directory)
    pid = saved["id"]
    seed_pacing(pid, lengths, sum(lengths) + 1, rhythm=rhythm, flashes=flashes, blurs=blurs)
    monkeypatch.setattr(sequences, "music", lambda project_id: music)
    response = client.post(f"/api/projects/{pid}/sequence/generate", json={"expected_revision": 0})
    assert response.status_code == 200, response.text
    return pid, response.json()["sequence"]


def boundaries(sequence):
    return [slot["output_start_frame"] for slot in sequence["slots"][1:]]


def clear(times):
    return beats.Rhythm(tempo_bpm=120, strength=0.9, clear=True, beats=times)


def test_slots_keep_three_frame_shots_and_merge_shorter_pieces(local, monkeypatch):
    client, directory, _ = local
    # 1 s, a 3-frame and a 5-frame montage shot, a 1.5-frame piece, then 1 s.
    _, sequence = generated(client, directory, (1, 0.1, 1 / 6, 0.05, 1), monkeypatch)
    assert [slot["duration_frames"] for slot in sequence["slots"]] == [30, 3, 7, 29]
    assert all(
        slot["reference_start_frame"] == slot["output_start_frame"] for slot in sequence["slots"]
    )


def test_slots_follow_on_beat_cuts_when_the_music_is_offset(local, monkeypatch):
    client, directory, _ = local
    rhythm = clear([0.5 * k for k in range(1, 9)])  # Cuts below fall on every 2nd beat.
    _, sequence = generated(
        client, directory, (1, 1, 1, 1), monkeypatch, ("reference", 1 / 30), rhythm
    )
    assert boundaries(sequence) == [29, 59, 89]
    assert sequence["schema_version"] == 2
    assert sequence["algorithm_version"] == "reference-slots-30fps-v2"
    assert sequence["music"] == {
        "mode": "reference",
        "offset_seconds": pytest.approx(1 / 30),
        "clear_beats": True,
        "moved_cuts": 3,
        "every_beats": None,
    }


def test_slots_keep_the_reference_cuts_at_offset_zero_or_without_music(local, monkeypatch):
    client, directory, _ = local
    rhythm = clear([0.5 * k for k in range(1, 9)])
    for music in (("reference", 0.0), ("original", 1 / 30), ("mute", 0.0)):
        _, sequence = generated(client, directory, (1, 1, 1, 1), monkeypatch, music, rhythm)
        assert boundaries(sequence) == [30, 60, 90]
        assert sequence["music"]["moved_cuts"] == 0


def test_slots_keep_the_reference_cuts_without_clear_beats(local, monkeypatch):
    client, directory, _ = local
    _, sequence = generated(client, directory, (1, 1, 1, 1), monkeypatch, ("reference", 1 / 30))
    assert boundaries(sequence) == [30, 60, 90]
    assert sequence["music"]["clear_beats"] is False


def test_a_sequence_from_superseded_pacing_is_stale(local, monkeypatch):
    client, directory, _ = local
    pid, _ = generated(client, directory, (1, 1, 1), monkeypatch)
    assert sequences.read(pid).status != "stale"
    with projects.database() as connection:  # A result saved by the previous pacing algorithm.
        connection.execute(
            "UPDATE pacing_operations SET algorithm_version='scdet-consecutive-v1' "
            "WHERE project_id=?",
            (pid,),
        )
    assert sequences.read(pid).status == "stale"


def test_a_flash_becomes_one_cut_and_ends_the_slot_before_it(local, monkeypatch):
    client, directory, _ = local
    # 1 s, then the flash's 6-, 3- and 6-frame pieces (fk: white fading to black), then 1 s.
    lengths = (1, 0.2, 0.1, 0.2, 1)
    _, plain = generated(client, directory, lengths, monkeypatch)
    assert [slot["duration_frames"] for slot in plain["slots"]] == [30, 6, 3, 6, 30]
    assert all("flash" not in slot for slot in plain["slots"])
    flash = pacing.FlashEvent(type="black", start_frame=30, frames=15, peak=239)
    pid, sequence = generated(client, directory, lengths, monkeypatch, flashes=[flash])
    assert [slot["duration_frames"] for slot in sequence["slots"]] == [45, 30]
    assert sequence["slots"][0]["flash"] == {"type": "black", "frames": 15, "peak": 239}
    assert "flash" not in sequence["slots"][1]
    # The editor saves slots without flashes; the flash stays with its slot's ID.
    slots = [
        {key: slot[key] for key in ("id", "clip_id", "duration_frames", "source_start_frame")}
        for slot in reversed(sequence["slots"])
    ]
    response = client.post(
        f"/api/projects/{pid}/sequence", json={"expected_revision": 1, "slots": slots}
    )
    assert response.status_code == 200, response.text
    saved = response.json()["sequence"]["slots"]
    assert "flash" not in saved[0] and saved[1]["flash"]["frames"] == 15


def blurred(sequence):
    """(blur_in, blur_out) frames per slot, 0 without one."""
    return [
        tuple(slot.get(name, {"frames": 0})["frames"] for name in ("blur_in", "blur_out"))
        for slot in sequence["slots"]
    ]


def test_a_blur_goes_on_both_slots_of_its_cut_and_moves_with_them(local, monkeypatch):
    client, directory, _ = local
    _, plain = generated(client, directory, (1, 1, 1), monkeypatch)
    assert all("blur_in" not in slot and "blur_out" not in slot for slot in plain["slots"])
    event = pacing.BlurEvent(cut_frame=30, before=1, after=2, strength=6.5)
    pid, sequence = generated(client, directory, (1, 1, 1), monkeypatch, blurs=[event])
    assert boundaries(sequence) == boundaries(plain)
    assert blurred(sequence) == [(0, 1), (2, 0), (0, 0)]
    assert sequence["slots"][0]["blur_out"] == {"frames": 1, "strength": 6.5}
    # The editor saves slots without blurs: they stay with their slot's ID, shortened to fit.
    slots = [
        {key: slot[key] for key in ("id", "clip_id", "duration_frames", "source_start_frame")}
        for slot in reversed(sequence["slots"])
    ]
    slots[1]["duration_frames"] = 1
    response = client.post(
        f"/api/projects/{pid}/sequence", json={"expected_revision": 1, "slots": slots}
    )
    assert response.status_code == 200, response.text
    assert blurred(response.json()["sequence"]) == [(0, 0), (1, 0), (0, 1)]


def test_blurs_follow_snapped_and_merged_cuts_and_yield_to_a_flash(local, monkeypatch):
    client, directory, _ = local
    event = pacing.BlurEvent(cut_frame=30, before=1, after=2, strength=6.5)
    rhythm = clear([0.5 * k for k in range(1, 9)])
    _, snapped = generated(
        client, directory, (1, 1), monkeypatch, ("reference", 1 / 30), rhythm, blurs=[event]
    )
    assert boundaries(snapped) == [29]
    assert blurred(snapped) == [(0, 1), (2, 0)]
    # fk 813/814: one cut detected twice. The blur is at the first, the slots change at the second.
    _, merged = generated(client, directory, (1, 1 / 30, 1), monkeypatch, blurs=[event])
    assert boundaries(merged) == [31]
    assert blurred(merged) == [(0, 1), (2, 0)]
    flash = pacing.FlashEvent(type="white", start_frame=28, frames=2, peak=230)
    _, both = generated(client, directory, (1, 1), monkeypatch, flashes=[flash], blurs=[event])
    assert blurred(both) == [(0, 0), (0, 0)] and "flash" in both["slots"][0]


def test_two_blurs_share_a_slot_too_short_for_both():
    blur = pacing.Blur(frames=2, strength=6.5)
    fitted = sequences.fitted_blurs(blur, blur, 3)
    assert (fitted["blur_in"].frames, fitted["blur_out"].frames) == (2, 1)
    assert sequences.fitted_blurs(blur, blur, 2)["blur_out"] is None
    assert sequences.fitted_blurs(None, blur, 1)["blur_out"].frames == 1

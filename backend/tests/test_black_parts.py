"""Plain black in the reference: found, turned into slots, drawn, and kept by Re-analyse."""

import shutil
import subprocess
import threading
import time
import uuid
from types import SimpleNamespace

import pytest

import assembly
import beats
import captions
import clip_library
import edit_plan
import framing
import grading
import pacing_analysis as pacing
import sequence as sequences
import video_render as render
from references import ReferenceError
from tests.test_assembly import synthetic
from tests.test_color_analysis import finish
from tests.test_reanalysis import measures, project, rerun, save
from tests.test_sequence import make_fixtures, seed_slot_colors
from tests.test_songs import song_project
from tests.test_transfer_render import png_pixels
from tests.test_video_render import local as local  # noqa: F401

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


def slots_of(lengths, blacks, mode="original", offset=0.0, rhythm=None, **found):
    from tests.test_edit_plan import pacing_blueprint

    events = [pacing.BlackEvent(start_frame=start, frames=count) for start, count in blacks]
    lengths = (*lengths[:-1], lengths[-1] + 1e-6)  # Thirds of a second add up to whole frames.
    blueprint = pacing_blueprint(source(), lengths, rhythm, blacks=events, **found)
    slots, _, total = sequences.reference_slots(blueprint, mode, offset)
    assert slots[0].output_start_frame == 0 and slots[-1].output_end_frame == total
    assert all(a.output_end_frame == b.output_start_frame for a, b in zip(slots, slots[1:]))
    # Whatever the black does, the video is as long as without it and every slot shows footage.
    without = blueprint.model_copy(update={"blacks": []})
    assert total == sequences.reference_slots(without, mode, offset)[2]
    assert all(s.duration_frames - (s.black_in or 0) - (s.black_out or 0) >= 3 for s in slots)
    return slots


def layout(slots):
    """(start, black first frames, black last frames) per slot."""
    return [(s.output_start_frame, s.black_in or 0, s.black_out or 0) for s in slots]


def test_black_in_the_middle_ends_the_slot_before_it():
    # Cuts into and out of ten black frames: one cut, where the next shot starts.
    assert layout(slots_of((1, 1 / 3, 1), [(30, 10)])) == [(0, 0, 10), (40, 0, 0)]
    # Faded black: no detector saw a cut, or only one a frame off.
    assert layout(slots_of((3,), [(30, 10)])) == [(0, 0, 10), (40, 0, 0)]
    assert layout(slots_of((41 / 30, 1), [(30, 10)])) == [(0, 0, 10), (40, 0, 0)]


def test_black_at_the_start_and_end_stays_on_the_first_and_last_slot():
    assert layout(slots_of((1 / 3, 1, 1), [(0, 10)])) == [(0, 10, 0), (40, 0, 0)]
    assert layout(slots_of((1, 1, 1 / 3), [(60, 10)])) == [(0, 0, 0), (30, 0, 10)]
    assert layout(slots_of((3,), [(0, 10), (80, 10)])) == [(0, 10, 10)]
    # One or two frames before or after the black are not a shot.
    assert layout(slots_of((3,), [(2, 10), (78, 10)])) == [(0, 12, 12)]
    # Black past the last whole frame, as in third: 1161.99 frames.
    slots = slots_of((1, 1, 9.9 / 30), [(60, 10)])
    assert layout(slots) == [(0, 0, 0), (30, 0, 9)] and slots[-1].output_end_frame == 69


def test_a_black_video_keeps_its_slots():
    assert layout(slots_of((1, 1), [(0, 60)])) == [(0, 0, 0), (30, 0, 0)]
    assert layout(slots_of((1, 1), [(1, 58)])) == [(0, 0, 0), (30, 0, 0)]


def test_two_black_parts_two_frames_apart_are_one():
    assert layout(slots_of((3,), [(30, 6), (38, 6)])) == [(0, 0, 14), (44, 0, 0)]
    # Three frames are a shot.
    assert layout(slots_of((3,), [(30, 6), (39, 6)])) == [(0, 0, 6), (36, 0, 6), (45, 0, 0)]


def test_no_black_gives_the_same_slots_as_before():
    flash = pacing.FlashEvent(type="white", start_frame=30, frames=6, peak=250)
    for slot in slots_of((1, 0.2, 1.8), [], flashes=[flash]):
        assert not {"black_in", "black_out"} & slot.model_dump().keys()


def test_a_slot_that_is_nearly_all_black_still_shows_footage():
    # Three frames of the shot and twenty of black.
    slots = slots_of((1, 0.1, 2 / 3, 1), [(33, 20)])
    assert layout(slots) == [(0, 0, 0), (30, 0, 20), (53, 0, 0)]
    fitted = sequences.fitted_blacks
    assert fitted(None, 20, 10) == {"black_in": None, "black_out": 7}
    assert fitted(20, 20, 30) == {"black_in": 20, "black_out": 7}
    assert fitted(20, 20, 3) == {"black_in": None, "black_out": None}
    with pytest.raises(ValueError, match="cannot be all black"):
        sequences.Slot.model_validate(slots[1].model_dump() | {"black_out": 23})


def test_a_flash_or_blur_next_to_black_keeps_its_own_frames():
    # Black, then a two-frame flash, then the next shot.
    flash = pacing.FlashEvent(type="white", start_frame=40, frames=2, peak=250)
    slots = slots_of((1, 1 / 3, 2 / 30, 1), [(30, 10)], flashes=[flash])
    assert layout(slots) == [(0, 0, 12), (42, 0, 0)]
    assert slots[0].flash.frames == 2 and slots[1].flash is None
    # A flash that ends a shot before the black keeps its slot.
    early = pacing.FlashEvent(type="white", start_frame=10, frames=2, peak=250)
    slots = slots_of((1 / 3, 2 / 30, 18 / 30, 1 / 3, 1), [(30, 10)], flashes=[early])
    assert layout(slots) == [(0, 0, 0), (12, 0, 10), (40, 0, 0)] and slots[0].flash.frames == 2
    # A blur out of the black: its frames on the next shot, and the hidden ones under the black.
    blur = pacing.BlurEvent(cut_frame=40, before=1, after=2, strength=6.5)
    slots = slots_of((1, 1 / 3, 1), [(30, 10)], blurs=[blur])
    assert (slots[0].black_out, slots[0].blur_out.frames, slots[1].blur_in.frames) == (10, 1, 2)


def test_black_moves_with_a_cut_that_snaps_to_the_beat():
    rhythm = beats.Rhythm(
        tempo_bpm=120, strength=0.9, clear=True, beats=[0.5 * k for k in range(1, 9)]
    )
    # The black ends on the beat at 60; the music plays one frame early.
    slots = slots_of((50 / 30, 1 / 3, 1), [(50, 10)], "reference", 1 / 30, rhythm)
    assert layout(slots) == [(0, 0, 10), (59, 0, 0)]
    # Black at the end stays at the end.
    slots = slots_of((1, 50 / 30, 1 / 3), [(80, 10)], "reference", 1 / 30, rhythm)
    assert layout(slots) == [(0, 0, 0), (29, 0, 10)]


def test_faded_black_never_makes_a_61st_slot():
    lengths = (0.5,) * 60
    assert len(slots_of(lengths, [(4, 6)])) == 60
    assert len(slots_of(lengths[:59], [(4, 6)])) == 60


def rendered(slot, **part):
    return render.black_filter(slot, **part)


def slot(duration, **effects):
    return sequences.Slot(
        id=uuid.uuid4(),
        duration_frames=duration,
        source_start_frame=0,
        source_end_frame=duration,
        output_start_frame=0,
        output_end_frame=duration,
        **effects,
    )


def test_the_black_filter_covers_the_slots_first_and_last_frames():
    box = "drawbox=c=black:t=fill:enable='between(n,{},{})'".format
    both = slot(20, black_in=4, black_out=6)
    assert rendered(both) == f"{box(0, 3)},{box(14, 19)}"
    assert rendered(slot(20)) == ""
    # Previews of part of the slot: frames 2-15, then 4-13.
    assert rendered(both, offset=2, frames=14) == f"{box(0, 1)},{box(12, 13)}"
    assert rendered(both, offset=4, frames=10) == ""


@needs_ffmpeg
def test_real_black_frames_are_black_and_a_flash_covers_them():
    flash = pacing.Flash(type="white", frames=2, peak=240)
    dark = slot(12, black_in=2, black_out=6, flash=flash)
    graph = (
        "color=c=0x808080:s=64x64:r=30:d=0.4,format=yuv420p,"
        f"{rendered(dark)},{render.flash_filter(flash, 12)}"
    )
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", graph, "-vf", "format=gray"]
        + ["-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    ).stdout
    means = [sum(raw[i : i + 4096]) / 4096 for i in range(0, len(raw), 4096)]
    assert means == pytest.approx([0] * 2 + [128] * 4 + [0] * 4 + [240] * 2, abs=2)


# Through the app.


def saved_ranges(pid):
    return [
        (s.reference_start_frame, s.reference_end_frame, s.black_in or 0, s.black_out or 0)
        for s in sequences.read(pid).sequence.slots
    ]


def event(start, frames):
    return pacing.BlackEvent(start_frame=start, frames=frames)


def test_reanalyse_follows_the_clip_that_is_seen_not_the_one_under_the_black(local, monkeypatch):
    # As in third: ten frames of a shot, then twenty of black, which had a clip of its own.
    client, pid, slots = project(local, (1, 1 / 3, 2 / 3))
    slots = [s | {"source_start_frame": 10 * n} for n, s in enumerate(slots, 1)]
    slots = save(client, pid, slots)["slots"]
    seed_slot_colors(pid, [s["id"] for s in slots], clip_library.read(pid).clips[0].id)
    choices = {s["id"]: framing.SlotChoices(horizontal=0.1 * n) for n, s in enumerate(slots, 1)}
    framing.save(pid, framing.SaveRequest(expected_revision=0, slots=choices))
    cues = [{"start": 1.4, "end": 1.9, "text": "Over the black"}]
    body = {"expected_revision": 0, "mode": "sequence", "enabled": True, "cues": cues}
    body["expected_sequence_revision"] = sequences.read(pid).sequence.revision
    assert client.post(f"/api/projects/{pid}/captions", json=body).status_code == 200

    measures(monkeypatch, pid, (1, 1 / 3, 2 / 3), blacks=[event(40, 20)])
    summary = rerun(client, pid)["summary"]

    assert (summary["kept_slots"], summary["changed_slots"]) == (1, 1)
    assert summary["needs_footage"] == []
    assert "The reference's black is now part of slot 2." in summary["notes"]
    assert saved_ranges(pid) == [(0, 30, 0, 0), (30, 60, 0, 20)]
    result = sequences.read(pid)
    assert result.status == "ready"
    first, second = result.sequence.slots
    assert str(first.id) == slots[0]["id"]
    # The seen shot's clip, place and framing, not the hidden ones.
    assert second.source_start_frame == 20
    framed = framing.read(pid).settings.slots
    assert framed[second.id] == choices[slots[1]["id"]]
    track = captions.read(pid)
    assert track.status == "ready" and track.track.cues[0].text == "Over the black"
    assert not rerun(client, pid)["summary"]["changed"]


def test_reanalyse_of_an_opening_and_a_missed_gap(local, monkeypatch):
    # Black at the start had its own slot; the gap in the last slot had no cut at all.
    client, pid, slots = project(local, (2 / 3, 1 / 3, 2))
    slots = save(client, pid, [s | {"source_start_frame": 25} for s in slots])["slots"]
    measures(monkeypatch, pid, (2 / 3, 1 / 3, 2), blacks=[event(0, 20), event(50, 10)])
    summary = rerun(client, pid)["summary"]
    assert saved_ranges(pid) == [(0, 30, 20, 0), (30, 60, 0, 10), (60, 90, 0, 0)]
    after = sequences.read(pid).sequence.slots
    # The first follows the shot after the black: frame 20 shows its source frame 25 again.
    assert after[0].source_start_frame + 20 == 25
    assert [s.source_start_frame for s in after[1:]] == [25, 55]
    assert summary["needs_footage"] == [] and after[-1].output_end_frame == 90


def test_old_projects_keep_their_slots_until_black_is_found(local, monkeypatch):
    client, pid, slots = project(local)
    measures(monkeypatch, pid, (1, 1, 1))
    assert rerun(client, pid)["summary"]["notes"] == []
    assert sequences.read(pid).sequence.model_dump(mode="json")["slots"] == slots
    assert "blacks" in pacing.get_operation(pid).blueprint.model_dump()

    # A slot whose range stays only gains the black, on the user's own length and order too.
    slots = save(client, pid, [slots[2] | {"duration_frames": 12}, slots[1], slots[0]])["slots"]
    measures(monkeypatch, pid, (1, 1, 1), blacks=[event(70, 20)])
    summary = rerun(client, pid)["summary"]
    assert (summary["kept_slots"], summary["changed_slots"]) == (3, 0)
    after = sequences.read(pid).sequence.model_dump(mode="json")["slots"]
    assert after[0].pop("black_out") == 9  # 20, but three of the 12 frames stay visible.
    assert after == slots


def test_black_stays_with_its_slot_when_the_editor_saves(local, monkeypatch):
    client, pid, _ = project(local)
    measures(monkeypatch, pid, (1, 1, 1), blacks=[event(20, 10)])
    rerun(client, pid)
    slots = sequences.read(pid).sequence.model_dump(mode="json")["slots"]
    assert [s.get("black_out") for s in slots] == [10, None, None]
    after = save(client, pid, [slots[1], slots[0]])["slots"]
    assert [s.get("black_out") for s in after] == [None, 10]
    after = save(client, pid, [slots[1], slots[0] | {"duration_frames": 8}])["slots"]
    assert [s.get("black_out") for s in after] == [None, 5]


def test_footage_and_colour_are_matched_to_the_visible_part(local, monkeypatch):
    client, pid, _ = project(local)
    measures(monkeypatch, pid, (1, 1, 1), blacks=[event(0, 10), event(70, 20)])
    rerun(client, pid)
    after = sequences.read(pid).sequence.slots
    assert [s.visible_reference for s in after] == [(10, 30), (30, 60), (60, 70)]
    asked = []
    monkeypatch.setattr(
        assembly, "stats", lambda analysis, a, b: asked.append((a, b)) or (0.1, 0.5, 0.02)
    )
    data = {
        "sequence": sequences.read(pid).sequence,
        "settings": assembly.Settings(expected_sequence_revision=1, allow_reused_ranges=True),
    }
    clip = str(clip_library.read(pid).clips[0].id)
    assembly.select(data, {clip: synthetic(150)}, synthetic(90))
    assert asked[0] == (10, 30) and (60, 70) in asked

    # A colour match made before the black was found stays valid; other ranges do not.
    slot, clip = after[0], clip_library.read(pid).clips[0]
    cache = {"reference": "same", "sequence": sequences.read(pid), str(clip.id): (None, clip)}

    def valid(*frames):
        match = SimpleNamespace(
            model=SimpleNamespace(algorithm=grading.ALGORITHM),
            reference="same",
            clip_id=clip.id,
            source_hash=clip.sha256,
            slot_id=slot.id,
            source_interval=(slot.source_start_frame / 30, slot.source_end_frame / 30),
            reference_interval=tuple(frame / 30 for frame in frames),
        )
        return grading.validate(pid, match, cache=cache)

    assert valid(0, 30) and valid(10, 30)
    with pytest.raises(ReferenceError, match="Match this slot again"):
        valid(0, 20)


def test_single_clip_plans_and_song_projects_have_no_black(local, monkeypatch):
    client, pid, _ = project(local)
    edit_plan.generate(pid, edit_plan.GenerateRequest(expected_revision=0))
    planned = edit_plan.read(pid).plan
    measures(monkeypatch, pid, (1, 1, 1), blacks=[event(20, 10)])
    rerun(client, pid)
    plan = edit_plan.read(pid)
    assert plan.status == "ready"
    assert plan.plan.model_dump(exclude={"pacing"}) == planned.model_dump(exclude={"pacing"})

    import songs

    assert "blacks" not in songs.beats.Rhythm.model_fields
    song = song_project(client)
    assert client.post(f"/api/projects/{song['id']}/pacing/reanalysis").status_code == 409


@needs_ffmpeg
def test_a_real_render_is_black_under_its_caption_with_the_sound_in_place(local, monkeypatch):
    client, directory, _ = local
    clip, _ = make_fixtures(directory)
    client, pid, slots = project(local, source=clip)
    measures(monkeypatch, pid, (1, 1, 1), blacks=[event(0, 6), event(45, 15), event(80, 10)])
    rerun(client, pid)
    assert saved_ranges(pid) == [(0, 30, 6, 0), (30, 60, 0, 15), (60, 90, 0, 10)]
    cues = [{"start": 1.6, "end": 1.9, "text": "OVER THE BLACK"}]
    revision = sequences.read(pid).sequence.revision
    body = {"expected_revision": 0, "mode": "sequence", "enabled": True, "cues": cues}
    body["expected_sequence_revision"] = revision
    assert client.post(f"/api/projects/{pid}/captions", json=body).status_code == 200
    recipe = client.get(f"/api/projects/{pid}/color-recipe").json()["recipe"]["revision"]
    url = f"/api/projects/{pid}/render"
    body = {"expected_revision": recipe, "expected_sequence_revision": revision}
    response = client.post(url, json=body | {"expected_caption_revision": 1})
    assert response.status_code == 202, response.text
    done = finish(client, url)
    assert done["status"] == "ready", done
    output = render.Output.model_validate(done["output"])
    assert output.spec.renderer_version == render.BLACK_VERSION and output.decoded_frames == 90
    size = output.width * output.height
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(render.destination(pid, output.output_id))]
        + ["-vf", "format=gray", "-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    ).stdout
    frames = [raw[i : i + size] for i in range(0, len(raw), size)]
    black = [n for n, frame in enumerate(frames) if sorted(frame)[size // 2] < 8]
    assert black == [*range(6), *range(45, 60), *range(80, 90)]
    # The caption is drawn over the black, in white, and only for its own time.
    lit = [n for n in black if max(frames[n]) > 200]
    assert lit == list(range(48, 57))


@needs_ffmpeg
def test_the_still_preview_is_black_on_the_frames_the_render_is(local, monkeypatch):
    client, directory, _ = local
    clip, _ = make_fixtures(directory)
    client, pid, _ = project(local, source=clip)
    measures(monkeypatch, pid, (1, 1, 1), blacks=[event(0, 6), event(45, 15)])
    rerun(client, pid)
    saved = sequences.read(pid).sequence
    recipe = client.get(f"/api/projects/{pid}/color-recipe").json()["recipe"]["revision"]

    def still(slot, frame):
        body = {
            "expected_recipe_revision": recipe,
            "expected_framing_revision": 0,
            "expected_grading_revision": 0,
            "timestamp_seconds": (slot.source_start_frame + frame) / 30,
            "slot_id": str(slot.id),
            "expected_sequence_revision": saved.revision,
        }
        response = client.post(f"/api/projects/{pid}/frame-preview", json=body)
        assert response.status_code == 200, response.text
        preview = response.json()
        shown = png_pixels(preview["edited"]["png_base64"], directory)
        # The footage itself stays visible beside it, and the note says why the result is black.
        assert max(png_pixels(preview["original"]["png_base64"], directory)) > 100
        dark = max(shown) == 0
        assert dark == any("black in the video" in note for note in preview["warnings"])
        return dark

    first, second, third = saved.slots
    assert [still(first, n) for n in (0, 5, 6)] == [True, True, False]
    assert [still(second, n) for n in (14, 15, 29)] == [False, True, True]
    assert not still(third, 29)

"""Re-analysing a finished reference pacing in place (reanalysis.py)."""

import threading
import uuid

import captions
import clip_library
import edit_plan
import framing
import pacing_analysis as pacing
import projects
import reanalysis
import reference_engine as engine
import reference_jobs as jobs
import sequence as sequences
from tests.test_color_analysis import finish
from tests.test_edit_plan import pacing_blueprint, seed_pacing
from tests.test_sequence import seed_slot_colors, slot_colors
from tests.test_songs import song_project
from tests.test_video_render import local as local  # noqa: F401
from tests.test_video_render import prepared

BLURS = [pacing.BlurEvent(cut_frame=30, before=2, after=1, strength=9)]
# Two old cuts, at 1 s and 1.2 s, are one flash: the new slots are 0-36 and 36-90.
OLD = (1, 0.2, 1.8)
FLASH = [pacing.FlashEvent(type="white", start_frame=30, frames=6, peak=250)]


def project(local, lengths=(1, 1, 1), assign=True, source=None):
    """A project whose saved slots, in shot order, each play the footage from their own start."""
    client, directory, _ = local
    saved, _, _ = prepared(client, directory, source)
    pid = saved["id"]
    seed_pacing(pid, lengths, 5)
    url = f"/api/projects/{pid}/sequence"
    slots = client.post(f"{url}/generate", json={"expected_revision": 0}).json()["sequence"][
        "slots"
    ]
    if assign:
        clip = str(clip_library.read(pid).clips[0].id)
        slots = save(client, pid, [s | {"clip_id": clip} for s in slots])["slots"]
    return client, pid, slots


def save(client, pid, slots):
    fields = sequences.Assignment.model_fields
    revision = sequences.read(pid).sequence.revision
    response = client.post(
        f"/api/projects/{pid}/sequence",
        json={
            "expected_revision": revision,
            "slots": [{k: v for k, v in slot.items() if k in fields} for slot in slots],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["sequence"]


def measures(monkeypatch, pid, lengths, **found):
    """Make the next analysis of the project's reference find these shots, flashes and blurs."""
    found = {"cut_detector": "camera-motion-cuts-v2"} | found
    blueprint = pacing_blueprint(pacing.source(pid)["identity"], lengths, **found)
    monkeypatch.setattr(pacing, "pipeline", lambda source, *_: (source, blueprint))


def rerun(client, pid, status="ready"):
    url = f"/api/projects/{pid}/pacing/reanalysis"
    assert client.post(url).status_code == 202
    result = finish(client, url)
    assert result["status"] == status, result
    return result


def stored(pid):
    """Every database row, to prove that nothing at all changed."""
    with projects.database() as db:
        tables = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: [tuple(r) for r in db.execute(f"SELECT * FROM {t}")] for t in tables}


def test_matching_slots_keep_everything_and_gain_the_new_blurs(local, monkeypatch):
    client, pid, slots = project(local)
    # The user's own order, a longer slot, an own colour match, framing, captions and a cut plan.
    slots = save(client, pid, [slots[2], slots[0] | {"duration_frames": 40}, slots[1]])["slots"]
    primary = clip_library.read(pid).clips[0].id
    seed_slot_colors(pid, [s["id"] for s in slots], primary)
    colors = slot_colors(pid)
    framed = framing.SaveRequest(
        expected_revision=0, slots={slots[0]["id"]: framing.SlotChoices(horizontal=0.2, bars="off")}
    )
    framing.save(pid, framed)
    framed = framing.read(pid)
    revision = sequences.read(pid).sequence.revision
    cues = [{"start": 0.5, "end": 1, "text": "Keep my text"}]
    captioned = client.post(
        f"/api/projects/{pid}/captions",
        json={
            "expected_revision": 0,
            "mode": "sequence",
            "expected_sequence_revision": revision,
            "enabled": True,
            "cues": cues,
        },
    ).json()["track"]
    edit_plan.generate(pid, edit_plan.GenerateRequest(expected_revision=0))
    planned = edit_plan.read(pid).plan

    measures(monkeypatch, pid, (1, 1, 1), blurs=BLURS)
    summary = rerun(client, pid)["summary"]

    assert summary["changed"] and summary["blurs"] == 1 and summary["flashes"] == 0
    assert (summary["kept_slots"], summary["changed_slots"], summary["notes"]) == (3, 0, [])
    result = sequences.read(pid)
    assert result.status == "ready"
    after = result.sequence.model_dump(mode="json")["slots"]
    assert after[1].pop("blur_out") == {"frames": 2, "strength": 9}
    assert after[2].pop("blur_in") == {"frames": 1, "strength": 9}
    assert after == slots
    assert slot_colors(pid) == colors
    assert framing.read(pid) == framed
    track = captions.read(pid)
    assert track.status == "ready" and track.track.timeline.sequence_revision == revision + 1
    track = track.track.model_dump(mode="json")
    moved = {"timeline", "revision", "updated_at"}
    assert {k: v for k, v in track.items() if k not in moved} == {
        k: v for k, v in captioned.items() if k not in moved
    }
    plan = edit_plan.read(pid)
    assert plan.status == "ready"
    assert plan.plan.model_dump(exclude={"pacing"}) == planned.model_dump(exclude={"pacing"})


def test_a_merged_slot_follows_the_slot_that_clearly_maps(local, monkeypatch):
    client, pid, slots = project(local, OLD)
    slots = save(client, pid, [slots[0] | {"source_start_frame": 12}, slots[1], slots[2]])["slots"]
    seed_slot_colors(pid, [slots[0]["id"], slots[2]["id"]], clip_library.read(pid).clips[0].id)
    choice = framing.SlotChoices(horizontal=0.2, insets=(0.1, 0, 0, 0))
    framing.save(pid, framing.SaveRequest(expected_revision=0, slots={slots[0]["id"]: choice}))

    measures(monkeypatch, pid, OLD, flashes=FLASH)
    summary = rerun(client, pid)["summary"]

    assert (summary["kept_slots"], summary["changed_slots"]) == (1, 1)
    assert summary["needs_footage"] == []
    assert summary["notes"] == [
        "1 slot is now part of a neighboring slot.",
        "The slot's own color match was reset in slot 1; the clip's match is used instead.",
    ]
    result = sequences.read(pid)
    assert result.status == "ready"
    first, second = result.sequence.slots
    assert (first.duration_frames, first.source_start_frame) == (36, 12)
    assert str(first.clip_id) == slots[0]["clip_id"]
    assert first.flash.frames == 6 and second.flash is None
    # The kept slot is the same slot at its new place in the list, with its own colour match.
    assert str(second.id) == slots[2]["id"] and second.output_start_frame == 36
    keys, _, settings = slot_colors(pid)
    assert f"slot:{second.id}" in keys and settings["shot_slots"] == [str(second.id)]
    saved = framing.read(pid).settings
    assert saved.slots == {first.id: choice}
    framing.validate(pid, saved, result.sequence)
    assert set(saved.decisions) == {"whole", str(first.id), str(second.id)}


def test_a_moved_double_cut_keeps_clips_and_framing(local, monkeypatch):
    # Cuts at 30 and 31 are one transition; the old slots change at 31, one frame late.
    lengths, double = (1, 1 / 30, 1, 1), [1 + 1 / 30]
    client, pid, slots = project(local, lengths)
    assert [s["output_start_frame"] for s in slots] == [0, 31, 61]
    slots = [s | {"source_start_frame": 10} for s in slots]
    slots[0]["duration_frames"] = 40  # The user's own length.
    slots = save(client, pid, slots)["slots"]
    seed_slot_colors(pid, [s["id"] for s in slots], clip_library.read(pid).clips[0].id)
    choices = {s["id"]: framing.SlotChoices(horizontal=0.1 * n) for n, s in enumerate(slots, 1)}
    framing.save(pid, framing.SaveRequest(expected_revision=0, slots=choices))
    cues = [{"start": 0.5, "end": 1, "text": "Keep my text"}]
    body = {"expected_revision": 0, "mode": "sequence", "enabled": True, "cues": cues}
    body["expected_sequence_revision"] = sequences.read(pid).sequence.revision
    assert client.post(f"/api/projects/{pid}/captions", json=body).status_code == 200

    # The same cuts without the list keep every slot as it is.
    measures(monkeypatch, pid, lengths)
    assert rerun(client, pid)["summary"]["notes"] == []
    assert sequences.read(pid).sequence.model_dump(mode="json")["slots"] == slots

    measures(monkeypatch, pid, lengths, double_cut_timestamps=double)
    summary = rerun(client, pid)["summary"]
    assert (summary["kept_slots"], summary["changed_slots"]) == (1, 2)
    assert summary["needs_footage"] == []
    assert [note.split(" in slot")[0].split(";")[0] for note in summary["notes"]] == [
        "Your own length was reset",
        "The slot's own color match was reset",
        "Check your captions against the new slots, then save them again.",
    ]
    result = sequences.read(pid)
    assert result.status == "ready"
    after = result.sequence.slots
    assert [(s.reference_start_frame, s.reference_end_frame) for s in after] == [
        (0, 30),
        (30, 61),
        (61, 90),
    ]
    assert [str(s.clip_id) for s in after] == [s["clip_id"] for s in slots]
    # Each reference frame still shows the same source frame.
    assert [s.source_start_frame for s in after] == [10, 9, 10]
    assert str(after[2].id) == slots[2]["id"]
    framed = framing.read(pid).settings.slots
    assert [framed[s.id] for s in after] == list(choices.values())
    keys, _, settings = slot_colors(pid)
    assert [k for k in keys if k.startswith("slot:")] == [f"slot:{after[2].id}"]
    track = captions.read(pid)
    assert track.status == "stale" and track.track.cues[0].text == "Keep my text"
    assert not rerun(client, pid)["summary"]["changed"]  # A second run finds nothing new.


def test_reanalysed_slots_equal_a_fresh_projects(local, monkeypatch):
    client, pid, _ = project(local, OLD)
    measures(
        monkeypatch, pid, OLD, flashes=FLASH, blurs=[BLURS[0].model_copy(update={"cut_frame": 60})]
    )
    rerun(client, pid)

    def shape(sequence):
        exclude = {"slots": {"__all__": {"id", "clip_id", "source_hash"}}}
        exclude |= {k: True for k in ("revision", "created_at", "updated_at")}
        return sequence.model_dump(exclude=exclude)

    reanalysed = sequences.read(pid).sequence
    revision = reanalysed.revision
    sequences.generate(pid, sequences.Generate(expected_revision=revision, replace=True))
    assert shape(reanalysed) == shape(sequences.read(pid).sequence)


def test_a_slot_without_a_clear_match_needs_footage(local, monkeypatch):
    client, pid, slots = project(local)
    client.post(
        f"/api/projects/{pid}/captions",
        json={
            "expected_revision": 0,
            "mode": "sequence",
            "expected_sequence_revision": 2,
            "enabled": True,
            "cues": [{"start": 0, "end": 1, "text": "Keep my text"}],
        },
    )
    measures(monkeypatch, pid, (2, 1))  # Half of the first shot was one slot, half another.
    summary = rerun(client, pid)["summary"]
    assert summary["needs_footage"] == [1] and "Choose footage for slot 1." in summary["notes"]
    result = sequences.read(pid)
    assert result.status == "incomplete" and str(result.sequence.slots[1].id) == slots[2]["id"]
    # The captions are not touched; they ask for the usual check against the new slots.
    assert summary["notes"][-1].startswith("Check your captions")
    track = captions.read(pid)
    assert track.status == "stale" and track.track.cues[0].text == "Keep my text"


def test_added_and_removed_slots_stay_as_the_user_left_them(local, monkeypatch):
    client, pid, slots = project(local, (1, 1, 1, 0.5, 0.5))
    own = {"id": str(uuid.uuid4()), "clip_id": slots[0]["clip_id"], "duration_frames": 10}
    # The second shot is removed, an own slot goes first and the last two shots swap places.
    save(client, pid, [own, slots[0], slots[2], slots[4], slots[3] | {"duration_frames": 20}])
    measures(monkeypatch, pid, (1, 0.5, 0.5, 1, 0.9, 0.1))
    summary = rerun(client, pid)["summary"]
    after = sequences.read(pid).sequence.slots
    assert [str(s.id) for s in after[:3]] == [own["id"], slots[0]["id"], slots[2]["id"]]
    ranges = [(s.reference_start_frame, s.reference_end_frame) for s in after]
    assert ranges == [(None, None), (0, 30), (60, 90), (90, 117), (117, 120)]
    assert [s.source_start_frame for s in after[3:]] == [0, 12]
    assert summary["notes"] == ["Your own length was reset in slot 4."]


def test_an_up_to_date_project_is_not_written_to(local, monkeypatch):
    client, pid, _ = project(local, OLD)
    measures(monkeypatch, pid, OLD, flashes=FLASH)
    rerun(client, pid)
    before = stored(pid)
    summary = rerun(client, pid)["summary"]
    assert summary["changed"] is False and summary["flashes"] == 1
    assert stored(pid) == before


def test_a_failure_or_a_restart_leaves_the_project_as_it_was(local, monkeypatch):
    client, pid, _ = project(local, OLD)
    before = stored(pid)

    def broken(*_):
        raise engine.RetrievalFailure("decode_failed", "Consecutive-frame decoding failed.")

    monkeypatch.setattr(pacing, "pipeline", broken)
    failed = rerun(client, pid, "failed")
    assert failed["failure_code"] == "decode_failed" and failed["summary"] is None
    assert stored(pid) == before
    # Without the visual extra the new result would hold fewer cuts than the saved one.
    measures(monkeypatch, pid, OLD, cut_detector="unavailable")
    assert rerun(client, pid, "failed")["failure_code"] == "cut_detector_unavailable"
    assert stored(pid) == before
    # Failing after the new analysis is written rolls the whole swap back.
    measures(monkeypatch, pid, OLD, flashes=FLASH)
    with monkeypatch.context() as patch:
        patch.setattr(reanalysis, "rebind_captions", broken)
        rerun(client, pid, "failed")
    assert stored(pid) == before
    # A restart midway: nothing but the staging folder and this process knew of the run.
    operation, _ = reanalysis.begin_operation(pid)
    pacing.staging(operation.operation_id).mkdir(parents=True)
    reanalysis.runs.clear()
    pacing.recover()
    assert stored(pid) == before and not pacing.staging(operation.operation_id).exists()
    assert client.get(f"/api/projects/{pid}/pacing/reanalysis").json()["status"] == "idle"
    assert rerun(client, pid)["summary"]["flashes"] == 1


def test_one_run_at_a_time_and_the_old_result_stays_in_use(local, monkeypatch):
    client, pid, slots = project(local)
    url = f"/api/projects/{pid}/pacing/reanalysis"
    old = client.get(f"/api/projects/{pid}/pacing").json()
    measures(monkeypatch, pid, (1, 1, 1), blurs=BLURS)
    real, entered, release = pacing.pipeline, threading.Event(), threading.Event()

    def held(*args):
        entered.set()
        assert release.wait(10)
        return real(*args)

    monkeypatch.setattr(pacing, "pipeline", held)
    first = client.post(url).json()
    assert entered.wait(2)
    try:
        assert client.post(url).json()["operation_id"] == first["operation_id"]
        assert client.get(f"/api/projects/{pid}/pacing").json() == old
        # A render cannot start now; while one runs, a re-analysis cannot either (same owner).
        busy = client.post(f"/api/projects/{pid}/style-blueprint")
        render = client.post(
            f"/api/projects/{pid}/render",
            json={"expected_revision": 1, "expected_sequence_revision": 2},
        )
        assert busy.status_code != 500 and render.status_code == 503, render.text
        # Slots saved during the run are the ones that are kept.
        save(client, pid, [slots[1], slots[0], slots[2]])
    finally:
        release.set()
    assert finish(client, url)["status"] == "ready"
    after = sequences.read(pid).sequence.slots
    assert [str(s.id) for s in after] == [slots[n]["id"] for n in (1, 0, 2)]
    assert after[0].blur_in.frames == 1
    assert client.get(f"/api/projects/{pid}/pacing").json()["operation_id"] != old["operation_id"]


def test_a_running_job_refuses_it_and_deletion_stops_it(local, monkeypatch):
    client, pid, _ = project(local)
    url = f"/api/projects/{pid}/pacing/reanalysis"
    before = stored(pid)
    monkeypatch.setattr(jobs, "active", ("other", "job", threading.Event(), None))
    refused = client.post(url)
    assert refused.status_code == 503 and refused.json()["error"]["code"] == "reference_busy"
    assert stored(pid) == before
    monkeypatch.setattr(jobs, "active", None)
    entered = threading.Event()

    def waiting(source, directory, stop, deadline):
        entered.set()
        assert stop.wait(5)
        raise engine.RetrievalFailure("interrupted", "Pacing stopped")

    monkeypatch.setattr(pacing, "pipeline", waiting)
    client.post(url)
    assert entered.wait(2)
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert jobs.active is None


def test_unconfirmed_processing_blocks_further_work_but_keeps_the_analysis(local, monkeypatch):
    client, pid, _ = project(local)
    old = client.get(f"/api/projects/{pid}/pacing").json()

    def unconfirmed(source, directory, *_):
        directory.mkdir(parents=True)
        raise engine.ProcessCleanupError

    monkeypatch.setattr(pacing, "pipeline", unconfirmed)
    failed = rerun(client, pid, "failed")
    assert failed["failure_code"] == "cleanup_failure"
    assert client.get(f"/api/projects/{pid}/pacing").json() == old
    pacing.recover()
    assert pacing.staging(failed["operation_id"]).exists()
    assert client.post(f"/api/projects/{pid}/pacing/reanalysis").status_code == 500


def test_it_needs_a_finished_analysis_of_a_reference(local):
    client, pid, _ = project(local, assign=False)
    song = song_project(client)["id"]
    refused = client.post(f"/api/projects/{song}/pacing/reanalysis")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "song_project"
    with projects.database() as db:
        db.execute("DELETE FROM pacing_operations WHERE project_id=?", (pid,))
    refused = client.post(f"/api/projects/{pid}/pacing/reanalysis")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "pacing_not_ready"


def test_a_project_without_slots_only_gets_the_new_analysis(local, monkeypatch):
    client, pid, _ = project(local, assign=False)
    with projects.database() as db:
        db.execute("DELETE FROM sequences WHERE project_id=?", (pid,))
    measures(monkeypatch, pid, (1, 1, 1), blurs=BLURS)
    summary = rerun(client, pid)["summary"]
    assert summary["blurs"] == 1 and summary["kept_slots"] == 0
    assert sequences.read(pid).status == "empty"


def test_slots_that_were_already_out_of_date_are_left_alone(local, monkeypatch):
    client, pid, _ = project(local)
    seed_pacing(pid, (1, 1, 1), 5)  # A newer analysis than the one the slots were made from.
    before = stored(pid)["sequences"]
    measures(monkeypatch, pid, (1, 1, 1), blurs=BLURS)
    assert "already out of date" in rerun(client, pid)["summary"]["notes"][0]
    assert stored(pid)["sequences"] == before

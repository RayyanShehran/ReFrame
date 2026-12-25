"""Re-analysing also measures the reference's camera motion again (reanalysis.py)."""

import threading

import pytest

import camera_motion
import generation
import pacing_analysis as pacing
import projects
import reanalysis
import reference_engine as engine
import reference_jobs as jobs
import sequence as sequences
from tests.test_color_analysis import finish
from tests.test_reanalysis import BLURS, measures, project, rerun, stored
from tests.test_songs import song_project
from tests.test_video_render import local as local  # noqa: F401

FRAMES = 90


def curve(start, end):
    """A zoom over the whole shot."""
    still = {"x": 0, "y": 0, "angle": 0}
    keys = [{"frame": f, "scale": s} | still for f, s in ((start, 1), (end - 1, 1.1))]
    return camera_motion.ShotMotion(
        start_frame=start,
        end_frame=min(end, FRAMES),
        keyframes=keys,
        moves=["zoom_in"],
    )


def measurement(shots, seconds=1.0):
    timings = {"decode_seconds": seconds, "estimate_seconds": seconds, "frames": FRAMES}
    return camera_motion.Measurement(
        width=108, height=192, shots=[curve(a, b) for a, b in shots], timings=timings
    )


@pytest.fixture
def moving(local, monkeypatch):
    """A project whose camera motion was measured with its three saved shots."""
    client, pid, slots = project(local)
    calls = []

    def measure(path, shots, directory, stop, deadline):
        calls.append(shots)
        return measurement(shots, seconds=len(calls))

    monkeypatch.setattr(camera_motion, "measure", measure)
    camera_motion.save_analysis(pid, measurement([(0, 30), (30, 60), (60, 90)]), 0)
    return client, pid, slots, calls


def spans(pid):
    return [(s.start_frame, s.end_frame) for s in camera_motion.read(pid).settings.shots]


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize(
    "lengths", [(1, 0.5, 0.5, 1), (0.8, 1.2, 1)], ids=["shot added", "cut moved"]
)
def test_the_motion_follows_the_new_shots(moving, monkeypatch, lengths, enabled):
    client, pid, _, _ = moving
    if not enabled:
        camera_motion.save(pid, camera_motion.SaveRequest(expected_revision=1, enabled=False))
    revision = camera_motion.read(pid).settings.revision
    measures(monkeypatch, pid, lengths)
    summary = rerun(client, pid)["summary"]
    ends = [round(sum(lengths[: n + 1]) * 30) for n in range(len(lengths))]
    result = camera_motion.read(pid)
    assert spans(pid) == list(zip([0, *ends], ends))
    assert (result.settings.enabled, result.settings.revision) == (enabled, revision + 1)
    assert result.status == "ready" and not result.outdated
    count = len(lengths)
    note = f"Camera motion was measured again: {count} of {count} reference shots move."
    assert note in summary["notes"]
    # The second run in a row measures the same and writes nothing at all.
    before = stored(pid)
    assert rerun(client, pid)["summary"]["changed"] is False
    assert stored(pid) == before


def test_unchanged_shots_keep_the_saved_motion(moving, monkeypatch):
    client, pid, _, calls = moving
    before = stored(pid)["camera_motion_settings"]
    measures(monkeypatch, pid, (1, 1, 1), blurs=BLURS)
    summary = rerun(client, pid)["summary"]
    assert summary["changed"] and summary["notes"] == []
    assert calls == [[(0, 30), (30, 60), (60, 90)]]
    assert stored(pid)["camera_motion_settings"] == before


def test_an_old_project_with_outdated_motion_is_found_and_repaired(moving, monkeypatch):
    client, pid, _, _ = moving
    url = f"/api/projects/{pid}/camera-motion"
    assert client.get(url).json()["outdated"] is False
    # As before this fix: the slots moved to the new shots and the motion stayed.
    measures(monkeypatch, pid, (1, 0.5, 0.5, 1))
    with monkeypatch.context() as patch:
        patch.setattr(reanalysis, "update_motion", lambda *_: False)
        rerun(client, pid)
    assert client.get(url).json()["outdated"] is True
    # It is only a note: the render still takes the saved motion.
    saved = sequences.read(pid).sequence
    assert camera_motion.render_binding(pid, 1, saved).shots
    slots = stored(pid)["sequences"]
    summary = rerun(client, pid)["summary"]
    assert summary["changed"] and len(summary["notes"]) == 1
    assert client.get(url).json()["outdated"] is False and len(spans(pid)) == 4
    assert stored(pid)["sequences"] == slots  # The slots were right already.


def test_a_merged_shot_and_the_end_of_the_video(moving):
    _, pid, _, _ = moving
    saved = camera_motion.read(pid).settings
    found = {"cut_detector": "camera-motion-cuts-v2"}
    blueprint = pacing.get_operation(pid).blueprint.model_copy(update=found)
    assert not camera_motion.other_shots(saved, blueprint)
    shot = blueprint.shots[0].model_copy(update={"end_seconds": 2})
    merged = blueprint.model_copy(update={"shots": [shot, blueprint.shots[2]]})
    assert camera_motion.other_shots(saved, merged)
    # A shot after the last measured frame has no curve, and that is not a difference.
    tail = blueprint.shots[2].model_copy(update={"start_seconds": 3, "end_seconds": 3.1})
    longer = blueprint.model_copy(update={"shots": [*blueprint.shots, tail]})
    assert not camera_motion.other_shots(saved, longer)
    # Without the cut detector the shots miss its cuts, so nothing can be said.
    blind = merged.model_copy(update={"cut_detector": "unavailable"})
    assert not camera_motion.other_shots(saved, blind)


@pytest.mark.parametrize("part", ["pacing", "motion", "timeout", "commit"])
def test_a_failure_in_either_measurement_changes_nothing(moving, monkeypatch, part):
    client, pid, _, _ = moving
    measures(monkeypatch, pid, (1, 0.5, 0.5, 1))
    before = stored(pid)

    def broken(*_):
        if part == "timeout":
            raise TimeoutError
        raise engine.RetrievalFailure("decode_failed", "Decoding failed.")

    target = {"pacing": (pacing, "pipeline"), "commit": (reanalysis, "update_motion")}
    monkeypatch.setattr(*target.get(part, (camera_motion, "measure")), broken)
    failed = rerun(client, pid, "failed")
    assert failed["failure_code"] == ("timeout" if part == "timeout" else "decode_failed")
    assert stored(pid) == before
    assert not pacing.staging(failed["operation_id"]).exists()


def test_nothing_else_starts_while_the_motion_is_measured(moving, monkeypatch):
    client, pid, _, _ = moving
    url = f"/api/projects/{pid}/pacing/reanalysis"
    measures(monkeypatch, pid, (1, 0.5, 0.5, 1))
    before, entered, release = stored(pid), threading.Event(), threading.Event()

    def held(path, shots, *_):
        entered.set()
        assert release.wait(10)
        return measurement(shots)

    monkeypatch.setattr(camera_motion, "measure", held)
    first = client.post(url).json()
    assert entered.wait(5)
    try:
        assert client.get(url).json()["stage"] == "Measuring camera motion"
        assert stored(pid) == before
        assert client.post(url).json()["operation_id"] == first["operation_id"]
        render = client.post(
            f"/api/projects/{pid}/render",
            json={
                "expected_revision": 1,
                "expected_sequence_revision": 2,
                "expected_motion_revision": 1,
            },
        )
        assert render.status_code == 503 and render.json()["error"]["code"] == "reference_busy"
        # The choice can be changed meanwhile, and it is the one that is kept.
        camera_motion.save(pid, camera_motion.SaveRequest(expected_revision=1, enabled=False))
    finally:
        release.set()
    assert finish(client, url)["status"] == "ready"
    settings = camera_motion.read(pid).settings
    assert (settings.enabled, settings.revision, len(settings.shots)) == (False, 3, 4)


def test_stopping_or_closing_during_the_motion_changes_nothing(moving, monkeypatch):
    client, pid, _, _ = moving
    measures(monkeypatch, pid, (1, 0.5, 0.5, 1))
    before, entered = stored(pid), threading.Event()

    def waiting(path, shots, directory, stop, deadline):
        directory.mkdir(parents=True)
        entered.set()
        assert stop.wait(5)
        raise engine.RetrievalFailure("interrupted", "Stopped")

    monkeypatch.setattr(camera_motion, "measure", waiting)
    client.post(f"/api/projects/{pid}/pacing/reanalysis")
    assert entered.wait(5)
    jobs.active[2].set()
    assert finish(client, f"/api/projects/{pid}/pacing/reanalysis")["status"] == "failed"
    assert stored(pid) == before
    # The app closed in the middle: only the staging folder is left, and the start removes it.
    operation, _ = reanalysis.begin_operation(pid)
    (pacing.staging(operation.operation_id) / "camera-motion").mkdir(parents=True)
    reanalysis.runs.clear()
    pacing.recover()
    assert stored(pid) == before and not pacing.staging(operation.operation_id).exists()


def test_a_project_without_measured_motion_stays_without(local, monkeypatch):
    client, pid, _ = project(local)
    monkeypatch.setattr(camera_motion, "measure", lambda *_: pytest.fail("Not measured"))
    # The on/off choice alone is not a measurement.
    camera_motion.save(pid, camera_motion.SaveRequest(expected_revision=0, enabled=False))
    before = stored(pid)["camera_motion_settings"]
    measures(monkeypatch, pid, (1, 0.5, 0.5, 1))
    assert rerun(client, pid)["summary"]["changed"]
    assert stored(pid)["camera_motion_settings"] == before
    assert not camera_motion.read(pid).outdated


def test_song_projects_never_say_outdated(local):
    song = song_project(local[0])["id"]
    result = local[0].get(f"/api/projects/{song}/camera-motion").json()
    assert (result["status"], result["outdated"]) == ("default", False)


def test_generate_measures_with_the_saved_shots_as_before(moving, tmp_path):
    _, pid, _, calls = moving
    stop, deadline = threading.Event(), float("inf")
    assert generation.camera_motion is camera_motion
    camera_motion.analyze_project(pid, tmp_path / "motion", stop, deadline)
    assert calls == [[(0, 30), (30, 60), (60, 90)]]
    with projects.database() as db:
        assert db.execute("SELECT count(*) FROM camera_motion_settings").fetchone()[0] == 1

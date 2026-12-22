import hashlib
import math
import shutil
import subprocess
import threading
import time

import pytest

import color_analysis as color
import pacing_analysis as pacing
import projects
import reference_engine as engine
import reference_jobs as jobs
from references import ReferenceError
from tests.test_color_analysis import finish, generated, prepared
from tests.test_color_analysis import local as local  # noqa: F401


def fixture(path, segments):
    colors = [rgb for rgb, frames in segments for _ in range(frames)]
    return generated(path, colors, frames_per_color=1)


def analyze(tmp_path, segments):
    path = tmp_path / "fixture.mkv"
    fixture(path, segments)
    source = {
        "path": path,
        "identity": color.Source(
            video_id="123",
            canonical_url="https://www.tiktok.com/@fixture/video/123",
            media_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        ),
    }
    return pacing.pipeline(source, tmp_path / "stage", threading.Event(), time.monotonic() + 10)[1]


def test_real_constant_zero_cuts_one_shot(tmp_path):
    result = analyze(tmp_path, [((128, 128, 128), 24)])
    assert result.successful_frames == 24
    assert result.candidate_cut_timestamps == []
    assert result.shot_count == 1 and result.estimated_cut_count == 0
    assert result.mean_shot_seconds == result.median_shot_seconds == 2
    assert result.shots[0].start_seconds == 0 and result.shots[0].end_seconds == 2
    assert result.cuts_per_minute == 0


def test_real_abrupt_changes_unequal_lengths(tmp_path):
    result = analyze(tmp_path, [((0, 0, 0), 12), ((255, 255, 255), 24), ((0, 0, 0), 48)])
    assert result.successful_frames == 84
    assert result.candidate_cut_timestamps == pytest.approx([1, 3], abs=1 / 12)
    assert [s.duration_seconds for s in result.shots] == pytest.approx([1, 2, 4], abs=1 / 12)
    assert result.shot_count == 3
    assert result.mean_shot_seconds == pytest.approx(7 / 3)
    assert result.median_shot_seconds == 2
    assert result.cuts_per_minute == pytest.approx(120 / 7)
    assert result.threshold == 10 and result.processing_width == result.processing_height == 64
    assert result.tool_versions["ffmpeg"]
    assert result.other_categories.transitions == "not_analyzed"


def test_real_one_frame_flash_is_false_positive(tmp_path):
    result = analyze(tmp_path, [((0, 0, 0), 12), ((255, 255, 255), 1), ((0, 0, 0), 12)])
    # A flash within one shot is mistaken for a cut; returning from it is missed by scdet.
    assert result.candidate_cut_timestamps == pytest.approx([1], abs=1 / 12)
    assert result.shot_count == 2
    assert any("Flashes" in warning for warning in result.interpretation_limits)


def test_real_wide_video_downscales_without_crop(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg required for generated-media integration")
    path = tmp_path / "wide.mkv"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=gray:s=640x360:r=12:d=1",
            "-c:v",
            "libx264",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=10,
    )
    source = {
        "path": path,
        "identity": color.Source(
            video_id="123",
            canonical_url="https://www.tiktok.com/@fixture/video/123",
            media_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        ),
    }
    _, result = pacing.pipeline(
        source, tmp_path / "stage", threading.Event(), time.monotonic() + 10
    )
    assert (result.processing_width, result.processing_height) == (320, 180)
    assert result.successful_frames == 12 and result.shot_count == 1


def record(index, timestamp, score=0, cut=False):
    return (
        f"frame:{index} pts:{index} pts_time:{timestamp}\n"
        f"lavfi.scd.mafd={score}\nlavfi.scd.score={score}\n"
        + (f"lavfi.scd.time={timestamp}\n" if cut else "")
    ).encode()


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"frame:0 pts:0 pts_time:0\n",
        record(0, "nan"),
        record(0, 0, math.inf),
        record(0, 0) + record(2, 1),
        record(0, 0) + record(1, -1),
        record(0, 0)[:-1],
    ],
)
def test_missing_incomplete_nonfinite_detector_output_fails(raw):
    with pytest.raises((engine.RetrievalFailure, engine.ToolOutputError, ValueError)):
        pacing.parse_detector(raw, 2, threading.Event(), time.monotonic() + 5)


def test_sorted_unique_interior_boundaries_and_candidate_cap():
    raw = record(0, 0) + record(1, 1, 50, True) + record(2, 1, 50, True) + record(3, 2, 50, True)
    cuts, count = pacing.parse_detector(raw, 2, None, time.monotonic() + 5)
    assert cuts == [1] and count == 4
    raw = record(0, 0) + b"".join(record(i, i / 100, 50, True) for i in range(1, 1002))
    with pytest.raises(engine.RetrievalFailure) as error:
        pacing.parse_detector(raw, 20, None, time.monotonic() + 5)
    assert error.value.code == "cut_limit"


def levels(*runs):
    """Per-frame (means, stds) from (mean, std, frames) runs."""
    means = [m for m, _, n in runs for _ in range(n)]
    return means, [d for _, d, n in runs for _ in range(n)]


def test_film_burn_between_shots_is_one_white_flash():
    # third 1084: two frames of flat overexposed white between two shots (measured luma).
    means, stds = levels((102, 68, 10), (234, 8, 1), (207, 6, 1), (199, 27, 1), (94, 47, 10))
    assert pacing.flashes(means, stds, [10, 13]) == [
        pacing.FlashEvent(type="white", start_frame=10, frames=3, peak=234)
    ]


def test_white_flash_fading_to_black_is_one_black_flash():
    # fk 241: a hard cut to white that fades linearly to black, then a hard cut in.
    fade = [(round(239 - 17 * k), 8, 1) for k in range(15)]
    means, stds = levels((70, 72, 10), *fade, (47, 57, 10))
    assert pacing.flashes(means, stds, [10, 13, 25]) == [
        pacing.FlashEvent(type="black", start_frame=10, frames=15, peak=239)
    ]
    # A quick dip to black between shots is a black flash peaking at its black.
    means, stds = levels((90, 50, 10), (6, 3, 2), (100, 45, 10))
    assert pacing.flashes(means, stds, [12]) == [
        pacing.FlashEvent(type="black", start_frame=10, frames=2, peak=6)
    ]


def test_shots_leaks_black_stretches_and_flashes_away_from_cuts_are_not_flashes():
    cases = [
        ((60, 40, 10), (230, 45, 30)),  # A bright but textured shot (fk90's yellow close-ups).
        ((70, 40, 10), (240, 10, 8), (100, 40, 10)),  # White held too long for a flash.
        ((136, 55, 10), (197, 13, 1), (226, 5, 1), (215, 14, 1), (164, 37, 10)),  # Light leak.
        ((114, 37, 10), (11, 3, 20)),  # Cut into a long dark shot (handwritten 366).
        ((95, 57, 10), (0, 0, 24)),  # Cut to black at the end (third 1138).
    ]
    for runs in cases:
        assert pacing.flashes(*levels(*runs), [10]) == []
    # The flash shape at a cut is one, away from any cut candidate it is not.
    means, stds = levels((102, 68, 10), (234, 8, 2), (94, 47, 10))
    assert len(pacing.flashes(means, stds, [12])) == 1
    assert pacing.flashes(means, stds, [20]) == []


def test_flashes_default_to_none_in_blueprints_saved_before_them():
    assert pacing.Blueprint.model_fields["flashes"].default_factory() == []


def test_failure_retry_migration_and_hash_invalidation_preserve_color(local, tmp_path, monkeypatch):
    client, saved = prepared(local, tmp_path)
    color_url = f"/api/projects/{saved['id']}/style-blueprint"
    url = f"/api/projects/{saved['id']}/pacing"
    client.post(color_url)
    original = finish(client, color_url)["blueprint"]
    with projects.database() as connection:
        connection.execute("DROP TABLE pacing_operations")
        connection.execute("PRAGMA user_version=3")
    projects.initialize()
    assert client.get(color_url).json()["blueprint"] == original
    assert client.get(url).json()["status"] == "idle"
    real = engine.run_command

    def empty(args, stage, name, *args_rest, **kwargs):
        if name == "pacing-detector":
            return subprocess.CompletedProcess(args, 0, b"", "")
        return real(args, stage, name, *args_rest, **kwargs)

    monkeypatch.setattr(engine, "run_command", empty)
    first = client.post(url).json()
    assert finish(client, url)["failure_code"] == "detector_output_missing"
    assert client.get(color_url).json()["blueprint"] == original
    monkeypatch.setattr(engine, "run_command", real)
    second = client.post(url).json()
    result = finish(client, url)
    assert result["status"] == "ready" and second["operation_id"] != first["operation_id"]
    pacing.recover()
    assert client.get(url).json()["blueprint"] == result["blueprint"]
    assert client.post(url).json()["operation_id"] == second["operation_id"]
    assert client.get(color_url).json()["blueprint"] == original
    reference = jobs.get_operation(saved["id"])
    path = jobs.destination(saved["id"], reference.operation_id)
    data = path.read_bytes()
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    invalid = client.get(url).json()
    assert invalid["failure_code"] == "source_changed" and invalid["blueprint"] is None


def test_stale_and_deleted_pacing_cannot_publish(local, tmp_path):
    _, saved = prepared(local, tmp_path)
    operation, source = pacing.begin_operation(saved["id"])
    current, result = pacing.pipeline(
        source, pacing.staging(operation.operation_id), threading.Event(), time.monotonic() + 10
    )
    pacing.recover()
    newer, _ = pacing.begin_operation(saved["id"])
    with pytest.raises(engine.RetrievalFailure):
        pacing.commit(
            saved["id"],
            operation.operation_id,
            current,
            result,
            threading.Event(),
            time.monotonic() + 10,
        )
    assert pacing.get_operation(saved["id"]).operation_id == newer.operation_id
    projects.delete_project(saved["id"])
    with pytest.raises(ReferenceError):
        pacing.commit(
            saved["id"],
            newer.operation_id,
            current,
            result,
            threading.Event(),
            time.monotonic() + 10,
        )


def test_pacing_uses_shared_slot_and_owned_deletion(local, tmp_path, monkeypatch):
    client, saved = prepared(local, tmp_path)
    entered, released = threading.Event(), threading.Event()

    def waiting(source, stage, stop, deadline):
        stage.mkdir()
        entered.set()
        assert stop.wait(5)
        released.set()
        raise engine.RetrievalFailure("interrupted", "Pacing stopped")

    monkeypatch.setattr(pacing, "pipeline", waiting)
    url = f"/api/projects/{saved['id']}/pacing"
    first = client.post(url).json()
    assert entered.wait(2)
    try:
        assert client.post(url).json()["operation_id"] == first["operation_id"]
        assert client.post(f"/api/projects/{saved['id']}/style-blueprint").status_code == 503
        assert client.get(f"/api/projects/{saved['id']}").status_code == 200
        assert client.delete(f"/api/projects/{saved['id']}").status_code == 204
        assert released.is_set() and jobs.active is None
        assert not pacing.staging(first["operation_id"]).exists()
    finally:
        if jobs.active:
            jobs.active[2].set()
            client.portal.call(jobs.shutdown)


def test_pacing_quarantine_blocks_color_and_survives_recovery(local, tmp_path, monkeypatch):
    client, saved = prepared(local, tmp_path)

    def unconfirmed(*args, **kwargs):
        raise engine.ProcessCleanupError

    monkeypatch.setattr(engine, "run_command", unconfirmed)
    url = f"/api/projects/{saved['id']}/pacing"
    client.post(url)
    result = finish(client, url)
    assert result["failure_code"] == "cleanup_failure"
    stage = pacing.staging(result["operation_id"])
    pacing.recover()
    assert stage.exists()
    assert client.post(f"/api/projects/{saved['id']}/style-blueprint").status_code == 500
    assert client.delete(f"/api/projects/{saved['id']}").status_code == 500


def source_for(path):
    return {
        "path": path,
        "identity": color.Source(
            video_id="123",
            canonical_url="https://www.tiktok.com/@fixture/video/123",
            media_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        ),
    }


def test_real_dark_cuts_that_scdet_misses_are_added_by_the_cut_detector(tmp_path):
    pytest.importorskip("numpy")
    from tests.test_camera_motion import encode, scene

    frames = (
        scene(1, 20, gain=1.0, level=22)
        + scene(2, 20, gain=1.0, level=30)
        + scene(5, 20, gain=0.15, level=4)
    )
    path = encode(tmp_path / "dark.mp4", frames)
    _, result = pacing.pipeline(
        source_for(path), tmp_path / "stage", threading.Event(), time.monotonic() + 30
    )
    assert result.schema_version == 2 and result.algorithm_version == pacing.ALGORITHM
    assert result.scdet_cut_timestamps == []  # scdet misses both dark cuts...
    assert result.detected_cut_frames == [20, 40]  # ...the cut detector finds them...
    assert [round(t * 30) for t in result.candidate_cut_timestamps] == [
        20,
        40,
    ]  # ...and slots use them.
    assert result.cut_detector == "camera-motion-cuts-v2"
    assert result.rhythm is None  # No audio track.
    assert result.timings.detector_seconds >= 0


def test_a_real_cut_hidden_by_a_blur_is_added_with_its_blur(tmp_path):
    np = pytest.importorskip("numpy")
    import camera_motion
    from tests.test_blur_detection import smear
    from tests.test_camera_motion import encode, scene

    def shots(second):
        frames = scene(1, 20) + scene(second, 20)
        return [smear(f, 6, 0).astype(f.dtype) if 18 <= i < 21 else f for i, f in enumerate(frames)]

    def analyse(name, frames):
        path = encode(tmp_path / f"{name}.mp4", frames)
        _, result = pacing.pipeline(
            source_for(path), tmp_path / name, threading.Event(), time.monotonic() + 30
        )
        decoded = camera_motion.decode(path, tmp_path, time.monotonic() + 30)
        return camera_motion.cut_frames(np, decoded), result

    detected, result = analyse("cut", shots(2))
    assert detected == [] and result.scdet_cut_timestamps == []  # Both detectors miss it.
    assert result.detected_cut_frames == [20]
    assert [round(t * 30) for t in result.candidate_cut_timestamps] == [20]
    [blur] = result.blurs
    assert (blur.cut_frame, blur.before, blur.after) == (20, 2, 1)
    assert result.flashes == []

    _, result = analyse("one-shot", shots(1))
    assert result.candidate_cut_timestamps == [] and result.blurs == []


@pytest.mark.parametrize("rate", [30, 60])
def test_a_long_blur_is_the_same_at_30_and_60_fps(tmp_path, rate):
    np = pytest.importorskip("numpy")
    import camera_motion
    from tests.test_blur_detection import smear
    from tests.test_camera_motion import encode, scene

    # One blurred 30 fps frame before the cut and four after it: 167 ms.
    n = rate // 30
    frames = scene(1, 20 * n) + scene(2, 20 * n)
    for i in range(19 * n, 24 * n):
        frames[i] = smear(frames[i], 6, 0).astype(frames[i].dtype)
    path = encode(tmp_path / "long.mp4", frames, rate)
    decoded = camera_motion.decode(path, tmp_path, time.monotonic() + 30)
    assert len(decoded) == 40
    assert pacing.hidden_cuts(np, decoded, []) == [20]
    [blur] = pacing.blurs(np, decoded, [20])
    assert (blur.before, blur.after) == (1, 4)


def test_real_reference_rhythm_is_measured_from_its_audio(tmp_path):
    np = pytest.importorskip("numpy")
    import wave

    from tests.test_beats import clicks

    video = tmp_path / "video.mkv"
    fixture(video, [((128, 128, 128), 12 * 12)])
    sound = tmp_path / "clicks.wav"
    samples = clicks(np.arange(0.5, 11.5, 0.5), 12)  # 120 BPM
    with wave.open(str(sound), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(22050)
        out.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    path = tmp_path / "reference.mkv"
    subprocess.run(
        [shutil.which("ffmpeg"), "-v", "error", "-i", str(video), "-i", str(sound)]
        + ["-c:v", "copy", "-c:a", "aac", str(path)],
        check=True,
        capture_output=True,
        timeout=30,
    )
    _, result = pacing.pipeline(
        source_for(path), tmp_path / "stage", threading.Event(), time.monotonic() + 30
    )
    assert result.rhythm is not None and result.rhythm.clear
    assert result.rhythm.tempo_bpm == pytest.approx(120, abs=2)
    assert result.candidate_cut_timestamps == []  # A still picture: no cuts from either detector.

import json
import shutil
import sqlite3
import subprocess
import time

import pytest

import beats
import clips
import projects
import reference_jobs as jobs
import video_render as render
from tests.test_color_analysis import generated
from tests.test_color_analysis import local as local  # noqa: F401
from tests.test_projects import create

REAL_PROBE = clips.probe_file  # The project fixture fakes clip probing; song flows need FFprobe.


def wait(client, url, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get(url).json()
        if data["status"] != "running" and jobs.active is None:
            return data
        time.sleep(0.05)
    pytest.fail(f"{url} did not finish")


def song_file(path, seconds=12, period=0.5):
    """A click every `period` seconds: a clear 120 BPM beat by default."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg required for generated-media integration")
    click = f"0.8*sin(2*PI*1000*t)*lt(mod(t\\,{period})\\,0.02)"
    subprocess.run(
        [ffmpeg, "-v", "error", "-f", "lavfi", "-i", f"aevalsrc={click}:s=44100:d={seconds}"]
        + ["-c:a", "pcm_s16le" if path.suffix == ".wav" else "libmp3lame", str(path)],
        check=True,
    )
    return path


def song_project(client):
    response = client.post("/api/projects", json={"name": "Song", "kind": "song"})
    assert response.status_code == 201, response.text
    return response.json()


def upload(client, pid, path, kind="song", content_type="audio/wav"):
    url = f"/api/projects/{pid}/{kind}"
    with path.open("rb") as file:
        return client.post(url, files={"file": (path.name, file, content_type)})


# grid_cuts: a pure helper.


def test_grid_cuts_on_every_second_beat():
    times = [0.5 * k for k in range(1, 9)]  # Beats at frames 15, 30, ... 120.
    assert beats.grid_cuts(times, 2, 150) == ([15, 45, 75, 105], 2)
    assert beats.grid_cuts(times, 1, 150) == ([15, 30, 45, 60, 75, 90, 105, 120], 1)


def test_grid_cuts_widen_to_every_4_then_8_beats_past_60_slots():
    fast = [k * 0.3 for k in range(1, 400)]  # 200 BPM for 120 s: every 4 is 100 cuts, 8 is 50.
    cuts, every = beats.grid_cuts(fast, 2, 3600)
    assert every == 8 and len(cuts) == 50
    medium = [k * 0.5 for k in range(1, 236)]  # 120 BPM: every 2 is 118 cuts, every 4 is 59.
    cuts, every = beats.grid_cuts(medium, 2, 3600)
    assert every == 4 and len(cuts) == 59
    assert all(b - a == 60 for a, b in zip(cuts, cuts[1:]))


def test_grid_cuts_keep_every_slot_at_least_min_frames():
    # A beat 1 frame in, two beats 2 frames apart and one 2 frames before the end.
    cuts, _ = beats.grid_cuts([1 / 30, 1.0, 1 + 2 / 30, 2.0, 98 / 30], 1, 100)
    assert cuts == [30, 60]
    edges = [0, *cuts, 100]
    assert min(b - a for a, b in zip(edges, edges[1:])) >= beats.MIN_SLOT_FRAMES
    assert beats.grid_cuts([1.0, 2.0, 3.0], 1, 120, min_frames=40) == ([60], 1)


def test_grid_cuts_ignore_beats_past_the_song_length_used():
    times = [1.0 * k for k in range(1, 200)]  # Beats run on past 120 s.
    cuts, _ = beats.grid_cuts(times, 2, 3600)
    assert cuts and max(cuts) <= 3600 - beats.MIN_SLOT_FRAMES
    assert beats.grid_cuts([1.0, 5.0, 9.0], 1, 150) == ([30], 1)


# Schema 25 migration.


def test_schema_24_projects_migrate_unchanged_as_reference_projects(local):
    client, _, _ = local
    saved = create(client)
    with projects.database() as db:  # Put the tables back as schema 24 had them.
        db.execute("ALTER TABLE projects DROP COLUMN kind")  # Schema 24 had no kind.
        before = dict(db.execute("SELECT * FROM projects").fetchone())
        db.execute("DROP TABLE songs")
        db.execute("DROP TABLE song_operations")
        db.execute("PRAGMA user_version = 24")
    projects.initialize()
    with projects.database() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 25
        after = dict(db.execute("SELECT * FROM projects").fetchone())
        assert db.execute("SELECT count(*) FROM songs").fetchone()[0] == 0
    assert after == before | {"kind": "reference"}
    details = client.get(f"/api/projects/{saved['id']}").json()
    assert details["kind"] == "reference"
    assert details["reference"] == saved["reference"]
    with projects.database() as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE projects SET kind='other'")


def test_project_kind_and_link_must_agree(local):
    client, _, calls = local
    for body in (
        {"name": "Song", "kind": "song", "reference_url": "https://www.tiktok.com/@a/video/1"},
        {"name": "Reference", "kind": "reference"},
        {"name": "Reference"},
    ):
        assert client.post("/api/projects", json=body).status_code == 422
    saved = song_project(client)
    assert saved["kind"] == "song" and saved["reference"] is None
    assert not calls  # A song project never inspects a link.
    assert client.get("/api/projects").json()[0]["kind"] == "song"


# The probe and decode accept audio-only files.


def test_probe_accepts_audio_only_files_longer_than_120_seconds(tmp_path):
    path = song_file(tmp_path / "song.mp3", seconds=130)
    with pytest.raises(ValueError):
        render.probe(path, tmp_path, time.monotonic() + 30)
    video, audio, duration = render.probe(path, tmp_path, time.monotonic() + 30, limit=600.1)
    assert video is None and audio["codec_name"] == "mp3"
    assert duration == pytest.approx(130, abs=0.1)


def test_song_decode_uses_only_the_first_120_seconds(tmp_path):
    np = pytest.importorskip("numpy")
    import pacing_analysis

    path = song_file(tmp_path / "song.wav", seconds=125)
    samples = pacing_analysis.reference_audio(
        np, path, tmp_path, time.monotonic() + 30, limit=600.1
    )
    assert len(samples) == 120 * beats.SR


# The song project flow, through the API.


def test_song_upload_checks_type_and_project_kind(local, monkeypatch):
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    song = song_file(directory / "song.wav", seconds=3)
    reference = create(client)
    assert upload(client, reference["id"], song).json()["error"]["code"] == "reference_project"
    pid = song_project(client)["id"]
    fake = directory / "fake.mp3"
    fake.write_bytes(b"not audio at all")
    assert upload(client, pid, fake, content_type="audio/mpeg").status_code == 415
    video = directory / "clip.mov"
    video.write_bytes(b"x")
    assert upload(client, pid, video, content_type="video/quicktime").status_code == 415
    assert client.get(f"/api/projects/{pid}/song").json() == {"status": "empty", "song": None}
    result = upload(client, pid, song)
    assert result.status_code == 200, result.text
    assert result.json()["song"]["duration_seconds"] == pytest.approx(3, abs=0.05)
    assert upload(client, pid, song).json()["error"]["code"] == "song_exists"
    assert client.delete(f"/api/projects/{pid}/song").json()["status"] == "empty"
    assert upload(client, pid, song).status_code == 200
    assert not list((directory / "project-staging").glob("song-*"))


def test_song_project_renders_cuts_on_every_second_beat_with_the_song_audio(local, monkeypatch):
    pytest.importorskip("numpy")
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid = song_project(client)["id"]
    base = f"/api/projects/{pid}"
    assert upload(client, pid, song_file(directory / "song.wav")).status_code == 200
    for index, colors in enumerate((((200, 0, 0),) * 3, ((0, 0, 200),) * 3)):
        clip = directory / f"clip{index}.mp4"
        generated(clip, colors)
        assert upload(client, pid, clip, "clips", "video/mp4").status_code == 200

    assert client.post(f"{base}/song/rhythm").status_code == 202
    rhythm = wait(client, f"{base}/song/rhythm")
    assert rhythm["status"] == "ready", rhythm
    assert rhythm["blueprint"]["rhythm"]["clear"] is True
    assert rhythm["blueprint"]["rhythm"]["tempo_bpm"] == pytest.approx(120, abs=2)

    generated_sequence = client.post(f"{base}/sequence/generate", json={"expected_revision": 0})
    assert generated_sequence.status_code == 200, generated_sequence.text
    result = generated_sequence.json()
    sequence = result["sequence"]
    assert result["status"] == "ready", result
    assert sequence["algorithm_version"] == "song-beats-30fps-v1"
    assert sequence["pacing"] is None and sequence["song"]["source"]["media_sha256"]
    assert sequence["music"]["mode"] == "song" and sequence["music"]["every_beats"] == 2
    assert sequence["output_frames"] == 360
    cuts = [slot["output_start_frame"] for slot in sequence["slots"][1:]]
    assert all(abs(b - a - 30) <= 1 for a, b in zip(cuts, cuts[1:])), cuts
    clip_ids = [slot["clip_id"] for slot in sequence["slots"]]
    assert all(clip_ids) and clip_ids[0] != clip_ids[1]  # Clips are dealt in turn.
    assert all(slot["reference_start_frame"] is None for slot in sequence["slots"])

    audio = client.post(f"{base}/audio", json={"expected_revision": 0, "mode": "song"})
    assert audio.status_code == 200, audio.text
    assert audio.json()["settings"]["song"] == sequence["song"]["source"]
    assert audio.json()["availability"]["song_duration_seconds"] == pytest.approx(12, abs=0.05)

    start = client.post(
        f"{base}/render",
        json={
            "expected_revision": 0,
            "expected_audio_revision": 1,
            "expected_sequence_revision": sequence["revision"],
        },
    )
    assert start.status_code == 202, start.text
    done = wait(client, f"{base}/render")
    assert done["status"] == "ready", done
    assert done["outdated"] is False  # No color recipe must not mark a song render outdated.
    output = done["output"]
    assert output["has_audio"] and output["duration_seconds"] == pytest.approx(12, abs=0.05)
    target = render.destination(pid, output["output_id"])
    streams = json.loads(
        subprocess.run(
            [shutil.which("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(target)],
            check=True,
            capture_output=True,
        ).stdout
    )["streams"]
    assert {s["codec_type"] for s in streams} == {"video", "audio"}
    reference_only_requests_do_not_conflict_or_crash(client, pid)


def reference_only_requests_do_not_conflict_or_crash(client, pid):
    """Every read returns 200 on a song project; no request at all is a server error."""
    skipped = {"/api/projects/{project_id}/framing/source"}  # Needs footage in every project.
    for route in client.app.routes:
        path = getattr(route, "path", "")
        if path.count("{") != 1 or "{project_id}" not in path:
            continue
        url = path.replace("{project_id}", pid)
        if "GET" in route.methods and path not in skipped:
            response = client.get(url)
            assert response.status_code == 200, (path, response.text)
        if "POST" in route.methods and not path.endswith(("/song", "/clip", "/clips")):
            response = client.post(url, json={})
            assert response.status_code < 500, (path, response.text)
            wait(client, f"/api/projects/{pid}/render")  # Let any started job finish.


def test_reference_only_requests_on_a_new_song_project_do_not_conflict_or_crash(local):
    client, _, _ = local
    pid = song_project(client)["id"]
    reference_only_requests_do_not_conflict_or_crash(client, pid)
    # Starting reference work on a song project is a clear 409, not a crash.
    retrieval = client.post(f"/api/projects/{pid}/reference-media")
    assert retrieval.status_code == 409 and retrieval.json()["error"]["code"] == "song_project"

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
    assert sequence["algorithm_version"] == "song-beats-30fps-v2"
    assert sequence["music"]["style"] == "every_2" and sequence["music"]["widened"] == 1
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
    skipped = {
        "/api/projects/{project_id}/framing/source",  # Needs footage in every project.
        "/api/projects/{project_id}/song/audio",  # Media: 404 until a song exists (test_song_trim).
    }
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


# Cutting styles: pure helpers.


def rhythm(times, tempo=120.0, strength=0.9):
    return beats.Rhythm(tempo_bpm=tempo, strength=strength, clear=bool(times), beats=times)


def test_every_n_styles_match_grid_cuts_and_report_widening():
    times = [0.5 * k for k in range(1, 21)]  # 120 BPM from 0.5 s: beats every 15 frames.
    for n in (1, 2, 4):
        cuts, widen, intro, fallback = beats.song_cuts(rhythm(times), 330, f"every_{n}")
        assert (cuts, widen) == (beats.grid_cuts(times, n, 330)[0], 1)
        assert all(b - a == 15 * n for a, b in zip(cuts, cuts[1:]))
        assert (widen, intro, fallback) == (1, 0, None)
    fast = [0.3 * k for k in range(1, 400)]  # 200 BPM for 120 s.
    assert beats.song_cuts(rhythm(fast), 3600, "every_1")[:2] == (
        beats.grid_cuts(fast, 8, 3600)[0],
        8,
    )


def test_minimum_shot_length_applies_after_the_style():
    times = [0.5 * k for k in range(1, 21)]
    cuts, *_ = beats.song_cuts(rhythm(times), 330, "every_1", min_frames=40)
    assert cuts == [45, 90, 135, 180, 225, 270]  # The first slot counts too: 15 frames is short.
    edges = [0, *cuts, 330]
    assert min(b - a for a, b in zip(edges, edges[1:])) >= 40


def test_strong_beats_follow_the_loudest_kick_phase_in_each_run():
    times = [0.5 * k for k in range(1, 17)]  # 16 beats; the kick is loudest on beats 2, 6, 10, 14.
    accent = [3.0 if k % 4 == 1 else 1.0 for k in range(16)]
    assert beats.downbeats(times, accent) == [1.0, 3.0, 5.0, 7.0]
    # After a 3 s gap the bar restarts on its own loudest phase.
    later = times + [11.0 + 0.5 * k for k in range(8)]
    accent2 = accent + [3.0 if k % 4 == 3 else 1.0 for k in range(8)]
    assert beats.downbeats(later, accent2)[-2:] == [12.5, 14.5]
    cuts, widen, _, _ = beats.song_cuts(rhythm(times), 300, "strong", features=(accent, [0] * 16))
    assert cuts == [30, 90, 150, 210] and widen == 1


def test_match_energy_cuts_faster_in_loud_sections():
    times = [0.5 * k for k in range(1, 49)]  # 24 s: quiet, then middle, then loud 8 s sections.
    energy = [-40.0] * 16 + [-25.0] * 16 + [-10.0] * 16
    assert beats.energy_steps(energy) == [4] * 16 + [2] * 16 + [1] * 16
    cuts, *_ = beats.song_cuts(rhythm(times), 740, "energy", features=([0] * 48, energy))
    gaps = [b - a for a, b in zip(cuts, cuts[1:])]
    assert gaps[0] == 60 and gaps[-1] == 15  # Every 4th beat when quiet, every beat when loud.
    assert 30 in gaps
    many = [0.25 * k for k in range(1, 480)]  # Loud for 120 s at 240 BPM: widened, and reported.
    cuts, widen, *_ = beats.song_cuts(
        rhythm(many), 3600, "energy", features=([0] * 479, [-10.0] * 479)
    )
    assert widen > 1 and len(cuts) < beats.MAX_SLOTS


def test_long_beatless_stretches_mid_song_and_the_outro_split_like_the_intro():
    # Beats every 15 frames to 5 s, none from 5 s to 15 s, beats again to 20 s, then 10 s silent.
    times = [0.5 * k for k in range(1, 11)] + [15 + 0.5 * k for k in range(11)]
    cuts, widen, intro, _ = beats.song_cuts(rhythm(times), 900, "every_2")
    assert (widen, intro) == (1, 0)
    gap = [c for c in cuts if 150 < c < 450]
    assert gap == list(range(180, 450, 30))  # 300 frames in 10 slots of 30, not one slot.
    outro = [c for c in cuts if c > 600]
    assert outro == list(range(630, 900, 30))  # The silent end splits the same way.
    assert max(b - a for a, b in zip(cuts, cuts[1:])) <= 45  # No slot over 1.5 typical.
    # A missed beat at every 1 (2 slots long) is not a beatless stretch.
    steady = [0.5 * k for k in range(1, 21)]
    assert 315 not in beats.song_cuts(rhythm(steady), 330, "every_1")[0]


def test_a_late_first_beat_splits_the_intro_into_slot_sized_pieces():
    times = [10 + 0.5 * k for k in range(20)]  # 10 s of intro, then a beat every 15 frames.
    cuts, widen, intro, _ = beats.song_cuts(rhythm(times), 600, "every_2")
    assert intro == 9 and cuts[:10] == [30 * k for k in range(1, 11)]  # 300 frames in 10 slots.
    assert all(b - a == 30 for a, b in zip(cuts[9:], cuts[10:]))
    # A beat at 0 s is too close to the start to cut; the long first slot it leaves in a quiet
    # section (every 4th beat) is the style's step, not a beatless intro.
    quiet = [0.5 * k for k in range(24)]
    energy = ([0] * 24, [-40.0] * 8 + [-25.0] * 8 + [-10.0] * 8)
    assert beats.song_cuts(rhythm(quiet), 360, "energy", features=energy)[2] == 0
    # A short intro (under 1.5 slots) stays one slot.
    assert beats.song_cuts(rhythm([1.2 + 0.5 * k for k in range(20)]), 600)[2] == 0


def test_songs_without_a_clear_beat_cut_on_a_fixed_grid():
    usable = rhythm([], tempo=100.0, strength=0.4)  # 2 beats at 100 BPM: every 1.2 s.
    cuts, widen, intro, spacing = beats.song_cuts(usable, 300, "every_2")
    assert spacing == 1.2 and cuts == [36, 72, 108, 144, 180, 216, 252, 288] and intro == 0
    noise = rhythm([], tempo=150.0, strength=0.1)  # No usable tempo: the 1 s default.
    cuts, _, _, spacing = beats.song_cuts(noise, 300, "strong")
    assert spacing == beats.DEFAULT_SPACING and cuts == [30 * k for k in range(1, 10)]
    fast = rhythm([], tempo=200.0, strength=0.5)  # 0.3 s for 120 s: widened to stay within 60.
    cuts, widen, _, spacing = beats.song_cuts(fast, 3600, "every_1")
    assert spacing == 0.3 and widen == 8 and len(cuts) < beats.MAX_SLOTS


def test_beat_features_find_the_accented_kick_and_the_loud_half():
    np = pytest.importorskip("numpy")
    sr, period = beats.SR, 0.5
    t = np.arange(int(16 * sr)) / sr
    phase = np.mod(t, period)
    kick = np.sin(2 * np.pi * 60 * t) * np.exp(-phase * 30) * (phase < 0.15)
    bar = np.where(np.mod(np.floor(t / period), 4) == 0, 1.0, 0.3)  # Every 4th kick louder.
    level = np.where(t < 8, 0.2, 1.0)  # Quiet first half.
    samples = (kick * bar * level).astype(np.float32)
    times = [round(period * k, 4) for k in range(1, 32)]
    accent, energy = beats.beat_features(np, samples, times)
    assert len(accent) == len(energy) == 31
    strong = beats.downbeats(times, accent)
    assert all(abs(b / 2 - round(b / 2)) < 1e-6 for b in strong)  # Beats at 2, 4, 6 ... s.
    assert np.mean(energy[20:]) > np.mean(energy[:10]) + 6


def test_replacing_a_song_keeps_the_old_one_until_the_new_one_is_valid(local, monkeypatch):
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid = song_project(client)["id"]
    first = upload(client, pid, song_file(directory / "first.wav", seconds=3)).json()["song"]
    folder = directory / "projects" / pid

    def files():
        return sorted(p.name for p in folder.glob("song-*"))

    kept = files()
    assert len(kept) == 1
    fake = directory / "broken.mp3"
    fake.write_bytes(b"not audio at all")
    long = song_file(directory / "long.wav", seconds=601)  # Over the 10-minute limit.
    for bad, kind in ((fake, "audio/mpeg"), (long, "audio/wav")):
        failed = upload(client, pid, bad, content_type=kind)
        assert failed.status_code in {415, 422}
        assert "video" not in failed.json()["error"]["message"].lower()
        assert client.get(f"/api/projects/{pid}/song").json() == {"status": "ready", "song": first}
        assert files() == kept
    second = upload(
        client, pid, song_file(directory / "second.mp3", seconds=4), content_type="audio/mpeg"
    )
    assert second.status_code == 200, second.text
    song = second.json()["song"]
    assert song["filename"] == "second.mp3" and song["sha256"] != first["sha256"]
    assert len(files()) == 1 and files() != kept  # The old file is gone once the new one is in.
    assert not list((directory / "project-staging").glob("song-*"))


def noise_file(path, seconds=8):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg required for generated-media integration")
    subprocess.run(
        [ffmpeg, "-v", "error", "-f", "lavfi", "-i", f"anoisesrc=d={seconds}:a=0.2:seed=7"]
        + ["-c:a", "pcm_s16le", str(path)],
        check=True,
    )
    return path


def ready_song(client, directory, path):
    pid = song_project(client)["id"]
    assert upload(client, pid, path).status_code == 200
    assert client.post(f"/api/projects/{pid}/song/rhythm").status_code == 202
    rhythm = wait(client, f"/api/projects/{pid}/song/rhythm")
    assert rhythm["status"] == "ready", rhythm
    return pid, rhythm["blueprint"]


def regenerate(client, pid, **body):
    current = client.get(f"/api/projects/{pid}/sequence").json()
    revision = current["sequence"]["revision"] if current["sequence"] else 0
    return client.post(
        f"/api/projects/{pid}/sequence/generate",
        json={"expected_revision": revision, "replace": True, **body},
    )


def test_cutting_styles_through_the_api_are_kept_per_project(local, monkeypatch):
    pytest.importorskip("numpy")
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid, blueprint = ready_song(client, directory, song_file(directory / "song.wav"))
    count = len(blueprint["rhythm"]["beats"])
    assert len(blueprint["features"]["accent"]) == len(blueprint["features"]["energy"]) == count

    def cuts(response):
        assert response.status_code == 200, response.text
        sequence = response.json()["sequence"]
        return [s["output_start_frame"] for s in sequence["slots"][1:]], sequence["music"]

    four, music = cuts(regenerate(client, pid, style="every_4", min_shot_frames=10))
    assert music["every_beats"] == 4 and music["min_shot_frames"] == 10
    assert all(abs(b - a - 60) <= 1 for a, b in zip(four, four[1:])), four
    again, music = cuts(regenerate(client, pid))  # Omitted: the project's style is kept.
    assert again == four and music["style"] == "every_4" and music["min_shot_frames"] == 10
    one, _ = cuts(regenerate(client, pid, style="every_1"))
    assert len(one) > 3 * len(four)
    strong, music = cuts(regenerate(client, pid, style="strong"))
    assert music["style"] == "strong" and music["every_beats"] is None
    assert all(abs(b - a - 60) <= 1 for a, b in zip(strong, strong[1:])), strong
    energy, music = cuts(regenerate(client, pid, style="energy"))
    assert music["style"] == "energy" and energy

    reference = create(client)["id"]
    refused = client.post(
        f"/api/projects/{reference}/sequence/generate",
        json={"expected_revision": 0, "style": "every_1"},
    )
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "reference_project"


def test_beats_found_before_cutting_styles_are_found_again_for_strong_and_energy(
    local, monkeypatch
):
    pytest.importorskip("numpy")
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid, _ = ready_song(client, directory, song_file(directory / "song.wav", seconds=6))
    with projects.database() as db:  # As PR1 saved it: no features.
        saved = json.loads(db.execute("SELECT blueprint FROM song_operations").fetchone()[0])
        del saved["features"]
        db.execute("UPDATE song_operations SET blueprint=?", (json.dumps(saved),))
    assert regenerate(client, pid).status_code == 200  # Every 2 beats still works.
    outdated = regenerate(client, pid, style="strong")
    assert outdated.status_code == 409 and outdated.json()["error"]["code"] == "rhythm_outdated"
    assert client.post(f"/api/projects/{pid}/song/rhythm").status_code == 202
    rhythm = wait(client, f"/api/projects/{pid}/song/rhythm")
    assert rhythm["status"] == "ready" and rhythm["blueprint"]["features"]
    assert regenerate(client, pid, style="strong").status_code == 200


def test_a_song_without_a_clear_beat_cuts_on_a_labelled_fixed_grid(local, monkeypatch):
    pytest.importorskip("numpy")
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid, blueprint = ready_song(client, directory, noise_file(directory / "noise.wav"))
    assert blueprint["rhythm"]["clear"] is False and blueprint["rhythm"]["beats"] == []
    response = regenerate(client, pid)
    assert response.status_code == 200, response.text  # Was 409 song_beats_unclear.
    sequence = response.json()["sequence"]
    spacing = sequence["music"]["fallback_seconds"]
    assert spacing and sequence["music"]["clear_beats"] is False
    frames = round(spacing * 30)
    cuts = [s["output_start_frame"] for s in sequence["slots"][1:]]
    assert cuts and all(abs(b - a - frames) <= 1 for a, b in zip(cuts, cuts[1:])), cuts

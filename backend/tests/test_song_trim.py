import json
import shutil
import subprocess

import pytest

import clips
import transcription as trans
import video_render as render
from tests.test_color_analysis import generated
from tests.test_color_analysis import local as local  # noqa: F401
from tests.test_songs import REAL_PROBE, song_file, song_project, upload, wait


def setup_song(client, directory, monkeypatch, seconds=20):
    pytest.importorskip("numpy")
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid = song_project(client)["id"]
    song = upload(client, pid, song_file(directory / "song.wav", seconds=seconds))
    assert song.status_code == 200, song.text
    return pid, song.json()["song"]


def trim(client, pid, song, start, end):
    return client.post(
        f"/api/projects/{pid}/song/trim",
        json={"expected_sha256": song["sha256"], "start_seconds": start, "end_seconds": end},
    )


def first_click_seconds(path):
    """When the output's audio first gets loud: the first click it plays."""
    raw = subprocess.run(
        [shutil.which("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:a:0"]
        + ["-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
        check=True,
        capture_output=True,
    ).stdout
    samples = [int.from_bytes(raw[i : i + 2], "little", signed=True) for i in range(0, 32000, 2)]
    return next(i for i, value in enumerate(samples) if abs(value) > 8000) / 8000


def test_trim_is_checked_against_the_song(local, monkeypatch):
    client, directory, _ = local
    pid, song = setup_song(client, directory, monkeypatch)
    for start, end in ((5, 30), (5, 5.5), (5, None), (-1, 4)):
        response = trim(client, pid, song, start, end)
        assert response.status_code == 422, (start, end, response.text)
    stale = client.post(
        f"/api/projects/{pid}/song/trim",
        json={"expected_sha256": "0" * 64, "start_seconds": 1, "end_seconds": 5},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "song_changed"
    saved = trim(client, pid, song, 6.25, 16.25).json()["song"]
    assert (saved["trim_start_seconds"], saved["trim_end_seconds"]) == (6.25, 16.25)
    reset = trim(client, pid, song, None, None).json()["song"]
    assert reset["trim_start_seconds"] is None and reset["trim_end_seconds"] is None
    audio = client.get(f"/api/projects/{pid}/song/audio")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"
    assert audio.content[:4] == b"RIFF" and len(audio.content) == song["size_bytes"]
    empty = song_project(client)["id"]
    assert client.get(f"/api/projects/{empty}/song/audio").status_code == 404


def test_a_10_s_window_mid_song_sets_beats_cuts_subtitles_and_audio(local, monkeypatch):
    """Clicks every 0.5 s from 0 s; a window from 6.25 s puts them at 0.25 s + 0.5 k inside it."""
    client, directory, _ = local
    pid, song = setup_song(client, directory, monkeypatch)
    base = f"/api/projects/{pid}"
    for index, colors in enumerate((((200, 0, 0),) * 3, ((0, 0, 200),) * 3)):
        clip = directory / f"clip{index}.mp4"
        generated(clip, colors)
        assert upload(client, pid, clip, "clips", "video/mp4").status_code == 200
    assert client.post(f"{base}/song/rhythm").status_code == 202
    assert wait(client, f"{base}/song/rhythm")["status"] == "ready"
    assert trim(client, pid, song, 6.25, 16.25).status_code == 200

    # The beats found for the whole song no longer fit: they are found again for the window.
    stale = client.get(f"{base}/song/rhythm").json()
    assert (stale["status"], stale["failure_code"]) == ("failed", "trim_changed")
    assert stale["message"] == "The part of the song changed. Find the beats again."
    assert client.post(f"{base}/song/rhythm").status_code == 202
    rhythm = wait(client, f"{base}/song/rhythm")["blueprint"]
    assert rhythm["analyzed_seconds"] == pytest.approx(10, abs=0.05)
    assert rhythm["source"] == {
        "media_sha256": song["sha256"],
        "start_seconds": 6.25,
        "end_seconds": 16.25,
    }
    assert all(0 <= t <= 10 for t in rhythm["rhythm"]["beats"])
    assert all(
        abs((t - 0.25) / 0.5 - round((t - 0.25) / 0.5)) < 0.1 for t in rhythm["rhythm"]["beats"]
    )

    made = client.post(f"{base}/sequence/generate", json={"expected_revision": 0}).json()
    assert made["status"] == "ready", made
    sequence = made["sequence"]
    assert sequence["output_frames"] == 300  # The window's 10 s, not the song's 20 s.
    cuts = [slot["output_start_frame"] for slot in sequence["slots"][1:]]
    assert cuts and all(abs((c - 7.5) / 15 - round((c - 7.5) / 15)) * 15 <= 1 for c in cuts), cuts

    audio = client.post(f"{base}/audio", json={"expected_revision": 0, "mode": "song"})
    assert audio.status_code == 200, audio.text
    assert audio.json()["settings"]["song"] == rhythm["source"]

    calls = []

    def transcribe(path, duration, language, directory, stop, deadline, *, audio_only, offset):
        calls.append((duration, audio_only, offset))
        cue = trans.captions.Cue(start=0.25, end=2.0, text="Hello there.")
        return [cue], language, {"fixture": "mock"}, [(0.25, 2.0, "Hello")], [(0.25, 2.0)]

    monkeypatch.setattr(trans.adapter, "transcribe", transcribe)
    monkeypatch.setattr(trans.adapter, "model_ready", lambda: True)
    assert client.post(f"{base}/transcription", json={"language": "en"}).status_code == 202
    read = wait(client, f"{base}/transcription")
    assert calls == [(10.0, True, 6.25)]  # Read from the trim start, for the window's length.
    assert read["proposal"]["duration_seconds"] == 10.0
    assert read["proposal"]["song"] == rhythm["source"]

    start = client.post(
        f"{base}/render",
        json={
            "expected_revision": 0,
            "expected_audio_revision": audio.json()["settings"]["revision"],
            "expected_sequence_revision": sequence["revision"],
        },
    )
    assert start.status_code == 202, start.text
    done = wait(client, f"{base}/render")
    assert done["status"] == "ready", done
    assert done["output"]["duration_seconds"] == pytest.approx(10, abs=0.05)
    target = render.destination(pid, done["output"]["output_id"])
    # The song's 6.25 s plays first: its next click is 0.25 s in, where untrimmed it is at 0 s.
    assert first_click_seconds(target) == pytest.approx(0.25, abs=0.02)

    # Changing the trim again marks the lyrics, slots and audio stale until rebuilt.
    assert trim(client, pid, song, 2, 12).status_code == 200
    stale = client.get(f"{base}/transcription").json()
    assert stale["stale"] is True and "trim" in stale["message"]
    assert client.get(f"{base}/sequence").json()["status"] == "stale"
    assert client.get(f"{base}/audio").json()["status"] == "stale"
    assert json.dumps(client.get(f"{base}/render").json()["outdated"]) == "true"


def test_a_trim_finds_its_beats_hearing_the_song_around_it(local, monkeypatch):
    """A 10 s excerpt alone can fall under the detector's clarity (fk90's 5-15 s scored 0.49), so a
    trim is analysed with up to 10 s of song either side and keeps only the beats inside it."""
    import beats

    client, directory, _ = local
    pid, song = setup_song(client, directory, monkeypatch, seconds=30)
    heard, analyze = [], beats.analyze

    def spy(np, samples):
        heard.append(len(samples) / beats.SR)
        return analyze(np, samples)

    monkeypatch.setattr(beats, "analyze", spy)
    base = f"/api/projects/{pid}"
    assert trim(client, pid, song, 6.25, 16.25).status_code == 200
    assert client.post(f"{base}/song/rhythm").status_code == 202
    rhythm = wait(client, f"{base}/song/rhythm")["blueprint"]
    assert heard == [pytest.approx(26.25, abs=0.05)]  # 6.25 s before (all there is) + 10 s after.
    assert rhythm["analyzed_seconds"] == pytest.approx(10, abs=0.05)
    found = rhythm["rhythm"]["beats"]
    assert len(found) == 20 and all(0 <= t < 10 for t in found)
    assert found[0] == pytest.approx(0.25, abs=0.04)
    assert len(rhythm["features"]["accent"]) == len(rhythm["features"]["energy"]) == 20

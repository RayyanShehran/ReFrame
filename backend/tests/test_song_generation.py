import json
import shutil
import subprocess

import pytest

import captions
import clips
import transcribe_local
import transcription as trans
import video_render as render
from tests.test_color_analysis import generated
from tests.test_color_analysis import local as local  # noqa: F401
from tests.test_generation import wait
from tests.test_songs import REAL_PROBE, song_file, song_project, upload


def song_with_clips(client, directory, monkeypatch):
    pytest.importorskip("numpy")
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid = song_project(client)["id"]
    assert upload(client, pid, song_file(directory / "song.wav", seconds=6)).status_code == 200
    for index, colors in enumerate((((200, 0, 0),) * 3, ((0, 0, 200),) * 3)):
        clip = directory / f"clip{index}.mp4"
        generated(clip, colors)
        assert upload(client, pid, clip, "clips", "video/mp4").status_code == 200
    return pid


def size(path):
    stream = json.loads(
        subprocess.run(
            [shutil.which("ffprobe"), "-v", "error", "-select_streams", "v:0"]
            + ["-show_entries", "stream=width,height", "-of", "json", str(path)],
            check=True,
            capture_output=True,
        ).stdout
    )["streams"][0]
    return stream["width"], stream["height"]


def test_one_click_generate_cuts_a_song_to_its_beats_in_9_16_without_a_lyrics_model(
    local, monkeypatch
):
    client, directory, _ = local
    monkeypatch.setattr(transcribe_local, "model_ready", lambda: False)
    pid = song_with_clips(client, directory, monkeypatch)
    url = f"/api/projects/{pid}/generation"
    start = client.post(url, json={"captions": "output_audio"})
    assert start.status_code == 202, start.text
    assert start.json()["stage"] == "Finding the beats"
    done = wait(client, url, timeout=180)
    assert done["status"] == "ready", done
    assert any(
        "not set up" in note and "transcribe_local.py setup" in note for note in done["notices"]
    )
    sequence = client.get(f"/api/projects/{pid}/sequence").json()["sequence"]
    assert sequence["music"]["style"] == "every_2" and sequence["output_frames"] == 180
    assert len(sequence["slots"]) > 3 and all(slot["clip_id"] for slot in sequence["slots"])
    output = client.get(f"/api/projects/{pid}/render").json()["output"]
    assert output["output_id"] == done["output_id"] and output["has_audio"]
    assert output["duration_seconds"] == pytest.approx(6, abs=0.05)
    assert size(render.destination(pid, output["output_id"])) == (720, 1280)
    assert client.get(f"/api/projects/{pid}/captions").json()["track"]["enabled"] is False


def test_one_click_generate_reads_the_lyrics_into_subtitles_when_the_model_is_set_up(
    local, monkeypatch
):
    client, directory, _ = local
    monkeypatch.setattr(trans.adapter, "model_ready", lambda: True)
    monkeypatch.setattr(transcribe_local, "model_ready", lambda: True)

    def transcribe(path, duration, language, directory, stop, deadline, *, audio_only, offset):
        assert audio_only and offset == 0.0 and duration == 6.0
        cue = captions.Cue(start=1.0, end=2.5, text="Hello darkness.")
        return [cue], "en", {"fixture": "mock"}, [(1.0, 1.5, "Hello"), (1.6, 2.5, "darkness.")], []

    monkeypatch.setattr(trans.adapter, "transcribe", transcribe)
    pid = song_with_clips(client, directory, monkeypatch)
    url = f"/api/projects/{pid}/generation"
    assert client.post(url, json={"captions": "output_audio"}).status_code == 202
    done = wait(client, url, timeout=180)
    assert done["status"] == "ready", done
    assert any("Subtitles: 1 line read from the song." in note for note in done["notices"])
    track = client.get(f"/api/projects/{pid}/captions").json()["track"]
    assert track["enabled"] and track["provenance"] == "automatic_transcription"
    assert [(c["start"], c["end"], c["text"]) for c in track["cues"]] == [
        (1.0, 2.5, "Hello darkness.")
    ]
    output = client.get(f"/api/projects/{pid}/render").json()["output"]
    assert output["spec"]["captions"]["enabled"] is True
    # Generating again with no edits reuses the reading and needs no replacement confirmation.
    again = client.post(
        url, json={"expected_revision": done["revision"], "captions": "output_audio"}
    )
    assert again.status_code == 202, again.text
    again = wait(client, url, timeout=180)
    assert again["status"] == "ready"

    # A trimmed part with no lyrics: the old subtitles sat on the old slots, so they are turned off
    # (keeping their style) instead of blocking the render as stale captions.
    def instrumental(path, duration, language, directory, stop, deadline, *, audio_only, offset):
        assert audio_only and (offset, duration) == (1.0, 4.0)
        return [], "en", {"fixture": "mock"}, [], []

    monkeypatch.setattr(trans.adapter, "transcribe", instrumental)
    sha = client.get(f"/api/projects/{pid}/song").json()["song"]["sha256"]
    trim = {"expected_sha256": sha, "start_seconds": 1, "end_seconds": 5}
    assert client.post(f"/api/projects/{pid}/song/trim", json=trim).status_code == 200
    body = {"expected_revision": again["revision"], "captions": "output_audio"}
    assert client.post(url, json={**body, "replace_customized": True}).status_code == 202
    done = wait(client, url, timeout=180)
    assert done["status"] == "ready", done
    assert any("No lyrics were heard" in note for note in done["notices"])
    after = client.get(f"/api/projects/{pid}/captions").json()["track"]
    assert after["enabled"] is False and after["style"] == track["style"]
    output = client.get(f"/api/projects/{pid}/render").json()["output"]
    assert output["output_id"] == done["output_id"]
    assert output["duration_seconds"] == pytest.approx(4, abs=0.05)


def test_generate_on_a_song_project_without_a_song_says_what_to_add(local):
    client, _, _ = local
    pid = song_project(client)["id"]
    response = client.post(f"/api/projects/{pid}/generation", json={})
    assert response.status_code == 409
    assert response.json()["error"]["message"] == "Add your song before generating."


def test_a_song_edit_previews_a_framed_still_of_a_slot(local, monkeypatch):
    client, directory, _ = local
    monkeypatch.setattr(transcribe_local, "model_ready", lambda: False)
    pid = song_with_clips(client, directory, monkeypatch)
    url = f"/api/projects/{pid}/generation"
    assert client.post(url, json={"captions": "off"}).status_code == 202
    assert wait(client, url, timeout=180)["status"] == "ready"
    sequence = client.get(f"/api/projects/{pid}/sequence").json()["sequence"]
    slot = sequence["slots"][1]
    framing = client.get(f"/api/projects/{pid}/framing").json()["settings"]
    assert (framing["format"], framing["fit"]) == ("portrait", "fill")
    preview = client.post(
        f"/api/projects/{pid}/frame-preview",
        json={
            "expected_recipe_revision": 0,
            "expected_framing_revision": framing["revision"],
            "expected_grading_revision": 0,
            "timestamp_seconds": slot["source_start_frame"] / 30,
            "slot_id": slot["id"],
            "expected_sequence_revision": sequence["revision"],
        },
    )
    assert preview.status_code == 200, preview.text
    image = preview.json()["edited"]
    assert image["width"] * 16 == image["height"] * 9  # A 9:16 still of the song edit.

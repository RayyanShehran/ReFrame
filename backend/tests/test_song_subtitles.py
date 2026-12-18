import pytest

import captions
import clips
import transcription as trans
from tests.test_color_analysis import generated
from tests.test_color_analysis import local as local  # noqa: F401
from tests.test_songs import REAL_PROBE, song_file, song_project, upload, wait

WORDS = [(1.0, 1.4, "Hello"), (1.5, 2.0, "darkness,"), (2.1, 2.6, "my"), (2.7, 3.2, "friend.")]


def fake_model(monkeypatch, words=WORDS, speech=((0.8, 3.5),)):
    calls = []

    def transcribe(
        path, duration, language, directory, stop, deadline, *, audio_only=False, offset=0.0
    ):
        calls.append((path.name, duration, language, audio_only, offset))
        cues = [captions.Cue(start=words[0][0], end=words[-1][1], text="Hello darkness my friend.")]
        return cues if words else [], language, {"fixture": "mock"}, list(words), list(speech)

    monkeypatch.setattr(trans.adapter, "transcribe", transcribe)
    return calls


def read_song(client, pid, **body):
    response = client.post(f"/api/projects/{pid}/transcription", json={"language": "auto", **body})
    assert response.status_code == 202, response.text
    return wait(client, f"/api/projects/{pid}/transcription")


def song_with_slots(client, directory, monkeypatch):
    pytest.importorskip("numpy")
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid = song_project(client)["id"]
    assert upload(client, pid, song_file(directory / "song.wav", seconds=6)).status_code == 200
    return pid


def test_a_song_project_reads_lyrics_from_the_song_itself_and_reuses_them(local, monkeypatch):
    client, directory, _ = local
    calls = fake_model(monkeypatch)
    pid = song_with_slots(client, directory, monkeypatch)
    result = read_song(client, pid)  # No render needed: the song is transcribed.
    assert result["status"] == "ready", result
    proposal = result["proposal"]
    assert calls == [(calls[0][0], 6.0, "auto", True, 0.0)] and calls[0][0].startswith("song-")
    assert proposal["song"]["media_sha256"] and proposal["duration_seconds"] == 6.0
    assert proposal["binding"] is None and proposal["output_id"] is None
    assert [w["word"] for w in proposal["words"]] == ["Hello", "darkness,", "my", "friend."]
    assert proposal["alignment"] == "heard" and proposal["cues"] == proposal["heard"]
    again = client.post(f"/api/projects/{pid}/transcription", json={"language": "auto"})
    assert again.status_code == 202 and again.json()["operation_id"] == result["operation_id"]
    assert len(calls) == 1  # Same song, model and language: the saved reading is reused.
    stale = client.post(f"/api/projects/{pid}/transcription", json={"language": "en"})
    assert stale.status_code == 409  # Another language needs an explicit replace.
    read_song(client, pid, language="en", replace=True)
    assert len(calls) == 2


def test_pasted_lyrics_are_retimed_to_the_heard_words_and_can_be_cleared(local, monkeypatch):
    client, directory, _ = local
    fake_model(monkeypatch)
    pid = song_with_slots(client, directory, monkeypatch)
    operation = read_song(client, pid)["operation_id"]
    url = f"/api/projects/{pid}/transcription/lyrics"
    response = client.post(
        url, json={"operation_id": operation, "lyrics": "Hello darkness\nmy old friend"}
    )
    assert response.status_code == 200, response.text
    proposal = response.json()["proposal"]
    assert proposal["alignment"] == "lyrics" and proposal["lyrics"]
    assert [c["text"] for c in proposal["cues"]] == ["Hello darkness", "my old friend"]
    assert [(c["start"], c["end"]) for c in proposal["cues"]] == [(1.0, 2.0), (2.1, 3.2)]
    assert (proposal["matched_words"], proposal["lyric_words"]) == (4, 5)
    spread = client.post(url, json={"operation_id": operation, "lyrics": "la la la\nna na na"})
    proposal = spread.json()["proposal"]
    assert proposal["alignment"] == "spread" and proposal["cues"][0]["start"] == 0.8
    cleared = client.post(url, json={"operation_id": operation, "lyrics": " "}).json()["proposal"]
    assert cleared["alignment"] == "heard" and cleared["cues"] == cleared["heard"]
    assert "lyrics" not in cleared
    too_long = "\n".join(f"line {n}" for n in range(201))
    refused = client.post(url, json={"operation_id": operation, "lyrics": too_long})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "lyrics_too_long"


def test_song_subtitles_apply_to_the_current_slots_and_save_as_captions(local, monkeypatch):
    client, directory, _ = local
    fake_model(monkeypatch)
    pid = song_with_slots(client, directory, monkeypatch)
    operation = read_song(client, pid)["operation_id"]
    cues = [{"start": 1.0, "end": 3.2, "text": "Hello darkness my friend."}]
    body = {"operation_id": operation, "expected_caption_revision": 0, "cues": cues}
    before = client.post(f"/api/projects/{pid}/transcription/apply", json=body)
    assert before.status_code == 409 and before.json()["error"]["code"] == "footage_not_ready"
    for index, colors in enumerate((((200, 0, 0),) * 3, ((0, 0, 200),) * 3)):
        clip = directory / f"clip{index}.mp4"
        generated(clip, colors)
        assert upload(client, pid, clip, "clips", "video/mp4").status_code == 200
    assert client.post(f"/api/projects/{pid}/song/rhythm").status_code == 202
    assert wait(client, f"/api/projects/{pid}/song/rhythm")["status"] == "ready"
    sequence = client.post(f"/api/projects/{pid}/sequence/generate", json={"expected_revision": 0})
    assert sequence.json()["status"] == "ready", sequence.text
    applied = client.post(f"/api/projects/{pid}/transcription/apply", json=body)
    assert applied.status_code == 200, applied.text
    timeline = applied.json()["timeline"]
    assert timeline["mode"] == "sequence" and timeline["duration_seconds"] == 6.0
    saved = client.post(
        f"/api/projects/{pid}/captions",
        json={
            "expected_revision": 0,
            "enabled": True,
            "cues": cues,
            "provenance": "automatic_transcription",
            "automatic_proposal_id": operation,
            "mode": "sequence",
            "expected_sequence_revision": timeline["sequence_revision"],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["track"]["cues"] == cues


def test_a_replaced_song_makes_its_lyrics_stale(local, monkeypatch):
    client, directory, _ = local
    fake_model(monkeypatch)
    pid = song_with_slots(client, directory, monkeypatch)
    read_song(client, pid)
    other = song_file(directory / "other.wav", seconds=4, period=0.4)
    assert upload(client, pid, other).status_code == 200
    current = client.get(f"/api/projects/{pid}/transcription").json()
    assert current["stale"] is True and "song changed" in current["message"]


def test_a_missing_model_fails_with_the_setup_command_not_a_server_error(local, monkeypatch):
    client, directory, _ = local
    monkeypatch.setattr(trans.adapter, "model_ready", lambda: False)
    pid = song_with_slots(client, directory, monkeypatch)
    result = read_song(client, pid)
    assert result["status"] == "failed" and result["failure_code"] == "model_unavailable"
    assert "transcribe_local.py setup" in result["message"]


def test_render_proposals_serialize_without_song_fields():
    keys = set(trans.Proposal.model_fields) - set(trans.SONG_FIELDS)
    proposal = trans.Proposal.model_construct(**dict.fromkeys(keys))
    assert set(proposal.model_dump()) == keys

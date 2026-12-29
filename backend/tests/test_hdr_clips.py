"""Clips whose colors ReFrame cannot use: kept and flagged at upload, named by Generate."""

import asyncio
import copy
import json

import pytest

import clip_library
import clips
import projects
from tests.test_clips import MP4
from tests.test_color_formats import BT601, BT709, video
from tests.test_generation import wait
from tests.test_projects import REAL_PROBE, create
from tests.test_songs import song_file, song_project, upload
from tests.test_video_render import local as local  # noqa: F401

HLG = ("bt2020nc", "arib-std-b67", "bt2020")
P3 = ("bt709", "bt709", "smpte432")


def details(**stream):
    data = copy.deepcopy(MP4)
    data["streams"][0].update(stream)
    return clips.parse_probe(json.dumps(data).encode(), ".mp4", "beach.mp4", 11)


def tags(space, transfer, primaries):
    return {"color_space": space, "color_transfer": transfer, "color_primaries": primaries}


@pytest.mark.parametrize(
    "stream,problem",
    [
        (tags(*HLG), "hdr"),
        (tags("bt2020nc", "smpte2084", "bt2020"), "hdr"),
        ({"side_data_list": [{"side_data_type": "DOVI configuration record"}]}, "hdr"),
        (tags(*P3), "other"),
        (tags("bt2020nc", "bt2020-10", "bt2020"), "other"),
        (tags("smpte170m", "smpte170m", "smpte170m"), "other"),
    ],
)
def test_an_upload_names_the_color_problem(stream, problem):
    assert details(**stream).model_dump()["color_problem"] == problem


@pytest.mark.parametrize(
    "stream",
    [{}, tags(*BT709)]
    + [tags(*name) | {"color_range": "tv", "pix_fmt": "yuv420p"} for name in BT601],
)
def test_a_usable_clip_is_saved_as_before(stream):
    assert "color_problem" not in details(**stream).model_dump()
    assert "color_problem" not in details(**stream).model_dump_json()


def test_real_hdr_clip_is_kept_and_flagged_and_the_others_are_added_too(local, monkeypatch):
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid = create(client)["id"]
    url = f"/api/projects/{pid}/clips"
    for name, labels in (("first", BT709), ("beach", HLG), ("last", None)):
        path = video(directory / f"{name}.mp4", labels)
        added = upload(client, pid, path, "clips", "video/mp4")
        assert added.status_code == 200, added.text
    saved = client.get(url).json()["clips"]
    assert [(clip["name"], clip["metadata"].get("color_problem")) for clip in saved] == [
        ("first.mp4", None),
        ("beach.mp4", "hdr"),
        ("last.mp4", None),
    ]


def older(pid):
    """Saved before clips carried a color problem."""
    with projects.database() as db:
        for table in ("clips", "footage_clips"):
            for row in db.execute(f"SELECT filename,metadata FROM {table}").fetchall():
                metadata = json.loads(row["metadata"])
                metadata.pop("color_problem", None)
                db.execute(
                    f"UPDATE {table} SET metadata=? WHERE filename=?",
                    (json.dumps(metadata), row["filename"]),
                )
    assert not any(
        "color_problem" in clip.metadata.model_dump() for clip in clip_library.read(pid).clips
    )


def failed_generation(client, pid, **options):
    url = f"/api/projects/{pid}/generation"
    started = client.post(url, json=options)
    assert started.status_code == 202, started.text
    done = wait(client, url)
    assert done["status"] == "failed" and done["failure_code"] == "unsupported_color", done
    assert done["stage"] == "Choosing your clips"
    return done["message"]


def test_generate_names_every_saved_clip_it_cannot_use_and_keeps_them(local, monkeypatch):
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid = create(client)["id"]
    for name, labels in (("first", BT709), ("beach", HLG), ("sunset", HLG), ("lake", P3)):
        path = video(directory / f"{name}.mp4", labels)
        assert upload(client, pid, path, "clips", "video/mp4").status_code == 200
    older(pid)
    before = clip_library.read(pid)
    # Before the reference is fetched, so nobody waits for a download that cannot help.
    message = failed_generation(client, pid, captions="off")
    assert "“beach.mp4” and “sunset.mp4” are HDR" in message
    assert "“lake.mp4” has wide color" in message and "first.mp4" not in message
    assert "Remove or replace them in Customize, under Media." in message and "SDR" in message
    assert client.get(f"/api/projects/{pid}/reference-media").json()["status"] == "idle"
    assert clip_library.read(pid) == before
    assert all(clip.available for clip in before.clips)


def test_generate_on_a_song_names_the_hdr_clip_too(local, monkeypatch):
    client, directory, _ = local
    monkeypatch.setattr(clips, "probe_file", REAL_PROBE)
    pid = song_project(client)["id"]
    song = song_file(directory / "song.wav", seconds=6)
    assert upload(client, pid, song).status_code == 200
    for name, labels in (("first", BT709), ("beach", HLG)):
        path = video(directory / f"{name}.mp4", labels)
        assert upload(client, pid, path, "clips", "video/mp4").status_code == 200
    message = failed_generation(client, pid, captions="off")
    assert "“beach.mp4” is HDR" in message and "Remove or replace it" in message


def test_an_unreadable_clip_does_not_get_the_color_message(local):
    import generation

    client, _, _ = local
    pid = create(client)["id"]
    files = {"file": ("clip.mp4", b"video", "video/mp4")}
    assert client.post(f"/api/projects/{pid}/clips", files=files).status_code == 200
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(clips, "probe_file", REAL_PROBE)
        assert asyncio.run(generation.color_problems(pid)) is None


def test_a_missing_clip_is_left_to_the_step_that_needs_it(local):
    import generation

    client, _, _ = local
    pid = create(client)["id"]
    files = {"file": ("clip.mp4", b"video", "video/mp4")}
    assert client.post(f"/api/projects/{pid}/clips", files=files).status_code == 200
    projects.media_path(pid, clip_library.records(pid)[0]["filename"]).unlink()
    assert asyncio.run(generation.color_problems(pid)) is None

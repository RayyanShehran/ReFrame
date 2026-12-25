"""BT.601 videos, as some TikToks are: read in their real colors, everything else as before."""

import base64
import json
import shutil
import subprocess
import threading
import time

import pytest

import camera_motion
import candidate_analysis as candidates
import clip_library
import color_analysis as color
import grading
import pacing_analysis as pacing
import projects
import reference_engine as engine
import video_render as render
from tests.test_color_analysis import finish
from tests.test_edit_plan import seed_pacing
from tests.test_pacing_analysis import source_for
from tests.test_projects import create
from tests.test_video_render import local as local  # noqa: F401
from tests.test_video_render import prepared, run, selected

# Matrix, transfer and primaries, as FFprobe names them.
BT709 = ("bt709", "bt709", "bt709")
BT601 = [("bt470bg", "smpte170m", "bt470bg"), ("smpte170m", "smpte170m", "bt470bg")]
PATCHES = [
    (200, 30, 30),
    (30, 180, 40),
    (40, 50, 200),
    (200, 160, 30),
    (128, 128, 128),
    (220, 180, 150),
    (20, 20, 20),
    (235, 235, 235),
]
SIZE = 64
WIDTH = SIZE * len(PATCHES)
RED_BLUE_WEIGHTS = {"bt601": (0.299, 0.114), "bt709": (0.2126, 0.0722)}


def yuv(rgb, matrix):
    """Limited-range Y, Cb, Cr by the standard's formula, so FFmpeg does not check itself."""
    kr, kb = RED_BLUE_WEIGHTS[matrix]
    r, g, b = rgb
    y = kr * r + (1 - kr - kb) * g + kb * b
    return (
        16 + 219 * y / 255,
        128 + 112 * (b - y) / (1 - kb) / 255,
        128 + 112 * (r - y) / (1 - kr) / 255,
    )


def bt709_rgb(values):
    kr, kb = RED_BLUE_WEIGHTS["bt709"]
    y = (values[0] - 16) * 255 / 219
    b = y + (values[1] - 128) * 255 / 112 * (1 - kb)
    r = y + (values[2] - 128) * 255 / 112 * (1 - kr)
    return r, (y - kr * r - kb * b) / (1 - kr - kb), b


def video(path, tags, shots=(PATCHES,), seconds=1):
    """`seconds` of each shot, its colors side by side; `tags` None leaves them out."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg required for generated-media integration")
    matrix = "bt601" if tags in BT601 else "bt709"
    raw = b""
    for colors in shots:
        planes = list(zip(*(map(round, yuv(rgb, matrix)) for rgb in colors)))
        raw += b"".join(
            b"".join(bytes([value]) * (WIDTH // len(colors) // part) for value in plane)
            * (SIZE // part)
            for plane, part in zip(planes, (1, 2, 2))
        ) * (30 * seconds)
    labels = []
    if tags:
        space, transfer, primaries = tags
        labels = ["-vf", f"setparams=range=limited:colorspace={space}:color_trc={transfer}"]
        labels[1] += f":color_primaries={primaries}"
        labels += ["-colorspace", space, "-color_trc", transfer, "-color_primaries", primaries]
        labels += ["-color_range", "tv"]
    subprocess.run(
        [ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{WIDTH}x{SIZE}"]
        + ["-r", "30", "-i", "pipe:0", *labels, "-c:v", "libx264", "-qp", "0"]
        + ["-preset", "ultrafast", str(path)],
        input=raw,
        check=True,
        capture_output=True,
        timeout=20,
    )
    return path


def stream(path):
    command = [shutil.which("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(path)]
    done = subprocess.run(command, check=True, capture_output=True, timeout=10)
    return json.loads(done.stdout)["streams"][0]


def patches(raw, width, height):
    """The color in the middle of each patch of one RGB picture."""
    middle = [
        (height // 2 * width + round((i + 0.5) * width / len(PATCHES))) * 3
        for i in range(len(PATCHES))
    ]
    return [tuple(raw[at : at + 3]) for at in middle]


def decoded(path, filters="null", at=0.5):
    """The patches of one picture as limited-range Y, Cb, Cr."""
    raw = subprocess.run(
        [shutil.which("ffmpeg"), "-v", "error", "-ss", str(at), "-i", str(path), "-vf", filters]
        + ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
        check=True,
        capture_output=True,
        timeout=20,
    ).stdout
    result = []
    for i in range(len(PATCHES)):
        x, values, start = SIZE * i + SIZE // 2, [], 0
        for part in (1, 2, 2):
            width, height = WIDTH // part, SIZE // part
            values.append(raw[start + height // 2 * width + x // part])
            start += width * height
        result.append(tuple(values))
    return result


def worst(found, expected):
    return max(abs(a - b) for one, other in zip(found, expected) for a, b in zip(one, other))


@pytest.fixture
def commands(monkeypatch):
    """The arguments and output of each tool the app ran, by its name."""
    calls, real = {}, engine.run_command

    def recorded(args, directory, name, *rest, **options):
        result = real(args, directory, name, *rest, **options)
        calls[name] = (args, result.stdout)
        return result

    monkeypatch.setattr(engine, "run_command", recorded)
    return calls


def tagged(space, transfer, primaries, color_range="tv", pix_fmt="yuv420p"):
    return {
        "color_space": space,
        "color_transfer": transfer,
        "color_primaries": primaries,
        "color_range": color_range,
        "pix_fmt": pix_fmt,
    }


@pytest.mark.parametrize("tags", BT601)
def test_the_two_bt601_formats_are_accepted(tags):
    metadata = color.inspect_colors(tagged(*tags))
    assert (metadata.color_space, metadata.color_transfer, metadata.color_primaries) == tags
    assert not metadata.warnings


@pytest.mark.parametrize(
    "refused",
    [
        tagged("bt2020nc", "arib-std-b67", "bt2020", pix_fmt="yuv420p10le"),
        tagged("bt2020nc", "smpte2084", "bt2020", pix_fmt="yuv420p10le"),
        tagged("bt2020nc", "bt2020-10", "bt2020"),
        tagged("bt709", "bt709", "smpte432"),
        tagged("bt470bg", "arib-std-b67", "bt470bg"),
        # Mixes of the two standards.
        tagged("bt709", "bt709", "bt470bg"),
        tagged("bt709", "smpte170m", "bt709"),
        tagged("bt470bg", "bt709", "bt709"),
        tagged("bt470bg", "smpte170m", "bt709"),
        tagged("smpte170m", "bt709", "bt470bg"),
        # BT.601 in forms that no measured video had.
        tagged("smpte170m", "smpte170m", "smpte170m"),
        tagged("bt470bg", "gamma28", "bt470bg"),
        tagged("bt470bg", "smpte170m", None),
        tagged("bt470bg", None, "bt470bg"),
        tagged("bt470bg", "smpte170m", "bt470bg", color_range="pc"),
        tagged("bt470bg", "smpte170m", "bt470bg", color_range=None),
        tagged("bt470bg", "smpte170m", "bt470bg", pix_fmt="yuv420p10le"),
        tagged("bt470bg", "smpte170m", "bt470bg")
        | {"side_data_list": [{"side_data_type": "Mastering display metadata"}]},
    ],
)
def test_hdr_wide_color_and_mixed_formats_stay_refused(refused):
    with pytest.raises(engine.RetrievalFailure) as error:
        color.inspect_colors(refused)
    assert error.value.code == "unsupported_color"


@pytest.mark.parametrize("tags", BT601)
def test_real_analysis_steps_read_bt601_in_its_real_colors(local, commands, tags):
    client, directory, _ = local
    path = video(directory / "bt601.mp4", tags)
    deadline = time.monotonic() + 30
    color.pipeline(source_for(path), directory / "color", threading.Event(), deadline)
    (directory / "work").mkdir()
    grading.sample(path, None, directory / "work", deadline)
    candidates.analyze(
        create(client)["id"], path, color.digest(path), directory / "work", None, deadline
    )
    for name, width, height in (
        ("color-frames", 96, 96),
        ("transfer-samples", 64, 64),
        ("candidate-decode", 64, 8),
    ):
        assert worst(patches(commands[name][1], width, height), PATCHES) <= 3, name


@pytest.mark.parametrize("tags", BT601)
def test_real_render_filter_converts_bt601_without_darkening_it(tmp_path, tags):
    path = video(tmp_path / "bt601.mp4", tags)
    filters = render.resize_filter(WIDTH, SIZE, color.inspect_colors(stream(path)))
    found = decoded(path, filters)
    assert worst(found, [yuv(rgb, "bt709") for rgb in PATCHES]) <= 1.5
    grays = [i for i, rgb in enumerate(PATCHES) if len(set(rgb)) == 1]
    assert [found[i] for i in grays] == [tuple(map(round, yuv(PATCHES[i], "bt709"))) for i in grays]


def scene_scores(path, stage, commands):
    pacing.pipeline(source_for(path), stage, threading.Event(), time.monotonic() + 30)
    lines = commands["pacing-detector"][1].decode().splitlines()
    return [float(line.split("=")[1]) for line in lines if line.startswith("lavfi.scd.mafd")]


@pytest.mark.parametrize("tags", BT601)
def test_real_cut_detection_scores_bt601_like_the_same_picture_in_bt709(tmp_path, commands, tags):
    shots = ([(200, 30, 30)], [(30, 180, 40)], [(40, 50, 200)])
    usual = video(tmp_path / "bt709.mp4", BT709, shots)
    found = scene_scores(video(tmp_path / "bt601.mp4", tags, shots), tmp_path / "a", commands)
    expected = scene_scores(usual, tmp_path / "b", commands)
    assert max(expected) > 10
    assert found == pytest.approx(expected, abs=0.6)


@pytest.mark.parametrize("tags", BT601)
def test_real_brightness_of_bt601_is_that_of_the_same_picture_in_bt709(tmp_path, tags):
    """Flashes, black, light leaks, blurs, hidden cuts and camera motion read these gray frames.

    They need no conversion: FFmpeg makes gray the same way from both kinds of video."""
    pytest.importorskip("numpy")
    found, expected = (
        camera_motion.decode(
            video(tmp_path / f"{name}.mp4", labels), tmp_path, time.monotonic() + 30
        )
        for name, labels in (("bt601", tags), ("bt709", BT709))
    )
    assert found.shape == expected.shape == (30, 24, 192)
    middles = [round((i + 0.5) * 192 / len(PATCHES)) for i in range(len(PATCHES))]
    assert abs(found[0, 12, middles] - expected[0, 12, middles]).max() <= 2


@pytest.mark.parametrize("tags", [BT709, None])
def test_bt709_and_untagged_videos_keep_exactly_the_same_filters(tmp_path, commands, tags):
    path = video(tmp_path / "usual.mp4", tags)
    metadata = color.inspect_colors(stream(path))
    assert render.resize_filter(320, 180, metadata) == (
        "scale=320:180:flags=area:in_range=limited:"
        "out_range=limited:in_color_matrix=bt709:out_color_matrix=bt709,"
        "setsar=1,format=yuv420p"
    )
    deadline = time.monotonic() + 30
    color.pipeline(source_for(path), tmp_path / "color", threading.Event(), deadline)
    pacing.pipeline(source_for(path), tmp_path / "pacing", threading.Event(), deadline)
    (tmp_path / "grading").mkdir()
    grading.sample(path, None, tmp_path / "grading", deadline)
    filters = {
        name: args[args.index("-vf") + 1]
        for name, (args, _) in commands.items()
        if name in {"color-frames", "pacing-detector", "camera-motion-decode", "transfer-samples"}
    }
    if camera_motion.available():
        assert filters.pop("camera-motion-decode") == (
            "setpts=PTS-STARTPTS,fps=30:round=near,scale=192:24:flags=area,format=gray"
        )
    assert filters == {
        "color-frames": "setpts=PTS-STARTPTS-0.041666666667/TB,"
        "fps=12.000000000000:start_time=0:round=near:eof_action=pass,"
        "scale=96:96:flags=area:in_color_matrix=bt709:in_range=limited,format=rgb24",
        "pacing-detector": "setpts=PTS-STARTPTS,"
        "scale=320:40:flags=area:in_color_matrix=bt709:in_range=limited,"
        "format=yuv420p,metadata=mode=delete,scdet=threshold=10:sc_pass=0,"
        "metadata=mode=print:file=-:direct=1",
        "transfer-samples": "setpts=PTS-STARTPTS,trim=start=0.000000000000:end=1.000000000000,"
        "setpts=PTS-0.041666666667/TB,"
        "fps=12.000000000000:start_time=0:round=near:eof_action=pass,"
        "scale=64:64:flags=area:in_color_matrix=bt709:out_color_matrix=bt709:"
        "in_range=limited:out_range=full,format=rgb24",
    }


def check_output(project_id, output):
    path = render.destination(project_id, output.output_id)
    info = stream(path)
    assert [info.get(f"color_{key}") for key in ("space", "transfer", "primaries", "range")] == [
        "bt709",
        "bt709",
        "bt709",
        "tv",
    ]
    assert worst(map(bt709_rgb, decoded(path)), PATCHES) <= 5


@pytest.mark.parametrize("tags", BT601)
def test_real_bt601_clip_previews_and_renders_in_its_real_colors(local, tags):
    client, directory, _ = local
    source = video(directory / "bt601.mp4", tags, seconds=3)
    saved, recipe_url, _ = prepared(client, directory, source)
    pid = saved["id"]
    with projects.database() as db:
        row = db.execute("SELECT metadata FROM clips WHERE project_id=?", (pid,)).fetchone()
        details = json.loads(row[0]) | {"width": WIDTH, "height": SIZE, "duration_seconds": 3}
        details |= {"has_audio": False, "audio_codec": None}
        db.execute("UPDATE clips SET metadata=? WHERE project_id=?", (json.dumps(details), pid))
    revision = selected(client, recipe_url, {"brightness": 0, "contrast": 1, "saturation": 1})
    preview = client.post(
        f"/api/projects/{pid}/frame-preview",
        json={"expected_recipe_revision": revision, "expected_framing_revision": 0}
        | {"timestamp_seconds": 0.5},
    )
    assert preview.status_code == 200, preview.text
    for name in ("original", "edited"):
        image = preview.json()[name]
        still = directory / f"{name}.png"
        still.write_bytes(base64.b64decode(image["png_base64"]))
        command = [shutil.which("ffmpeg"), "-v", "error", "-i", str(still), "-f", "rawvideo"]
        raw = subprocess.run(
            [*command, "-pix_fmt", "rgb24", "-"], check=True, capture_output=True, timeout=10
        ).stdout
        assert worst(patches(raw, image["width"], image["height"]), PATCHES) <= 4, name

    # The whole clip, then the same clip in slots.
    check_output(pid, run(client, saved, revision))
    clip = clip_library.read(pid).clips[0]
    seed_pacing(pid, (1, 1, 1), 3)
    url = f"/api/projects/{pid}/sequence"
    slots = client.post(url + "/generate", json={"expected_revision": 0}).json()["sequence"]
    slots = [
        {"id": slot["id"], "clip_id": str(clip.id), "duration_frames": 30, "source_start_frame": at}
        for slot, at in zip(slots["slots"], (0, 30, 60))
    ]
    assert client.post(url, json={"expected_revision": 1, "slots": slots}).status_code == 200
    started = client.post(
        f"/api/projects/{pid}/render",
        json={"expected_revision": revision, "expected_sequence_revision": 2},
    )
    assert started.status_code == 202, started.text
    operation = finish(client, f"/api/projects/{pid}/render")
    assert operation["status"] == "ready", operation
    check_output(pid, render.Output.model_validate(operation["output"]))

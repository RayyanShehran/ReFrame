"""Automatic captions over a wide clip with bars above and below, drawn by the real renderer."""

import shutil
import time
import types

import pytest

import automatic_captions as automatic
import captions
import font_assets as fonts
import framing
from tests.test_color_recipe import local as local  # noqa: F401
from tests.test_color_recipe import seed_analyses

TALL = (720, 1280)
WIDE = (0.0, 0.342, 1.0, 0.316)  # A 16:9 clip inside a 9:16 video.
FULL = (0.0, 0.0, 1.0, 1.0)

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")


def caption(text, size, vertical, font=None, **style):
    binding = fonts.builtin(font) if font else fonts.Binding()
    return captions.Cue(
        start=0,
        end=1,
        text=text,
        appearance=captions.Appearance(
            style=captions.Style(
                **{
                    "font": binding.choice,
                    "font_origin": "assisted",
                    "size_percent": size,
                    "horizontal": 0.5,
                    "vertical": vertical,
                    "outline_percent": 0.0,
                    **style,
                }
            ),
            font_binding=binding,
        ),
    )


@pytest.fixture
def fit(monkeypatch, tmp_path):
    def run(cue, area=WIDE, canvas=TALL):
        settings = types.SimpleNamespace(settings=framing.Settings())
        monkeypatch.setattr(automatic.render.footage, "source", lambda *a: {"path": "footage"})
        monkeypatch.setattr(automatic.render, "probe", lambda *a, **k: ({}, None, 1))
        monkeypatch.setattr(framing, "read", lambda _: settings)
        monkeypatch.setattr(framing, "geometry", lambda *a: (None, canvas, ""))
        monkeypatch.setattr(automatic, "picture_areas", lambda *a: [(0, 1, area)])
        deadline = time.monotonic() + 30
        return automatic.fit_review_width("p", [cue], tmp_path, None, deadline)[0]

    return run


@pytest.fixture
def ink(tmp_path):
    """The top, bottom and height of everything a caption draws, as fractions of the frame."""

    def measure(cue, canvas=TALL):
        stage = tmp_path / f"ink-{time.monotonic_ns()}"
        stage.mkdir()
        deadline, look = time.monotonic() + 30, cue.appearance
        box, _ = automatic.appearance.render_sample(
            look.style.model_copy(update=dict.fromkeys(("color", "outline_color"), "#FFFFFF")),
            look.font_binding,
            cue.text,
            *canvas,
            stage,
            fonts.prepare("p", look.font_binding, [cue], stage, deadline),
            deadline,
            with_mask=False,
        )
        return box[1] / canvas[1], (box[1] + box[3]) / canvas[1], box[3] / canvas[1]

    return measure


def test_a_wide_clip_in_a_vertical_video_keeps_the_reference_size(fit, ink):
    read = caption("Go check the link in my bio.", 2.84, 0.7)
    saved = fit(read)
    assert saved.appearance.style.size_percent == pytest.approx(2.84)
    # Still inside the picture, at the place the reference had it in its own frame.
    assert saved.appearance.style.vertical == pytest.approx(0.342 + 0.7 * 0.316)
    # The letters are as tall as the reading drawn at the reference size.
    assert ink(saved)[2] == pytest.approx(ink(read)[2], abs=1.5 / 1280)


def test_a_long_line_over_a_wide_clip_still_shrinks_to_the_width(fit):
    saved = fit(
        caption("A single caption line that is far too long for a vertical video", 6.0, 0.7)
    )
    long = fit(
        caption("A single caption line that is far too long for a vertical video", 6.0, 0.7), FULL
    )
    assert saved.appearance.style.size_percent < 4
    assert saved.appearance.style.size_percent == long.appearance.style.size_percent


@pytest.mark.parametrize("area", [FULL, (0.29, 0.0, 0.42, 1.0)])
def test_side_bars_and_full_pictures_keep_size_and_place(fit, area):
    # Low enough that its last letters leave the frame's bottom edge: nothing may move it here.
    saved = fit(caption("it's\nover", 5.56, 0.995), area, (960, 720)).appearance.style
    assert (saved.size_percent, saved.vertical) == (5.56, 0.995)
    assert saved.horizontal == pytest.approx(0.5)


def test_a_manual_style_is_not_touched(fit):
    manual = caption("My own size", 9.0, 0.98, font_origin="manual")
    assert fit(manual).appearance == manual.appearance


def test_a_detected_caption_resized_by_hand_stays_until_generated_again(local):
    client, directory, _ = local
    url = f"/api/projects/{seed_analyses(client, directory)[0]['id']}/captions"
    cue = caption("My own size", 9.0, 0.98).model_dump(mode="json")
    body = {"expected_revision": 0, "mode": "whole", "enabled": True, "cues": [cue]}
    first = client.post(url, json=body).json()["track"]["cues"]
    body.update(expected_revision=1, cues=[{**first[0], "text": "Corrected words"}])
    assert client.post(url, json=body).status_code == 200
    style = client.get(url).json()["track"]["cues"][0]["appearance"]["style"]
    assert (style["size_percent"], style["vertical"]) == (9.0, 0.98)

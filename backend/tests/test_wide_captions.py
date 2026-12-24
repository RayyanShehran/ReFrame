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


@pytest.mark.parametrize(
    "text, size, font",
    [
        ("Three lines of\ncaption text sit\nhere gently", 3.0, None),
        ("هذا نص عربي\nفي سطرين", 5.0, "amiri-bold"),
    ],
)
@pytest.mark.parametrize("vertical", [0.05, 0.5, 1.0])
def test_every_line_stays_inside_a_wide_picture(fit, ink, text, size, font, vertical):
    saved = fit(caption(text, size, vertical, font))
    top, bottom, _ = ink(saved)
    assert saved.appearance.style.size_percent == pytest.approx(size)
    assert 0.342 <= top and bottom <= 0.342 + 0.316
    moved = saved.appearance.style.vertical != pytest.approx(0.342 + vertical * 0.316)
    assert moved or vertical > 0.05  # Near the top these lines start above the picture...
    assert not moved or vertical != 0.5  # ...and in the middle they fit, so nothing moves.
    if moved:  # Just enough: within a few pixels of the edge it crossed.
        edge = top - 0.342 if vertical < 0.5 else 0.342 + 0.316 - bottom
        assert edge < 5 / 1280


def test_a_caption_too_tall_for_the_picture_shrinks_only_as_much_as_needed(fit, ink):
    read = caption("One\nTwo\nThree", 15.0, 0.9)
    saved = fit(read)
    top, bottom, height = ink(saved)
    assert 0.342 <= top and bottom <= 0.342 + 0.316
    assert height > 0.94 * 0.316
    assert saved.appearance.style.size_percent < 15.0


def test_a_short_line_of_wide_letters_does_not_wrap_out_of_the_picture(fit, ink):
    saved = fit(caption("illicit little filling\nWWWWWWW MMMMMMMM", 9.0, 0.05))
    top, bottom, height = ink(saved)
    assert 0.342 <= top and bottom <= 0.342 + 0.316
    assert height < 2.1 * saved.appearance.style.size_percent / 100  # Two lines, not three.


def test_outlined_text_keeps_its_outline_inside_the_picture(fit, ink):
    top, bottom, _ = ink(fit(caption("Two lines\nwith an edge", 4.0, 1.0, outline_percent=0.8)))
    assert 0.342 <= top and bottom <= 0.342 + 0.316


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

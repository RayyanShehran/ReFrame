import shutil
import subprocess

import pytest

import pacing_analysis as pacing
import video_render as render

WHITE = pacing.Flash(type="white", frames=2, peak=208)
BLACK = pacing.Flash(type="black", frames=4, peak=240)


def test_flash_filter_fills_the_slots_last_frames():
    assert render.flash_filter(WHITE, 10) == (
        "drawbox=c=0xd0d0d0:t=fill:enable='eq(n,8)',drawbox=c=0xd0d0d0:t=fill:enable='eq(n,9)'"
    )
    # Black fades linearly from its peak to black on the slot's last frame.
    assert render.flash_filter(BLACK, 6) == ",".join(
        f"drawbox=c=0x{v:02x}{v:02x}{v:02x}:t=fill:enable='eq(n,{n})'"
        for n, v in ((2, 240), (3, 160), (4, 80), (5, 0))
    )
    one = pacing.Flash(type="black", frames=1, peak=6)
    assert render.flash_filter(one, 3) == "drawbox=c=0x060606:t=fill:enable='eq(n,2)'"


def test_flash_filter_follows_a_preview_of_part_of_the_slot():
    # Slot frames 3..7 rendered: the flash's frames 4 and 5 are rendered frames 1 and 2.
    assert render.flash_filter(BLACK, 6, offset=3, frames=4) == (
        "drawbox=c=0xa0a0a0:t=fill:enable='eq(n,0)',"
        "drawbox=c=0x505050:t=fill:enable='eq(n,1)',"
        "drawbox=c=0x000000:t=fill:enable='eq(n,2)'"
    )
    assert render.flash_filter(BLACK, 6, offset=0, frames=2) == ""


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is required")
def test_real_flash_frames_have_the_flash_brightness():
    graph = "color=c=0x404040:s=64x64:r=30:d=0.2,format=yuv420p," + render.flash_filter(BLACK, 6)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", graph, "-vf", "format=gray"]
        + ["-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    ).stdout
    means = [sum(raw[i : i + 4096]) / 4096 for i in range(0, len(raw), 4096)]
    assert len(means) == 6
    for mean, expected in zip(means, (64, 64, 240, 160, 80, 0)):
        assert mean == pytest.approx(expected, abs=4)

import shutil
import subprocess
import uuid

import pytest

import pacing_analysis as pacing
import sequence as sequences
import video_render as render


def slot(duration, blur_in=None, blur_out=None):
    return sequences.Slot(
        id=uuid.uuid4(),
        duration_frames=duration,
        source_start_frame=0,
        source_end_frame=duration,
        output_start_frame=0,
        output_end_frame=duration,
        blur_in=blur_in,
        blur_out=blur_out,
    )


def vertical(first, last, strength):
    return ",".join(
        f"gblur=sigma=0:sigmaV={sigma:.3f}:steps=3:planes={planes}"
        f":enable='between(n,{first},{last})'"
        for planes, sigma in ((1, strength), (6, strength / 2))
    )


ONE = pacing.Blur(frames=1, strength=6.5)
TWO = pacing.Blur(frames=2, strength=6.5)


def test_blur_filter_covers_the_slots_first_and_last_frames():
    assert render.blur_filter(slot(10, TWO, ONE), 720) == (
        f"format=yuv420p,{vertical(0, 1, 6.5)},{vertical(9, 9, 6.5)}"
    )
    # The strength was measured at 720 px wide and grows with the output.
    assert render.blur_filter(slot(10, TWO), 1280) == (
        f"format=yuv420p,{vertical(0, 1, 6.5 * 1280 / 720)}"
    )
    assert render.blur_filter(slot(10), 720) == ""


def test_blur_filter_follows_a_preview_of_part_of_the_slot():
    both = slot(10, TWO, TWO)
    # Slot frames 1..8 rendered: one frame of each blur, on the first and last rendered frames.
    assert render.blur_filter(both, 720, offset=1, frames=8) == (
        f"format=yuv420p,{vertical(0, 0, 6.5)},{vertical(7, 7, 6.5)}"
    )
    assert render.blur_filter(both, 720, offset=2, frames=6) == ""


def decoded(graph):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", graph, "-pix_fmt", "gray", "-f", "rawvideo"]
        + ["-"],
        capture_output=True,
        check=True,
    ).stdout
    return [raw[i : i + 72 * 72] for i in range(0, len(raw), 72 * 72)]


def spread(frame):
    mean = sum(frame) / len(frame)
    return (sum((v - mean) ** 2 for v in frame) / len(frame)) ** 0.5


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is required")
def test_real_blur_is_vertical_only_and_only_on_its_frames():
    blurred = slot(6, TWO, ONE)
    kept = {}
    for name, axis in (("rows", "Y"), ("columns", "X")):
        source = (
            "color=c=gray:s=72x72:r=30:d=0.2,format=yuv420p,"
            f"geq=lum='60+120*mod(floor({axis}/4)\\,2)':cb=128:cr=128"
        )
        plain = decoded(source)
        # A strength of 6.5 at 720 px, scaled as if the output were 720 px wide.
        after = decoded(f"{source},{render.blur_filter(blurred, 720)}")
        assert len(plain) == len(after) == 6
        kept[name] = [spread(a) / spread(b) for a, b in zip(after, plain)]
        # A preview of slot frames 1..4 has exactly the full render's frames.
        part = render.blur_filter(blurred, 720, offset=1, frames=4)
        preview = decoded(f"{source},trim=start_frame=1:end_frame=5,setpts=N/(30*TB),{part}")
        assert preview == after[1:5]
    assert kept["columns"] == [pytest.approx(1, abs=0.01)] * 6
    assert kept["rows"][2:5] == [pytest.approx(1, abs=0.01)] * 3
    assert max(kept["rows"][0], kept["rows"][1], kept["rows"][5]) < 0.25


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is required")
def test_real_blur_has_the_planned_strength():
    # A single bright line spreads to the planned standard deviation.
    source = "color=c=black:s=72x72:r=30:d=0.1,format=yuv420p,geq=lum='16+219*eq(Y\\,36)':cb=128"
    frame = decoded(f"{source}:cr=128,{render.blur_filter(slot(3, TWO), 720 // 2)}")[0]
    line = [max(0, frame[y * 72 + 36] - min(frame)) for y in range(72)]
    sigma = (sum(v * (y - 36) ** 2 for y, v in enumerate(line)) / sum(line)) ** 0.5
    assert sigma == pytest.approx(3.25, abs=0.35)

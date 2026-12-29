"""Offline estimated hard cuts and music rhythm; shares the color operation lifecycle."""

import logging
import math
import re
import shutil
import statistics
import sys
import time
from functools import lru_cache, partial
from typing import Annotated, Literal

from pydantic import Field, model_validator

import beats
import color_analysis as color
import projects
import reference_engine as engine
from references import ReferenceError

logger = logging.getLogger(__name__)
# Schema 2: scdet plus the camera-motion cut detector, and the reference's rhythm.
# v3: the detector caps gradients, so burned-in caption text no longer drives its cuts.
# v4: the kick picks between 4:3-related tempi in the rhythm; cuts are unchanged.
# v5: beats continue through weaker windows while the tempo holds; cuts are unchanged.
ALGORITHM = "scdet-cut-detector-v5"
SAME_CUT_FRAMES = 2  # A detected cut this close to an scdet cut is that cut.
AUDIO_SECONDS = 30
AUDIO_LIMIT = 16 * 1024 * 1024  # Mono float32 at 22,050 Hz: 120 s is about 10.6 MB.
TABLE = "pacing_operations"
STAGING = "pacing-staging"
TOTAL_SECONDS = 120
THRESHOLD = 10
MAX_CUTS = 1000
OUTPUT_LIMIT = 1024 * 1024
TEMP_BUDGET = color.TEMP_BUDGET
# Flashes (docs/TRANSITIONS.md), on the cut detector's gray frames (full-range luma, 0-255).
FLASH_JUMP = 75  # Luma step into a flash. third's light leak steps 61; its film burns 86+.
FLASH_WHITE = 150
FLASH_DARK = 20
FLASH_FLAT = 35  # Luma std: a flash frame is nearly one colour. Bright shots stay above it.
FLASH_HOLD = 4  # Frames a white or black flash holds.
FLASH_FADE = 30  # Frames a white flash may take to fade to black.
FLASH_EXIT = 30  # Luma step out of a flash: a longer white or black stretch steps less.
# Blurs at cuts (docs/TRANSITIONS.md), measured on the same gray frames.
BLUR_FRAMES = 4  # Most blurred frames on one side of a cut; fk's have 1 or 2.
BLUR_DROP = 0.4  # Sharpness left, on both sides. fk's blurs keep up to 0.29; other cuts 0.62+.
BLUR_CONTRAST = 0.45  # Luma std left. A light leak or a flash washes it out.
BLUR_VERTICAL = 0.75  # Vertical detail left relative to horizontal: 1 is an even blur.
# A shaken camera has one sideways frame in a vertical blur, a mixed blur has more: vertical
# detail relative to horizontal on the second most sideways frame. Vertical ones 0.41-, mixed 0.66+.
BLUR_STEADY = 0.55
BLUR_WINDOW, BLUR_SHOT = 3, 10  # Frames on each side to judge, and to find sharp ones among.
BLUR_FLOOR = 4  # Laplacian energy under which a tile of a sharp frame is too plain to judge.
# A cut hidden by a blur: how much more the picture changes across the blur than next to it.
# fk's six hidden cuts score 0.34+; 10,136 places inside single shots of five references, 0.24-.
HIDDEN_CUT = 0.29
# Most blurred frames in all: 200 ms.
HIDDEN_FRAMES = 6
# Plain black (docs/TRANSITIONS.md). The darkest real frame of eight references is 89% black.
BLACK_LEVEL = 10  # Luma of a black pixel, at most.
BLACK_PLAIN = 0.999  # Share of black pixels.
BLACK_FRAMES = FLASH_HOLD + 1  # Shorter black between bright shots is a flash.
# Text or a logo on black: the picture stays this black for this long next to the plain part.
BLACK_CARD, BLACK_CARD_FRAMES = 0.9, 10
# Light leaks over a cut (docs/TRANSITIONS.md): the dark parts of the picture light up and return.
LEAK_LIFT = 75  # Luma the darkest tenth gains. Leaks over a cut 96+; coloured lights, flares 34-.
LEAK_FLOOR = 25  # Less than this is not part of the leak.
LEAK_SPAN = 20  # Frames on either side that the dark parts are compared with.
LEAK_FRAMES = 12  # Most frames with half the lift. Leaks 1-7; bright collage scenes 17+.
LEAK_MARGIN = 2  # Frames next to those in which the cut may be.
LEAK_PLAIN = 3  # Luma std under which a frame has no outlines.
LEAK_CUT = 0.4  # Outlines match less than this across a cut: 0.24- there, 0.59+ without one.
LEAK_REAL = 0.25  # A detected cut that matches no better than this is a cut of its own.
Seconds = Annotated[float, Field(ge=0, le=120, allow_inf_nan=False)]
PositiveSeconds = Annotated[float, Field(gt=0, le=120, allow_inf_nan=False)]
LIMITS = [
    "Estimated cuts and pacing, not transition-type recognition.",
    "Flashes and motion can cause false positives; similar-looking shots can hide cuts.",
    "Threshold 10, downscaling and FFmpeg versions affect detected boundaries.",
]


class Shot(color.Schema):
    start_seconds: Seconds
    end_seconds: PositiveSeconds
    duration_seconds: PositiveSeconds


class Flash(color.Schema):
    """A flash covering a slot's last `frames` frames: `white` holds `peak` (luma 0-255); `black`
    fades linearly from `peak` to black."""

    type: Literal["white", "black"]
    frames: int = Field(ge=1, le=FLASH_HOLD + FLASH_FADE, strict=True)
    peak: int = Field(ge=0, le=255, strict=True)


class FlashEvent(Flash):
    """A flash in the reference: frames start_frame .. start_frame + frames - 1 at 30 fps; the
    next shot starts after it."""

    start_frame: int = Field(ge=1, le=3600, strict=True)


class Blur(color.Schema):
    """A vertical motion blur of even strength over a slot's first or last `frames` frames."""

    frames: int = Field(ge=1, le=BLUR_FRAMES, strict=True)
    # Gaussian sigma in pixels of a 720 px wide picture.
    strength: float = Field(gt=0, le=40, allow_inf_nan=False)


class BlurEvent(color.Schema):
    """A blur across a detected cut: the last `before` frames before cut_frame, at 30 fps, and the
    first `after` frames from it."""

    cut_frame: int = Field(ge=1, le=3600, strict=True)
    before: int = Field(ge=1, le=BLUR_FRAMES, strict=True)
    after: int = Field(ge=1, le=BLUR_FRAMES, strict=True)
    strength: float = Field(gt=0, le=40, allow_inf_nan=False)


class BlackEvent(color.Schema):
    """Plain black in the reference: frames start_frame .. start_frame + frames - 1 at 30 fps."""

    start_frame: int = Field(ge=0, le=3600, strict=True)
    frames: int = Field(ge=BLACK_FRAMES, le=3600, strict=True)


class Timings(color.Schema):
    scdet_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    detector_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    rhythm_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)


class OtherCategories(color.Schema):
    transitions: Literal["not_analyzed"] = "not_analyzed"
    captions: Literal["not_analyzed"] = "not_analyzed"
    audio: Literal["not_analyzed"] = "not_analyzed"


class Blueprint(color.Schema):
    schema_version: Literal[2] = 2
    algorithm_version: Literal["scdet-cut-detector-v5"] = ALGORITHM
    analyzed_at: str
    source: color.Source
    tool_versions: dict[str, str]
    duration_seconds: PositiveSeconds
    video_stream_index: int = Field(ge=0)
    processing_width: int = Field(ge=2, le=320)
    processing_height: int = Field(ge=2, le=320)
    threshold: Literal[10] = THRESHOLD
    successful_frames: int = Field(ge=1)
    method: Literal[
        "Consecutive decoded frames; normalized PTS; area resize, aspect preserved "
        "within even-pixel rounding, no crop; YUV420P; scdet threshold=10 sc_pass=0"
    ]
    candidate_cut_timestamps: list[PositiveSeconds] = Field(max_length=1000)
    estimated_cut_count: int = Field(ge=0, le=1000)
    shot_count: int = Field(ge=1, le=1001)
    shots: list[Shot] = Field(min_length=1, max_length=1001)
    mean_shot_seconds: PositiveSeconds
    median_shot_seconds: PositiveSeconds
    cuts_per_minute: float = Field(ge=0, allow_inf_nan=False)
    color_metadata: color.ColorMetadata
    interpretation_limits: list[str] = Field(max_length=10)
    other_categories: OtherCategories = Field(default_factory=OtherCategories)
    # Candidate cuts are scdet's plus the cut detector's (docs/BEAT_SYNC.md).
    scdet_cut_timestamps: list[PositiveSeconds] = Field(default_factory=list, max_length=1000)
    detected_cut_frames: list[Annotated[int, Field(ge=1, le=3600)]] = Field(
        default_factory=list, max_length=1000
    )
    cut_detector: Literal["camera-motion-cuts-v2", "unavailable"] = "unavailable"
    rhythm: beats.Rhythm | None = None
    timings: Timings = Field(default_factory=Timings)
    # Flashes at cuts; empty without the NumPy extra and in blueprints analyzed before them.
    flashes: list[FlashEvent] = Field(default_factory=list, max_length=100)
    # Vertical motion blurs across cuts, likewise.
    blurs: list[BlurEvent] = Field(default_factory=list, max_length=1000)
    # Candidate cuts that slots skip: the same transition as a stronger cut 1-2 frames away, or as
    # the cut that a light leak hides.
    double_cut_timestamps: list[PositiveSeconds] = Field(default_factory=list, max_length=1000)
    # Plain black without a title or logo, likewise.
    blacks: list[BlackEvent] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def consistent(self):
        cuts = self.candidate_cut_timestamps
        if cuts != sorted(set(cuts)) or any(t >= self.duration_seconds for t in cuts):
            raise ValueError("Invalid cut boundaries")
        if not set(self.scdet_cut_timestamps) <= set(cuts):
            raise ValueError("Candidate cuts must include every scdet cut")
        if not set(self.double_cut_timestamps) <= set(cuts):
            raise ValueError("Double cuts must be candidate cuts")
        boundaries = [0, *cuts, self.duration_seconds]
        lengths = [end - start for start, end in zip(boundaries, boundaries[1:])]
        if self.estimated_cut_count != len(cuts) or self.shot_count != len(lengths):
            raise ValueError("Invalid shot count")
        if len(self.shots) != len(lengths):
            raise ValueError("Invalid shot intervals")
        for shot, start, end in zip(self.shots, boundaries, boundaries[1:]):
            if (shot.start_seconds, shot.end_seconds) != (start, end) or not math.isclose(
                shot.duration_seconds, end - start, abs_tol=1e-8
            ):
                raise ValueError("Noncontiguous shot intervals")
        for actual, expected in [
            (self.mean_shot_seconds, statistics.mean(lengths)),
            (self.median_shot_seconds, statistics.median(lengths)),
            (self.cuts_per_minute, len(cuts) * 60 / self.duration_seconds),
        ]:
            if not math.isclose(actual, expected, abs_tol=1e-8):
                raise ValueError("Invalid pacing calculation")
        return self


class Operation(color.Operation):
    blueprint: Blueprint | None = None


# Bind only the existing persistence functions to this independent table/schema.
source = color.source
component = sys.modules[__name__]
staging = partial(color.staging, component=component)
clean_stage = partial(color.clean_stage, component=component)
fail_operation = partial(color.fail_operation, component=component)
get_operation = partial(color.get_operation, component=component)
begin_operation = partial(color.begin_operation, component=component)
commit = partial(color.commit, component=component)
prepare_delete = partial(color.prepare_delete, component=component)
recover = partial(color.recover, component=component)
compensate = color.compensate


def parse_detector(raw, duration, stop, deadline):
    """Require a score/MAFD record for every decoded frame, even when there are no cuts."""
    if not raw or not raw.endswith(b"\n"):
        raise engine.RetrievalFailure(
            "detector_output_missing", "Complete detector output is missing."
        )
    count, cuts, record, previous_time = 0, [], None, -1.0

    def finish_record():
        nonlocal count, previous_time
        if record is None or not {"mafd", "score"} <= record.keys():
            raise engine.ToolOutputError
        timestamp = record["timestamp"]
        if not 0 <= timestamp <= duration or timestamp < previous_time:
            raise engine.ToolOutputError
        if count == 0 and timestamp != 0:
            raise engine.ToolOutputError
        previous_time = timestamp
        count += 1
        if "time" in record:
            if record["score"] < THRESHOLD or abs(record["time"] - timestamp) > 0.002:
                raise engine.ToolOutputError
            cuts.append(timestamp)
            if len(cuts) > MAX_CUTS:
                raise engine.RetrievalFailure(
                    "cut_limit", "More than 1,000 cut candidates detected."
                )
        elif record["score"] > THRESHOLD:
            raise engine.ToolOutputError

    for line in raw.decode("utf-8").splitlines():
        color.guard(stop, deadline)
        header = re.fullmatch(r"frame:(\d+)\s+pts:(\d+)\s+pts_time:(\S+)", line)
        if header:
            if record is not None:
                finish_record()
            if int(header[1]) != count or int(header[2]) > 2**63 - 1:
                raise engine.ToolOutputError
            timestamp = float(header[3])
            if not math.isfinite(timestamp):
                raise engine.ToolOutputError
            record = {"timestamp": timestamp}
            continue
        item = re.fullmatch(r"lavfi\.scd\.(mafd|score|time)=(\S+)", line)
        if not item or record is None or item[1] in record:
            raise engine.ToolOutputError
        value = float(item[2])
        ceiling = duration if item[1] == "time" else 100
        if not math.isfinite(value) or not 0 <= value <= ceiling:
            raise engine.ToolOutputError
        record[item[1]] = value
    finish_record()
    return sorted({t for t in cuts if 0 < t < duration}), count


def merged_cuts(scdet_cuts, detected_frames, duration):
    """scdet's cut times plus detected cuts (frame / 30) that are not within 2 frames of one."""
    added = [
        frame / 30
        for frame in detected_frames
        if frame / 30 < duration and all(abs(t * 30 - frame) > SAME_CUT_FRAMES for t in scdet_cuts)
    ]
    return sorted(set(scdet_cuts) | set(added))


def flashes(means, stds, cut_frames):
    """Flash events at cuts from per-frame luma means and stds (30 fps from the reference start).

    A flash jumps by FLASH_JUMP into a flat white or black frame and holds up to FLASH_HOLD
    frames; a white one may then fade to black (type `black`, peak its white). It must end in a
    FLASH_EXIT step before the last frame and have a cut candidate within SAME_CUT_FRAMES of it.
    """
    found, count, i = [], len(means), 1
    while i < count:
        if stds[i] >= FLASH_FLAT:
            i += 1
            continue
        white = means[i] > FLASH_WHITE and means[i] - means[i - 1] >= FLASH_JUMP
        black = means[i] < FLASH_DARK and means[i - 1] - means[i] >= FLASH_JUMP
        if not white and not black:
            i += 1
            continue
        held = (lambda k: means[k] > FLASH_WHITE) if white else (lambda k: means[k] < FLASH_DARK)
        end = i + 1
        while end < count and end - i < FLASH_HOLD and held(end) and stds[end] < FLASH_FLAT:
            end += 1
        kind = "white" if white else "black"
        if white:
            fade = end
            while (
                fade < count
                and fade - end < FLASH_FADE
                and stds[fade] < FLASH_FLAT
                and means[fade] < means[fade - 1] - 5
            ):
                fade += 1
            if fade > end and means[fade - 1] < FLASH_DARK:
                kind, end = "black", fade
        exits = end < count and abs(means[end] - means[end - 1]) >= FLASH_EXIT
        if exits and any(i - SAME_CUT_FRAMES <= cut <= end + SAME_CUT_FRAMES for cut in cut_frames):
            levels = means[i:end]
            found.append(
                FlashEvent(
                    type=kind,
                    start_frame=i,
                    frames=end - i,
                    peak=round(max(levels) if white else min(levels)),
                )
            )
        i = end
    return found


def black_parts(shares):
    """Plain black events from each frame's share of black pixels.

    Black that carries on next to the plain part with something small on it is a title card, and
    left alone. A fade gets brighter than that within a few frames.
    """
    found, count, i = [], len(shares), 0
    while i < count:
        end = i
        while end < count and shares[end] >= BLACK_PLAIN:
            end += 1
        if end - i >= BLACK_FRAMES:
            sides = (
                shares[max(0, i - BLACK_CARD_FRAMES) : i],
                shares[end : end + BLACK_CARD_FRAMES],
            )
            if not any(len(s) == BLACK_CARD_FRAMES and min(s) >= BLACK_CARD for s in sides):
                found.append(BlackEvent(start_frame=i, frames=end - i))
        i = end + 1
    return found


def tile_detail(np, f):
    """Per tile: the energy of the Laplacian and of its horizontal and vertical halves."""
    x = 2 * f[1:-1, 1:-1] - f[1:-1, :-2] - f[1:-1, 2:]
    y = 2 * f[1:-1, 1:-1] - f[:-2, 1:-1] - f[2:, 1:-1]
    h, w = x.shape[0] // 4, x.shape[1] // 4
    tiles = [(d[: 4 * h, : 4 * w] ** 2).reshape(4, h, 4, w) for d in (x + y, x, y)]
    return np.stack([tile.mean(axis=(1, 3)).ravel() for tile in tiles])


def steady_blur(np, before, after):
    """Whether the frames around a cut are blurred vertically throughout, not in changing
    directions. Takes each shot's first BLUR_SHOT frames from the cut, nearest first."""
    ratios = []
    for shot in (before, after):
        details = [tile_detail(np, f) for f in shot]
        sharp = np.quantile(details, 0.75, axis=0)
        textured = sharp[0] > BLUR_FLOOR
        if textured.sum() < 4:
            continue
        for detail in details[:BLUR_WINDOW]:
            kept = detail[1:, textured] / np.maximum(sharp[1:, textured], 1e-3)
            horizontal, vertical = np.median(kept, axis=1)
            if min(horizontal, vertical) < BLUR_DROP:
                ratios.append(vertical / max(horizontal, 1e-3))
    return len(ratios) < 2 or sorted(ratios)[-2] < BLUR_STEADY


def blur_side(np, frames):
    """The blur test for one side of a cut."""

    @lru_cache(maxsize=64)
    def detail(i):
        return tile_detail(np, frames[i])

    def side(shot):
        """(blurred frame count, first sharp frame) for a shot's frames ordered from the cut."""
        for k in range(BLUR_FRAMES, 0, -1):
            blurred, sharp = shot[:k], shot[k : k + 3]
            if len(sharp) < 2:
                continue
            reference = np.median([detail(i) for i in sharp], axis=0)
            textured = reference[0] > BLUR_FLOOR
            if textured.sum() < 4:
                continue
            kept = [
                np.median(detail(i)[:, textured] / np.maximum(reference[:, textured], 1e-3), axis=1)
                for i in blurred
            ]
            left, horizontal, vertical = np.max(kept, axis=0)
            contrast = np.median([frames[i].std() for i in sharp])
            if (
                left < BLUR_DROP
                and vertical < BLUR_VERTICAL * horizontal
                and min(frames[i].std() for i in blurred) >= BLUR_CONTRAST * contrast
            ):
                return k, sharp[0]
        return None

    return side


def at_flash(cut, flash_events):
    return any(
        e.start_frame - SAME_CUT_FRAMES <= cut <= e.start_frame + e.frames + SAME_CUT_FRAMES
        for e in flash_events
    )


def hidden_cuts(np, frames, cut_frames, flash_events=(), deadline=math.inf):
    """First frames of new shots inside short vertical blurs, away from the known cuts.

    A blur alone is not a cut: the sharp frames around it must also differ by HIDDEN_CUT more
    than frames as far apart on either side of it do, so a camera or person that keeps moving
    fast does not count. The cut is the largest step inside the blur.
    """
    import camera_motion  # Imports reference_jobs, which routes analyses to this module.

    side, reach = blur_side(np, frames), BLUR_FRAMES + 3
    bounds = [0, *sorted(cut_frames), len(frames)]

    @lru_cache(maxsize=16)
    def outlines(i):
        h, w = (size // 3 for size in frames[i].shape)
        small = frames[i][: 3 * h, : 3 * w].reshape(h, 3, w, 3).mean(axis=(1, 3))
        edges = np.hypot(*np.gradient(small))
        return np.minimum(edges, np.percentile(edges, camera_motion.CUT_GRADIENT_CAP))

    def change(a, b):
        """Outline change between two frames at their best shift of up to a fifth of the frame."""
        p, q = outlines(a), outlines(b)
        (h, w), best = p.shape, -1.0
        for dy in range(-(h // 5), h // 5 + 1):
            for dx in range(-(w // 5), w // 5 + 1):
                u = p[max(0, dy) : h + min(0, dy), max(0, dx) : w + min(0, dx)]
                v = q[max(0, -dy) : h + min(0, -dy), max(0, -dx) : w + min(0, -dx)]
                u, v = u - u.mean(), v - v.mean()
                norm = math.sqrt(float((u * u).sum() * (v * v).sum())) + 1e-6
                best = max(best, float((u * v).sum()) / norm)
        return 1 - best

    runs = []  # Neighbouring frames that pass are one blur.
    for cut in range(1, len(frames)):
        if time.monotonic() > deadline:
            raise TimeoutError
        if any(abs(cut - c) <= SAME_CUT_FRAMES for c in cut_frames) or at_flash(cut, flash_events):
            continue
        first = max(b for b in bounds if b <= cut)
        last = min(b for b in bounds if b > cut)
        before = side(range(cut - 1, max(first, cut - reach) - 1, -1))
        after = side(range(cut, min(last, cut + reach))) if before else None
        if not after:
            continue
        step = float(np.abs(frames[cut] - frames[cut - 1]).mean())
        if not runs or cut - runs[-1][-1][1] > 1:
            runs.append([])
        runs[-1].append((step, cut, before[0] + after[0], before[1], after[1], first, last))
    found = []
    for run in runs:
        _, cut, blurred, a, b, first, last = max(run)
        if blurred > HIDDEN_FRAMES:  # Checked per blur: per frame, it could split one in two.
            continue
        span = b - a
        if a - span < first or b + span >= last:
            continue  # Too close to another cut to compare with its own shots.
        if min(frames[i].std() for i in (a - span, a, b, b + span)) < camera_motion.CUT_STD:
            continue  # Too plain to compare.
        if change(a, b) - max(change(a - span, a), change(b, b + span)) >= HIDDEN_CUT:
            found.append(cut)
    return found


def shots_around(cut, cuts, count):
    """The frames of the shots before and after a cut, ordered from it. Cuts within
    SAME_CUT_FRAMES are the same cut."""
    first = max([0, *(c for c in cuts if c < cut - SAME_CUT_FRAMES)])
    last = min([count, *(c for c in cuts if c > cut + SAME_CUT_FRAMES)])
    return range(cut - 1, first - 1, -1), range(cut, last)


def centred_cuts(np, frames, detected, cut_frames, flash_events=(), deadline=math.inf):
    """The cut detector's cuts, each moved by one frame if the picture changes most there and
    that is inside a blur: a blur's first frame can look like the cut.

    Cuts with another cut close by stay, so none becomes a second cut; so do cuts at a flash.
    """
    side, reach = blur_side(np, frames), BLUR_FRAMES + 3
    centred = []
    for cut in detected:
        if time.monotonic() > deadline:
            raise TimeoutError
        near = [i for i in (cut, cut - 1, cut + 1) if 0 < i < len(frames)]
        best = max(near, key=lambda i: float(np.abs(frames[i] - frames[i - 1]).mean()))
        alone = all(c == cut or abs(c - cut) > SAME_CUT_FRAMES + 1 for c in cut_frames)
        if best != cut and alone and not at_flash(cut, flash_events):
            before, after = shots_around(best, cut_frames, len(frames))
            if side(before[:reach]) and side(after[:reach]):
                cut = best
        centred.append(cut)
    return centred


def double_cuts(np, frames, cut_times, duration, flash_events=()):
    """The cut times that find a transition a second time, SAME_CUT_FRAMES or less from its cut.

    The cut where the picture changes most stays, of equals the first, and those next to it go;
    then the same among the rest. So one only goes next to one that stays, and of a chain of close
    cuts, two far enough apart both stay. Cuts at a flash are left to the flash.
    """
    frame = {t: math.floor(t * 30 + 0.5) for t in cut_times}  # As the slots round them.
    last = math.floor(duration * 30 + 1e-6) - beats.MIN_SLOT_FRAMES

    def strength(t):
        i = frame[t]
        change = float(np.abs(frames[i] - frames[i - 1]).mean()) if 0 < i < len(frames) else 0.0
        # A cut too close to either end makes no slot, so it must not replace one that does.
        return beats.MIN_SLOT_FRAMES <= i <= last, change, -t

    kept, doubles = [], []
    away = [t for t in cut_times if not at_flash(frame[t], flash_events)]
    for t in sorted(away, key=strength, reverse=True):
        near = any(abs(frame[t] - frame[k]) <= SAME_CUT_FRAMES for k in kept)
        (doubles if near else kept).append(t)
    return sorted(doubles)


def blurs(np, frames, cut_frames, flash_events=(), deadline=math.inf):
    """Vertical motion blurs across cuts, from the cut detector's gray frames (float32).

    On each side, the frames touching the cut must keep under BLUR_DROP of the sharpness of the
    next frames of their own shot. The median over a 4x4 grid decides, so a caption that appears
    or vanishes does not count. The blur must also be vertical throughout (steady_blur). A flash
    at the cut wins. Of cuts within SAME_CUT_FRAMES of each other, one gets the blur.
    """
    side = blur_side(np, frames)
    near, reach = SAME_CUT_FRAMES, BLUR_FRAMES + 3
    found, cuts = [], sorted(cut_frames)
    for cut in cuts:
        if time.monotonic() > deadline:
            raise TimeoutError
        if found and cut - found[-1].cut_frame <= near:
            continue
        if at_flash(cut, flash_events):
            continue
        shots = shots_around(cut, cuts, len(frames))
        before = side(shots[0][:reach])
        after = side(shots[1][:reach]) if before else None
        if before and after and steady_blur(np, *(frames[shot[:BLUR_SHOT]] for shot in shots)):
            pairs = [(i, before[1]) for i in range(cut - before[0], cut)]
            pairs += [(i, after[1]) for i in range(cut, cut + after[0])]
            strength = statistics.median(blur_strength(np, frames[i], frames[j]) for i, j in pairs)
            found.append(
                BlurEvent(
                    cut_frame=cut, before=before[0], after=after[0], strength=round(strength, 1)
                )
            )
    return found


def leak_outlines(np, frame):
    """Local contrast in blocks of 4 pixels: light over the picture weakens it evenly."""

    def average(a):
        for axis in (0, 1):
            padded = np.pad(a, [(4, 4) if i == axis else (0, 0) for i in (0, 1)], "edge")
            a = np.lib.stride_tricks.sliding_window_view(padded, 9, axis).mean(axis=-1)
        return a

    h, w = (size // 4 for size in frame.shape)
    small = frame[: 4 * h, : 4 * w].reshape(h, 4, w, 4).mean(axis=(1, 3))
    detail = small - average(small)
    outlines = detail / (np.sqrt(average(detail**2)) + 1)
    return outlines - outlines.mean()


def leak_match(np, a, b):
    """The correlation of two outlines at their best shift of up to 5 blocks."""
    shifts = np.fft.irfft2(np.fft.rfft2(a) * np.conj(np.fft.rfft2(b)), a.shape)
    near = np.arange(-5, 6)
    best = shifts.take(near, 0, mode="wrap").take(near, 1, mode="wrap").max()
    return float(best) / (math.sqrt(float((a * a).sum() * (b * b).sum())) + 1e-6)


def leak_cuts(np, frames, cut_frames, keep=(), flash_events=(), deadline=math.inf):
    """(new cuts, cuts to skip): one cut per light leak that hides one, where the outlines change.

    The detectors cut such a leak at its start, peak or end instead. Whatever is unclear stays as
    it was: a leak without a clear change of picture, a long one, one at a flash or at either end
    of the video, a detected cut that is clear by itself, and the cuts in `keep`.
    """
    lit = frames.max(axis=0) > 30  # Without black bars, which match in every frame.
    rows, columns = (np.flatnonzero(lit.mean(axis=axis) > 0.05) for axis in (1, 0))
    if min(len(rows), len(columns)) < 24:
        return [], []
    # A bar's edge is a blend of two pixels, so two more go.
    frames = frames[:, rows[0] + 2 : rows[-1] - 1, columns[0] + 2 : columns[-1] - 1]
    count = len(frames)

    def slide(values, pick):
        padded = np.pad(values, LEAK_SPAN, "edge")
        windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * LEAK_SPAN + 1)
        return pick(windows, axis=1)

    dark = np.array([np.percentile(frame, 10) for frame in frames])
    lift = dark - slide(slide(dark, np.min), np.max)

    @lru_cache(maxsize=64)
    def outlines(i):
        """None for a frame too plain to have any."""
        return leak_outlines(np, frames[i]) if frames[i].std() >= LEAK_PLAIN else None

    def link(i):
        """How well the picture carries on into frame i: the best match of the two frames before
        it with it and the next, passing over plain frames."""
        before = [j for j in range(i - 1, max(-1, i - LEAK_SPAN), -1) if outlines(j) is not None]
        after = [j for j in range(i, min(count, i + LEAK_SPAN)) if outlines(j) is not None]
        pairs = [(a, b) for a in before[:2] for b in after[:2]]
        return max((leak_match(np, outlines(a), outlines(b)) for a, b in pairs), default=1.0)

    added, skipped = [], []
    bright = np.flatnonzero(lift >= LEAK_FLOOR)
    for run in np.split(bright, np.flatnonzero(np.diff(bright) > 1) + 1):
        if time.monotonic() > deadline:
            raise TimeoutError
        if not len(run) or run[0] < 3 or run[-1] > count - 4:
            continue
        first = last = peak = int(run[lift[run].argmax()])
        if lift[peak] < LEAK_LIFT:
            continue
        while lift[first - 1] >= lift[peak] / 2:
            first -= 1
        while lift[last + 1] >= lift[peak] / 2:
            last += 1
        if last - first >= LEAK_FRAMES:
            continue
        window = range(max(3, first - LEAK_MARGIN), min(count - 4, last + 1 + LEAK_MARGIN) + 1)
        links = {i: link(i) for i in window if outlines(i) is not None}
        cut = min(links, key=links.get, default=None)
        if cut is None or links[cut] >= LEAK_CUT:
            continue
        here = [c for c in cut_frames if c in window]
        # A detected cut stays if it is a frame off, or in the plain frames just before.
        start = cut
        while start > window[0] and outlines(start - 1) is None:
            start -= 1
        same = [c for c in here if start - 1 <= c <= cut + 1]
        cut = min(same, key=lambda c: abs(c - cut), default=cut)
        weak = [
            c
            for c in here
            if c != cut
            and c not in keep
            and not at_flash(c, flash_events)
            and links.get(c, 1.0) > LEAK_REAL
        ]
        if cut not in here and not at_flash(cut, flash_events):
            if any(abs(c - cut) <= SAME_CUT_FRAMES for c in set(here) - set(weak)):
                continue  # Two cuts for one: which is right is unclear.
            added.append(cut)
        skipped += weak
    return added, skipped


def blur_strength(np, blurred, sharp):
    """The vertical Gaussian sigma, in pixels of a 720 px wide picture, that leaves `sharp` with
    the vertical detail of `blurred`. The two frames may differ by some camera motion."""
    # Captions, usually in the lower part, stay sharp and would hide some of the blur.
    blurred, sharp = (frame[: frame.shape[0] * 7 // 10] for frame in (blurred, sharp))
    target = np.abs(np.diff(blurred, axis=0)).mean()
    sigma = 0.0
    while sigma < 8:
        sigma += 0.05
        reach = math.ceil(3 * sigma)
        kernel = np.exp(-(np.arange(-reach, reach + 1) ** 2) / (2 * sigma**2))
        kernel /= kernel.sum()
        padded = np.pad(sharp, ((reach, reach), (0, 0)), mode="edge")
        smooth = sum(k * padded[i : i + len(sharp)] for i, k in enumerate(kernel))
        if np.abs(np.diff(smooth, axis=0)).mean() <= target:
            break
    return sigma * 720 / sharp.shape[1]


def reference_audio(np, path, directory, deadline, *, limit=120.1, start=0.0, seconds=120):
    """Mono float samples at beats.SR of the first audio stream's `seconds` from `start` (the
    first 120 s by default), or None."""
    import video_render as render  # The renderer imports modules that import this one.

    _, audio, _ = render.probe(path, directory, deadline, limit=limit)
    if not audio:
        return None
    raw = render.tool(
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file",
            *(["-ss", f"{start:.3f}"] if start else []),
            "-i",
            str(path),
            "-map",
            f"0:{audio['index']}",
            "-t",
            f"{seconds:g}",
            "-ac",
            "1",
            "-ar",
            str(beats.SR),
            "-f",
            "f32le",
            "-",
        ],
        directory,
        "pacing-audio",
        deadline,
        AUDIO_SECONDS,
        AUDIO_LIMIT,
        temp_budget=AUDIO_LIMIT + 16 * 1024 * 1024,
    )
    return np.frombuffer(raw[: len(raw) // 4 * 4], np.float32)


def detect_more(path, directory, deadline, timings, scdet_cuts, duration):
    """(detected cut frames, detector name, rhythm, flashes, blurs, plain black, cut times, those
    that slots skip) with the optional NumPy extra."""
    import camera_motion  # Imports reference_jobs, which routes analyses to this module.

    np = camera_motion.numpy()
    if np is None:
        return [], "unavailable", None, [], [], [], merged_cuts(scdet_cuts, [], duration), []
    # The camera-motion detector finds the dark and similar-looking cuts scdet misses.
    started = time.monotonic()
    frames = camera_motion.decode(path, directory, deadline)
    detected = camera_motion.cut_frames(np, frames, deadline)
    cuts = [round(t * 30) for t in merged_cuts(scdet_cuts, detected, duration)]
    flash_events = flashes(
        frames.mean(axis=(1, 2)).tolist(), frames.std(axis=(1, 2)).tolist(), cuts
    )
    # The flashes stay as they are: only cuts away from them are added or moved.
    if hidden := hidden_cuts(np, frames, cuts, flash_events, deadline):
        detected = sorted([*detected, *hidden])
        cuts = sorted([*cuts, *hidden])
    detected = centred_cuts(np, frames, detected, cuts, flash_events, deadline)
    # On the last frame there is nothing to compare a cut with: only scdet's stay there.
    detected = [
        cut
        for cut in detected
        if cut < len(frames) - 1 or any(abs(t * 30 - cut) <= SAME_CUT_FRAMES for t in scdet_cuts)
    ]
    cut_times = merged_cuts(scdet_cuts, detected, duration)
    doubles = double_cuts(np, frames, cut_times, duration, flash_events)
    cuts = [round(t * 30) for t in cut_times if t not in doubles]
    blur_events = blurs(np, frames, cuts, flash_events, deadline)
    blacks = black_parts([float((frame <= BLACK_LEVEL).mean()) for frame in frames])
    # Last, so that it changes none of the above.
    times = {math.floor(t * 30 + 0.5): t for t in cut_times if t not in doubles}
    blurred = [event.cut_frame for event in blur_events]
    added, skipped = leak_cuts(np, frames, list(times), blurred, flash_events, deadline)
    if len(added) > len(skipped) and len(times) + len(added) - len(skipped) >= beats.MAX_SLOTS:
        added, skipped = [], []  # More cuts could make a 61st slot.
    detected = sorted([*detected, *added])
    cut_times = sorted([*cut_times, *(cut / 30 for cut in added)])
    doubles = sorted([*doubles, *(times[cut] for cut in skipped)])
    del frames
    timings.detector_seconds = round(time.monotonic() - started, 3)
    started = time.monotonic()
    samples = reference_audio(np, path, directory, deadline)
    rhythm = beats.analyze(np, samples) if samples is not None and len(samples) else None
    timings.rhythm_seconds = round(time.monotonic() - started, 3)
    return (
        detected,
        "camera-motion-cuts-v2",
        rhythm,
        flash_events,
        blur_events,
        blacks,
        cut_times,
        doubles,
    )


def pipeline(current_source, directory, stop, deadline):
    directory.mkdir(parents=True, exist_ok=False)
    engine._control.stop = stop
    began = time.monotonic()
    try:
        color.guard(stop, deadline)
        path = current_source["path"]
        if color.digest(path, stop, deadline) != current_source["identity"].media_sha256:
            raise ReferenceError(409, "source_changed", "The retained reference has changed.")
        ffmpeg, versions, video, duration, metadata = color.inspect_video(path, directory, deadline)
        ratio = min(1, 320 / max(video["width"], video["height"]))
        width, height = [max(2, int(video[key] * ratio) // 2 * 2) for key in ("width", "height")]
        filters = (
            f"setpts=PTS-STARTPTS,scale={width}:{height}:flags=area:"
            f"in_color_matrix={color.matrix(metadata)}:"
            f"in_range={'full' if metadata.color_range == 'pc' else 'limited'},"
            f"format=yuv420p{color.to_bt709(metadata)},"
            "metadata=mode=delete,scdet=threshold=10:sc_pass=0,"
            "metadata=mode=print:file=-:direct=1"
        )
        result = engine.run_command(
            [
                ffmpeg,
                "-hide_banner",
                "-v",
                "error",
                "-xerror",
                "-abort_on",
                "empty_output",
                "-nostdin",
                "-threads",
                "1",
                "-filter_threads",
                "1",
                "-protocol_whitelist",
                "file",
                "-noautorotate",
                "-i",
                str(path),
                "-map",
                f"0:{video['index']}",
                "-an",
                "-sn",
                "-dn",
                "-vf",
                filters,
                "-fps_mode",
                "passthrough",
                "-f",
                "null",
                "-",
            ],
            directory,
            "pacing-detector",
            deadline,
            90,
            output_limit=OUTPUT_LIMIT,
            temp_budget=TEMP_BUDGET,
        )
        if result.returncode:
            raise engine.RetrievalFailure("decode_failed", "Consecutive-frame decoding failed.")
        scdet_cuts, count = parse_detector(result.stdout, duration, stop, deadline)
        timings = Timings(scdet_seconds=round(time.monotonic() - began, 3))
        color.guard(stop, deadline)
        detected, detector, rhythm, flash_events, blur_events, blacks, cuts, doubles = detect_more(
            path, directory, deadline, timings, scdet_cuts, duration
        )
        logger.info(
            "Pacing: %d scdet cuts, %d detected, %d shots; rhythm %s; scdet %.2f s, "
            "detector %.2f s, rhythm %.2f s",
            len(scdet_cuts),
            len(detected),
            len(cuts) + 1,
            "clear" if rhythm and rhythm.clear else "not clear",
            timings.scdet_seconds,
            timings.detector_seconds,
            timings.rhythm_seconds,
        )
        if color.digest(path, stop, deadline) != current_source["identity"].media_sha256:
            raise ReferenceError(409, "source_changed", "Reference bytes changed during analysis.")
        boundaries = [0, *cuts, duration]
        shots = [
            Shot(start_seconds=a, end_seconds=b, duration_seconds=b - a)
            for a, b in zip(boundaries, boundaries[1:])
        ]
        lengths = [shot.duration_seconds for shot in shots]
        return current_source, Blueprint(
            analyzed_at=projects.now(),
            source=current_source["identity"],
            tool_versions=versions,
            duration_seconds=duration,
            video_stream_index=video["index"],
            processing_width=width,
            processing_height=height,
            successful_frames=count,
            method=(
                "Consecutive decoded frames; normalized PTS; area resize, aspect preserved "
                "within even-pixel rounding, no crop; YUV420P; scdet threshold=10 sc_pass=0"
            ),
            candidate_cut_timestamps=cuts,
            estimated_cut_count=len(cuts),
            shot_count=len(shots),
            shots=shots,
            mean_shot_seconds=statistics.mean(lengths),
            median_shot_seconds=statistics.median(lengths),
            cuts_per_minute=len(cuts) * 60 / duration,
            color_metadata=metadata,
            interpretation_limits=LIMITS,
            scdet_cut_timestamps=scdet_cuts,
            detected_cut_frames=detected,
            cut_detector=detector,
            rhythm=rhythm,
            timings=timings,
            flashes=flash_events,
            blurs=blur_events,
            double_cut_timestamps=doubles,
            blacks=blacks,
        )
    except TimeoutError:
        raise engine.RetrievalFailure(
            "timeout", "Pacing cut detection exceeded its time bound."
        ) from None
    except engine.ProcessCleanupError:
        raise engine.RetrievalFailure(
            "cleanup_failure",
            "Owned pacing processing is unconfirmed stopped; staging retained.",
            False,
        ) from None
    except engine.ProbeInterrupted:
        raise engine.RetrievalFailure("interrupted", "Pacing analysis was interrupted.") from None
    except engine.SizeLimit:
        raise engine.RetrievalFailure(
            "temporary_size_limit", "Pacing staging exceeded 2 MiB."
        ) from None
    except engine.ToolOutputError:
        raise engine.RetrievalFailure(
            "detector_output_invalid",
            "Detector output is malformed, incomplete or exceeds its 1 MiB cap.",
        ) from None
    except ReferenceError as exc:
        raise engine.RetrievalFailure(exc.code, exc.message) from None
    except (ValueError, TypeError, KeyError, IndexError, UnicodeError):
        raise engine.RetrievalFailure(
            "detector_output_invalid", "Detector output could not be verified."
        ) from None
    finally:
        engine._control.stop = None

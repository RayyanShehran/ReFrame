"""Bounded visible-text tracking; never substitutes speech for visible reference words."""

import csv
import hashlib
import io
import json
import logging
import math
import shutil
import statistics
import time
from collections import Counter, deque
from contextlib import contextmanager
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from itertools import islice
from pathlib import Path

import caption_appearance as appearance
import caption_ocr as ocr
import caption_readings
import captions
import color_analysis as color
import font_assets as fonts
import font_match as match
import frame_preview
import framing
import handwriting_ocr as handwriting
import local_vision
import reference_engine as engine
import reference_motion as motion
import video_render as render
from references import ReferenceError

logger = logging.getLogger(__name__)

METHOD = "visible-tsv-adaptive-v22"
MAX_READS = 600
MAX_APPEARANCES = 8
TOTAL_SECONDS = 300
# Reading stops 20 s before the captions are due; these keep time for the steps after that.
CUE_SECONDS = 2  # a caption begun in time may finish
SOURCE_CHECK_SECONDS = 5  # the last check of the reference file, after the final step
# Accurate captions (optional local vision model): model reads per video, extra confirmation
# reads, and their own time on top of TOTAL_SECONDS, so main's stages keep their budget.
VISION_READS = 120
VISION_CONFIRMS = 40
VISION_SECONDS = 300
VISION_OFFSET = 8  # a confirmation read about 0.25 s later
VISION_CUE_SECONDS = 90  # time kept to style (font-fit) the captions the model adds
VISION_DEFAULT_LINE = match.Rectangle(x=0.1, y=0.72, width=0.8, height=0.06)


def time_budget():
    """The caption read's time limit: main's, plus the vision model's when the mode is on."""
    return TOTAL_SECONDS + (VISION_SECONDS if local_vision.enabled() else 0)


@dataclass
class Detection:
    text: str
    rectangle: match.Rectangle
    confidence: float
    ink: str = "#FFFFFF"
    sample_text: str | None = None
    sample_rectangle: match.Rectangle | None = None
    glyph_height: float | None = None
    minimum_confidence: float = 100.0
    sharpness: float = 0.0
    frame_index: int | None = None
    recognizer: str = "tesseract"
    needs_review: bool = False


def parse(raw, width, height, uncertain=None):
    try:
        reader = csv.DictReader(
            io.StringIO(raw.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE
        )
        required = {
            "level",
            "page_num",
            "block_num",
            "par_num",
            "line_num",
            "word_num",
            "left",
            "top",
            "width",
            "height",
            "conf",
            "text",
        }
        if not reader.fieldnames or set(reader.fieldnames) != required:
            raise ValueError("Missing detector columns")
        rows = list(reader)
        if not rows or int(rows[0]["level"]) != 1:
            raise ValueError("Missing detector page")
        if len(rows) > 2048:
            raise ValueError("Too many words")
        groups, line_boxes = {}, {}
        for row in rows:
            if int(row["level"]) == 4:
                x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
                if not (
                    0 <= x < width
                    and 0 <= y < height
                    and 0 < w <= width - x
                    and 0 < h <= height - y
                ):
                    raise ValueError("Invalid line geometry")
                line_boxes[tuple(int(row[k]) for k in ("block_num", "par_num", "line_num"))] = (
                    x,
                    y,
                    x + w,
                    y + h,
                )
            if int(row["level"]) != 5 or not row["text"].strip():
                continue
            confidence = float(row["conf"])
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            if (
                not math.isfinite(confidence)
                or not -1 <= confidence <= 100
                or not 0 <= x < width
                or not 0 <= y < height
                or not 0 < w <= width - x
                or not 0 < h <= height - y
            ):
                raise ValueError("Invalid word geometry")
            key = tuple(int(row[k]) for k in ("block_num", "par_num", "line_num"))
            groups.setdefault(key, []).append((row["text"].strip(), x, y, w, h, confidence))
        detections = []
        for key, words in groups.items():
            text = " ".join(word[0] for word in words)
            confidence = sum(word[5] for word in words) / len(words)
            # This is a heuristic rejection rule, not a calibrated confidence threshold.
            x, y = min(w[1] for w in words), min(w[2] for w in words)
            right, bottom = max(w[1] + w[3] for w in words), max(w[2] + w[4] for w in words)
            x, y, right, bottom = line_boxes.get(key, (x, y, right, bottom))
            if confidence < 35 or sum(c.isalnum() for c in text) < 2:
                if (
                    10 <= confidence < 35
                    and (bottom - y) / height >= 0.025
                    and (right - x) / width >= 0.15
                    and y / height > 0.2
                ):
                    if uncertain is None:
                        raise ReferenceError(
                            422, "caption_unreadable", "Visible text needs review."
                        )
                    uncertain.append(
                        match.Rectangle(
                            x=x / width,
                            y=y / height,
                            width=(right - x) / width,
                            height=(bottom - y) / height,
                        )
                    )
                continue
            if (bottom - y) / height < 0.015 or (right - x) / width < 0.035:
                continue
            if len(detections) >= 32:
                raise ReferenceError(
                    413, "caption_region_limit", "Too much visible text needs review."
                )
            captions.Cue(start=0.0, end=1.0, text=text)
            sample = max(
                (word for word in words if 4 <= len(word[0]) <= 12),
                key=lambda word: len(word[0]),
                default=None,
            )
            detections.append(
                Detection(
                    text,
                    match.Rectangle(
                        x=x / width,
                        y=y / height,
                        width=(right - x) / width,
                        height=(bottom - y) / height,
                    ),
                    confidence,
                    minimum_confidence=min(
                        word[5] for word in words if any(c.isalnum() for c in word[0])
                    ),
                    sample_text=sample[0] if sample else None,
                    sample_rectangle=match.Rectangle(
                        x=sample[1] / width,
                        y=sample[2] / height,
                        width=sample[3] / width,
                        height=sample[4] / height,
                    )
                    if sample
                    else None,
                )
            )
        return detections
    except (KeyError, TypeError, ValueError, UnicodeError):
        raise ReferenceError(
            422, "ocr_output_invalid", "Visible text could not be read safely."
        ) from None


def merge_readings(detections, candidates):
    result = list(detections)
    for candidate in candidates:
        c = candidate.rectangle
        overlaps = []
        for i, found in enumerate(result):
            r = found.rectangle
            intersection = max(0.0, min(r.x + r.width, c.x + c.width) - max(r.x, c.x)) * max(
                0.0, min(r.y + r.height, c.y + c.height) - max(r.y, c.y)
            )
            if intersection / (r.width * r.height + c.width * c.height - intersection) >= 0.5:
                overlaps.append(i)
        if not overlaps:
            result.append(candidate)
        elif any(
            reliable_wording(result[i])
            and len(word_key(result[i].text)) > len(word_key(candidate.text))
            and not wording_conflicts(candidate.text, result[i].text)
            for i in overlaps
        ):
            continue
        elif candidate.confidence > max(result[i].confidence for i in overlaps):
            result = [d for i, d in enumerate(result) if i not in overlaps]
            result.append(candidate)
    return result


def partial_reappearance(previous, current):
    before, after = word_key(previous.text), word_key(current.text)
    return (
        len(after) < len(before)
        and before[: len(after)] == after
        and abs(previous.rectangle.y - current.rectangle.y) < 0.025
        and overlaps_line(previous.rectangle, current.rectangle)
    )


def normalized_ink(ink):
    rgb = tuple(int(ink[i : i + 2], 16) for i in (1, 3, 5))
    return tuple(v / max(1, max(rgb)) for v in rgb)


def glyph_color(image, rectangle):
    x, y = round(rectangle.x * image.width), round(rectangle.y * image.height)
    right, bottom = (
        round((rectangle.x + rectangle.width) * image.width),
        round((rectangle.y + rectangle.height) * image.height),
    )
    raw = image.crop((x, y, right, bottom)).convert("RGB").tobytes()
    pixels = [tuple(raw[i : i + 3]) for i in range(0, len(raw), 3)]
    peak = max((max(p) for p in pixels), default=0)
    if peak < 4:
        return None
    bright = [p for p in pixels if max(p) >= peak * 0.8]
    chromatic = [p for p in bright if max(p) - min(p) > max(2, peak * 0.25)]
    return appearance.hex_color(
        Counter(chromatic if len(chromatic) >= 20 else bright).most_common(1)[0][0]
    )


def same(a, b):
    if a is None or b is None:
        return a is b
    return (
        a.text.count("\n") == b.text.count("\n")
        and (
            word_key(a.text) == word_key(b.text)
            or not (reliable_wording(a) and reliable_wording(b))
            and SequenceMatcher(None, a.text.casefold(), b.text.casefold()).ratio() >= 0.85
        )
        and abs(a.rectangle.y - b.rectangle.y) < 0.08
        and abs(a.rectangle.x - b.rectangle.x) < 0.08
        and math.dist(normalized_ink(a.ink), normalized_ink(b.ink)) <= 0.4
    )


def dominant(rows, ignored):
    eligible = [
        d
        for d in rows
        if d.text not in ignored and not d.text.startswith("@") and "http" not in d.text.lower()
    ]
    selected = max(eligible, key=lambda d: d.rectangle.height * len(d.text), default=None)
    if selected is None:
        return None
    r = selected.rectangle
    lines = [selected]
    for d in sorted(eligible, key=lambda d: abs(d.rectangle.y - r.y)):
        if d is selected:
            continue
        c = d.rectangle
        if (
            1 / 3 <= c.height / r.height <= 3.0
            and (
                abs(c.x + c.width / 2 - r.x - r.width / 2) < 0.08
                or (
                    math.dist(normalized_ink(d.ink), normalized_ink(selected.ink)) <= 0.4
                    and reliable_wording(d)
                    and reliable_wording(selected)
                )
            )
            and all(abs(c.y - line.rectangle.y) > r.height * 0.5 for line in lines)
            and any(
                abs(c.y - line.rectangle.y) <= max(c.height, line.rectangle.height) * 4.0
                for line in lines
            )
        ):
            lines.append(d)
    if len(lines) > 3:
        raise ReferenceError(
            422, "caption_region_limit", "More than three caption lines need review."
        )
    lines.sort(key=lambda d: d.rectangle.y)
    text = "\n".join(d.text for d in lines)
    captions.Cue(start=0.0, end=1.0, text=text)
    left = min(d.rectangle.x for d in lines)
    top = min(d.rectangle.y for d in lines)
    right = max(d.rectangle.x + d.rectangle.width for d in lines)
    bottom = max(d.rectangle.y + d.rectangle.height for d in lines)
    return replace(
        selected,
        text=text,
        rectangle=match.Rectangle(x=left, y=top, width=right - left, height=bottom - top),
        minimum_confidence=min(d.minimum_confidence for d in lines),
        needs_review=any(d.needs_review for d in lines),
        recognizer="trocr" if all(d.recognizer == "trocr" for d in lines) else "tesseract",
        glyph_height=selected.glyph_height or selected.rectangle.height,
        sample_text=selected.sample_text or selected.text[:80],
        sample_rectangle=selected.sample_rectangle or selected.rectangle,
    )


def consolidate(observations):
    """Choose an actually observed block, never synthesize words from plausible sentences."""
    rows = list(observations)
    for i in range(1, len(rows) - 1):
        before, current, after = rows[i - 1][1], rows[i][1], rows[i + 1][1]
        if (
            before
            and after
            and same(before, after)
            and current
            and (
                same(current, before)
                or (
                    current.text in before.text
                    and abs(current.rectangle.y - before.rectangle.y) < 0.1
                )
            )
        ):
            rows[i] = (rows[i][0], before)
    start = 0
    while start < len(rows):
        end = start + 1
        while end < len(rows) and same(rows[start][1], rows[end][1]):
            end += 1
        readings = [d for _, d in rows[start:end] if d is not None]
        if readings:
            counts = Counter(d.text for d in readings)
            winner = max(
                readings,
                key=lambda d: (
                    reliable_wording(d),
                    d.recognizer == "trocr" and not d.needs_review,
                    counts[d.text],
                    d.confidence,
                    d.sharpness,
                ),
            )
            rows[start:end] = [(f, winner) for f, _ in rows[start:end]]
        start = end
    return rows


def track(read, frames, ignored, *, boundaries=None, absence=None, verified_absence=None):
    known = {}

    def observe(frame):
        detected = dominant(read(frame), ignored)
        known[frame] = detected
        return detected

    first_pass = []
    for f in frames:
        try:
            first_pass.append((f, observe(f)))
        except UnreadablePicture:
            continue
    observations = consolidate(first_pass)

    def refine(left, a, right, b):
        if same(a, b):
            if right - left <= 2:
                return []
            middle = (left + right) // 2
            try:
                detected = observe(middle)
            except UnreadablePicture:
                return []
            if same(detected, a):
                return []
            return refine(left, a, middle, detected) + refine(middle, detected, right, b)
        if right - left <= 1:
            return [(right, b)]
        middle = (left + right) // 2
        try:
            detected = observe(middle)
        except UnreadablePicture:
            return [(right, b)]  # the change is certain only at the next picture that was read
        if same(detected, a):
            detected = a
        elif same(detected, b):
            detected = b
        return refine(left, a, middle, detected) + refine(middle, detected, right, b)

    refined = [observations[0]]
    try:
        intervals = list(zip(observations, observations[1:]))
        refinements = {}
        order = discovery_order(list(range(len(intervals))))
        # Observed changes first: probing unchanged intervals must not starve boundary refinement.
        changed = {i for i in order if not same(intervals[i][0][1], intervals[i][1][1])}
        for i in [i for i in order if i in changed] + [i for i in order if i not in changed]:
            (left, a), (right, b) = intervals[i]
            refinements[i] = refine(left, a, right, b)
        for i in range(len(intervals)):
            refined.extend(refinements[i])
    except engine.ProbeTimeout:
        # Unknown frames are not absence: keep only completed pixel observations for review.
        refined = []
        for frame, detected in consolidate(sorted(known.items())):
            if not refined or not same(refined[-1][1], detected):
                refined.append((frame, detected))
    if boundaries is not None:
        observed = sorted(known)
        for frame, _ in refined:
            left = max((f for f in observed if f < frame), default=frame)
            boundaries[frame] = (left / 30, frame / 30)
    if absence is not None:
        for (left, a), (right, b) in zip(sorted(known.items()), sorted(known.items())[1:]):
            if (
                a is None
                and b is None
                and right - left <= 15
                and (
                    verified_absence is None
                    or left in verified_absence
                    and right in verified_absence
                )
            ):
                if absence and absence[-1][1] == left / 30:
                    absence[-1] = (absence[-1][0], right / 30)
                else:
                    absence.append((left / 30, right / 30))
    # Refinement readings can fluctuate; use supported observed words without bridging absence.
    result = []
    for frame, detected in consolidate(refined):
        if not result or not same(result[-1][1], detected):
            result.append((frame, detected))
    return result


@contextmanager
def temporary(stage):
    stage.mkdir()
    safe = True
    try:
        yield stage
    except engine.ProcessCleanupError:
        safe = False
        raise
    except engine.RetrievalFailure as error:
        safe = error.cleanup_safe
        raise
    except ReferenceError as error:
        safe = error.code != "cleanup_failure"
        raise
    finally:
        if safe:
            expires = time.monotonic() + 2
            while True:
                try:
                    shutil.rmtree(stage)
                    break
                except PermissionError:
                    # Windows can retain a file briefly after confirmed owned-process exit.
                    if time.monotonic() < expires:
                        time.sleep(engine.POLL_SECONDS)
                        continue
                    raise ReferenceError(
                        500, "cleanup_failure", "Caption staging needs manual cleanup."
                    ) from None
                except OSError:
                    raise ReferenceError(
                        500, "cleanup_failure", "Caption staging needs manual cleanup."
                    ) from None


def reliable_wording(detection):
    # Ambiguous letter/digit readings are retained for review, never repaired by guessing.
    tokens = word_key(detection.text)
    return (
        not detection.needs_review
        and "\ufffd" not in detection.text
        and detection.minimum_confidence >= 75
        and sum(c.isalnum() for c in detection.text) >= 4
        and not all(t.isdigit() for t in tokens)
        and not any(t in {"1", "0", "|"} for t in tokens)
    )


def reliable_lines(block, cache, start):
    """An unreliable multi-line caption keeps the lines read reliably nearby at its place.

    Lines are judged separately, so one unreadable line ("1 Just want...") no longer drops the
    readable ones. Only actual nearby readings are kept; no line is invented or repaired.
    """
    lines = block.text.split("\n")
    if len(lines) < 2:
        return None
    kept = []
    for line in lines:
        good = [
            d
            for f, values in cache.items()
            if abs(f - start) <= 90
            for d in values
            if reliable_wording(d)
            and word_key(d.text) == word_key(line)
            and overlaps_line(d.rectangle, block.rectangle)
        ]
        if good:
            kept.append(max(good, key=lambda d: d.confidence))
    if not kept or len(kept) == len(lines):
        return None
    kept.sort(key=lambda d: d.rectangle.y)
    left = min(d.rectangle.x for d in kept)
    top = min(d.rectangle.y for d in kept)
    right = max(d.rectangle.x + d.rectangle.width for d in kept)
    bottom = max(d.rectangle.y + d.rectangle.height for d in kept)
    return replace(
        block,
        text="\n".join(d.text for d in kept),
        rectangle=match.Rectangle(x=left, y=top, width=right - left, height=bottom - top),
        minimum_confidence=min(d.minimum_confidence for d in kept),
        needs_review=False,
        recognizer="trocr" if all(d.recognizer == "trocr" for d in kept) else "tesseract",
    )


def glyph_mask(mask):
    import numpy as np
    from PIL import Image

    a = np.asarray(mask, dtype=np.uint8)
    h, w = a.shape
    parents = []
    boxes = []
    previous = []

    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    last_row = -2
    for y in np.flatnonzero(a.any(axis=1)):
        if y != last_row + 1:
            previous = []
        last_row = y
        row = a[y]
        edges = np.flatnonzero(np.diff(np.r_[False, row > 0, False])).tolist()
        current = []
        at = 0
        for left, right in zip(edges[::2], edges[1::2]):
            while at < len(previous) and previous[at][1] < left - 1:
                at += 1
            linked = []
            j = at
            while j < len(previous) and previous[j][0] <= right:
                linked.append(find(previous[j][2]))
                j += 1
            if linked:
                ident = linked[0]
                for other in linked[1:]:
                    if other != ident:
                        parents[other] = ident
                        b = boxes[other]
                        old = boxes[ident]
                        boxes[ident] = [
                            min(old[0], b[0]),
                            min(old[1], b[1]),
                            max(old[2], b[2]),
                            max(old[3], b[3]),
                        ]
                b = boxes[ident]
                boxes[ident] = [min(b[0], left), min(b[1], y), max(b[2], right), y + 1]
            else:
                if len(parents) >= 16384:
                    raise ReferenceError(
                        413,
                        "caption_region_limit",
                        "Caption component budget reached; review the reference.",
                    )
                ident = len(parents)
                parents.append(ident)
                boxes.append([left, y, right, y + 1])
            current.append((left, right, ident))
        previous = current
    removed = []
    for i, box in enumerate(boxes):
        if find(i) != i:
            continue
        x, y, right, bottom = box
        if bottom - y > h * 0.15 or right - x > w * 0.95:
            removed.append(box)
    clean = a.copy()
    # Reapply the original small glyphs after removing connected large scenery.
    for x, y, right, bottom in removed:
        clean[y:bottom, x:right] = 0
    for i, (x, y, right, bottom) in enumerate(boxes):
        if find(i) == i and (bottom - y <= h * 0.15 and right - x <= w * 0.95):
            clean[y:bottom, x:right] = a[y:bottom, x:right]
    return Image.fromarray(clean)


def color_masks(image):
    from PIL import ImageChops

    channels = image.convert("RGB").split()
    r, g, b = channels
    neutral = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 255 if v > 200 else 0)
    yield glyph_mask(neutral), "neutral"
    if neutral.histogram()[255] > image.width * image.height * 0.6:
        yield (
            glyph_mask(
                ImageChops.lighter(ImageChops.lighter(r, g), b).point(
                    lambda v: 255 if v < 55 else 0
                )
            ),
            "neutral-dark",
        )
    hue = image.convert("HSV").getchannel("H")
    bright = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > 130 else 0)
    for i in range(3):
        first, second = channels[(i + 1) % 3], channels[(i + 2) % 3]
        for foreground, background in [
            (channels[i], ImageChops.lighter(first, second)),
            (ImageChops.darker(first, second), channels[i]),
        ]:
            mask = ImageChops.darker(
                ImageChops.subtract(foreground, background).point(lambda v: 255 if v > 55 else 0),
                bright,
            )
            yield glyph_mask(mask), False
            histogram = ImageChops.darker(hue, mask).histogram()
            buckets = [sum(histogram[j : j + 16]) for j in range(0, 256, 16)]
            buckets[0] -= mask.histogram()[0]
            for k in sorted(range(16), key=lambda k: buckets[k], reverse=True)[:3]:
                if buckets[k] < 20:
                    continue
                yield (
                    glyph_mask(
                        ImageChops.darker(
                            mask, hue.point(lambda v: 255 if k * 16 <= v < (k + 1) * 16 else 0)
                        )
                    ),
                    True,
                )


def retry_crops(image, uncertain):
    """Two bounded native-resolution crops, retaining coordinates for timeline/style binding."""
    from PIL import ImageOps

    width, height = image.size
    candidates = []
    for mask, partitioned in islice(color_masks(image), 26):
        bands, start, last = [], None, None
        for y in range(height):
            box = mask.crop((0, y, width, y + 1)).getbbox()
            if box and box[2] - box[0] >= width * 0.04:
                if start is None:
                    start = y
                last = y
            elif start is not None and y - last > 4:
                bands.append((start, last + 1))
                start = last = None
        if start is not None:
            bands.append((start, last + 1))
        boxes = []
        for top, bottom in bands:
            # Bottom subtitles can start at ~0.95; only slivers at the very edge are skipped.
            if not 0.015 * height <= bottom - top <= 0.15 * height or top > 0.96 * height:
                continue
            box = mask.crop((0, top, width, bottom)).getbbox()
            if not box or not 0.06 * width <= box[2] - box[0] <= 0.95 * width:
                continue
            region = mask.crop((box[0], top, box[2], bottom))
            density = region.histogram()[255] / (region.width * region.height)
            runs, active = 0, False
            for x in range(region.width):
                present = bool(region.crop((x, 0, x + 1, region.height)).getbbox())
                if present and not active:
                    runs += 1
                active = present
            density_limit = 0.65
            if 0.02 <= density <= density_limit and runs >= 3 and region.width / region.height >= 3:
                boxes.append((box[0], top, box[2], bottom))
                candidates.append(
                    (
                        region.width
                        * min(runs, 40)
                        * (1 - density)
                        * (0.1 if box[0] <= width * 0.01 or box[2] >= width * 0.99 else 1)
                        * (0.5 if partitioned else 1),
                        mask,
                        boxes,
                        (box[0], top, box[2], bottom),
                        density >= 0.15 and runs >= 5,
                    )
                )
    if candidates:
        coverage = Counter()
        for score, candidate_mask, *_ in candidates:
            coverage[id(candidate_mask)] += score
        _, mask, boxes, _, _ = max(candidates, key=lambda row: coverage[id(row[1])])
    else:
        mask, boxes = None, []
    crops = []
    if boxes:
        # Preserve all lines in the selected block; up to three lines retain top-to-bottom ordering.
        best = max(boxes, key=lambda r: r[2] - r[0])
        near = [best]
        while True:
            connected = [
                r
                for r in boxes
                if r not in near
                and any(
                    max(r[3] - r[1], n[3] - n[1]) <= min(r[3] - r[1], n[3] - n[1]) * 3
                    and abs(r[1] - n[1]) <= max(r[3] - r[1], n[3] - n[1]) * 4
                    for n in near
                )
            ]
            if not connected:
                break
            near.extend(connected)
        box = (
            min(r[0] for r in near),
            min(r[1] for r in near),
            max(r[2] for r in near),
            max(r[3] for r in near),
        )
        lines = handwriting.line_crops(image, ImageOps.invert(mask.crop(box)), box)
        if lines:
            boxes = [
                (
                    round(r[0] * width),
                    round(r[1] * height),
                    round((r[0] + r[2]) * width),
                    round((r[1] + r[3]) * height),
                )
                for r, _ in lines
            ]
            box = (
                min(r[0] for r in boxes),
                min(r[1] for r in boxes),
                max(r[2] for r in boxes),
                max(r[3] for r in boxes),
            )
        margin = max(8, round(height * 0.01))
        box = (
            max(0, box[0] - margin),
            max(0, box[1] - margin),
            min(width, box[2] + margin),
            min(height, box[3] + margin),
        )
        crops.append((ImageOps.invert(mask.crop(box)), box, "eng+ara"))
    if crops:
        box = crops[0][1]
        crops.append((ImageOps.autocontrast(image.crop(box).convert("L")), box, "eng+ara"))
        # Wide sparse scenery (lit walls, posters) can outvote a small solid caption elsewhere;
        # offer the best solid-glyph band outside the chosen block as a third crop.
        solid = [
            row for row in candidates if row[4] and (row[3][3] <= box[1] or row[3][1] >= box[3])
        ]
        if solid:
            _, alternative_mask, _, alternative, _ = max(solid, key=lambda row: row[0])
            margin = max(8, round(height * 0.01))
            alternative = (
                max(0, alternative[0] - margin),
                max(0, alternative[1] - margin),
                min(width, alternative[2] + margin),
                min(height, alternative[3] + margin),
            )
            crops.append(
                (ImageOps.invert(alternative_mask.crop(alternative)), alternative, "eng+ara")
            )
        return crops
    elif uncertain:
        r = max(uncertain, key=lambda r: r.width * r.height)
        box = (
            max(0, int((r.x - 0.02) * width)),
            max(0, int((r.y - 0.02) * height)),
            min(width, int((r.x + r.width + 0.02) * width)),
            min(height, int((r.y + r.height + 0.02) * height)),
        )
        crops.append((ImageOps.autocontrast(image.crop(box).convert("L")), box, "eng+ara"))
    return crops[:2]


def map_crop_detection(detection, box, crop_size, factor, native_size):
    def map_rectangle(r):
        left = box[0] + (r.x * crop_size[0] - 16) / factor
        top = box[1] + (r.y * crop_size[1] - 16) / factor
        right = left + r.width * crop_size[0] / factor
        bottom = top + r.height * crop_size[1] / factor
        # Padding has no corresponding source pixels and cannot calibrate appearance.
        if not (box[0] <= left < right <= box[2] and box[1] <= top < bottom <= box[3]):
            return None
        return match.Rectangle(
            x=left / native_size[0],
            y=top / native_size[1],
            width=(right - left) / native_size[0],
            height=(bottom - top) / native_size[1],
        )

    rectangle = map_rectangle(detection.rectangle)
    if rectangle is None:
        return None
    sample = map_rectangle(detection.sample_rectangle) if detection.sample_rectangle else None
    detection.rectangle = rectangle
    detection.sample_rectangle = sample
    if sample is None:
        detection.sample_text = None
    return detection


class UnreadablePicture(Exception):
    """One reference picture could not be decoded; the others may still be readable."""


def frame_seek(video, index, last):
    """Input seek and filter for the first picture at or after index/30 s, but never after `last`,
    the start of the video's real last picture: below 30 fps the final steps come after it."""
    # 1 ms early, so that rounding cannot step over the last picture.
    at = min(index / 30, max(0.0, last - 0.001))
    try:
        start = float(video.get("start_time", "nan"))
    except (TypeError, ValueError):
        start = math.nan
    if math.isfinite(start) and start >= 0:
        # Absolute input timestamps avoid shifting the video when audio starts earlier.
        return ["-ss", str(start + at), "-seek_timestamp", "1"], "setpts=PTS-STARTPTS,"
    return [], f"setpts=PTS-STARTPTS,select='gte(t,{at:.6f})',trim=end_frame=1,"


def rgb(value):
    value = {"white": "#FFFFFF", "yellow": "#FFFF00"}.get(value, value)
    return tuple(int(value[i : i + 2], 16) for i in (1, 3, 5))


def same_ink(a, b):
    """Two caption styles plausibly share one lettering ink (OCR samples vary a few levels)."""
    return math.dist(rgb(a.color), rgb(b.color)) < 100


def harmonize(cues):
    """One robust style per lettering group: noisy per-cue fits must not vary font or size."""

    def same_lettering(group, b):
        # shortcut: color + height only, no stroke features; add stroke width if groups merge.
        a = cues[group[0]].appearance.style
        # The running median, not the first member, so an early outlier cannot split a group.
        size = statistics.median(cues[i].appearance.style.size_percent for i in group)
        return same_ink(a, b) and (max(size, b.size_percent) <= 2.2 * min(size, b.size_percent))

    groups = []
    for i, cue in enumerate(cues):
        style = cue.appearance and cue.appearance.style
        if not style or style.font_origin != "assisted" or style.size_percent is None:
            continue  # Manual or styleless cues keep exactly what the user saved.
        group = next((g for g in groups if same_lettering(g, style)), None)
        if group is None:
            groups.append([i])
        else:
            group.append(i)
    result = list(cues)
    for group in groups:
        styles = [cues[i].appearance.style for i in group]
        # "default" means no font was fitted for that cue; any fitted font in the group wins.
        fonts_used = Counter(s.font for s in styles if s.font != "default") or Counter(
            s.font for s in styles
        )
        # Per-channel median: OCR ink samples differ by a few levels within one lettering.
        ink = "#" + "".join(
            f"{round(statistics.median(rgb(s.color)[c] for s in styles)):02X}" for c in range(3)
        )
        font = fonts_used.most_common(1)[0][0]
        # Each size was calibrated to its own font's glyph height, so only same-font sizes apply.
        size = statistics.median(s.size_percent for s in styles if s.font == font)
        model = min(
            (cues[i].appearance for i in group if cues[i].appearance.style.font == font),
            key=lambda a: abs(a.style.size_percent - size),
        )
        outline = [s.outline_percent for s in styles if s.outline_percent is not None]
        for i in group:
            own = cues[i].appearance.style
            style = model.style.model_copy(
                update={
                    "size_percent": size,
                    "color": ink,
                    "outline_percent": statistics.median(outline) if outline else None,
                    # Placement stays per cue; only the lettering is shared.
                    **{
                        k: getattr(own, k)
                        for k in ("horizontal", "vertical", "alignment", "placement")
                    },
                }
            )
            result[i] = cues[i].model_copy(
                update={
                    "appearance": cues[i].appearance.model_copy(
                        update={"style": style, "font_binding": model.font_binding}
                    )
                }
            )
    return result


def picture_areas(project_id, settings, canvas, directory, stop, deadline):
    """Each sequence slot's visible picture as normalized (left, top, width, height) of canvas."""
    import clip_library
    import sequence

    videos, areas = {}, []
    for slot in sequence.read(project_id).sequence.slots:
        if slot.clip_id is None:
            continue  # Unassigned slots render no picture to place captions in.
        if slot.clip_id not in videos:
            path, _ = clip_library.source(project_id, slot.clip_id, stop=stop, deadline=deadline)
            videos[slot.clip_id] = render.probe(
                path, directory, deadline, temp_budget=16 * 1024 * 1024
            )[0]
        _, scale, _, final, _ = framing.transform(
            videos[slot.clip_id], settings, slot, canvas=canvas
        )
        # Fit pads a centered picture; Fill crops to cover the whole canvas.
        w, h = (min(1.0, s / c) if final.startswith("pad") else 1.0 for s, c in zip(scale, canvas))
        area = ((1 - w) / 2, (1 - h) / 2, w, h)
        areas.append((slot.output_start_frame / 30, slot.output_end_frame / 30, area))
    return areas


def into_picture(cue, style, areas):
    """The active picture showing `cue`; with a style, maps its reference placement into it."""
    # shortcut: the slot at the cue midpoint wins; split cues that span a cut if needed.
    middle = (cue.start + cue.end) / 2
    left, top, w, h = next(
        (a for start, end, a in areas if start <= middle < end), (0.0, 0.0, 1.0, 1.0)
    )
    if style is not None and style.horizontal is not None:
        style.horizontal = left + style.horizontal * w
    if style is not None and style.vertical is not None:
        style.vertical = top + style.vertical * h
    return left, top, w, h


def fit_review_width(project_id, cues, directory, stop, deadline):
    """Saved-track preparation: one style per lettering group, reference placement mapped into
    the active picture of the slot showing each cue, and widths fitted inside that picture."""
    source = render.footage.source(project_id, stop, deadline)
    video, _, _ = render.probe(source["path"], directory, deadline, temp_budget=16 * 1024 * 1024)
    settings = framing.read(project_id).settings
    _, canvas, _ = framing.geometry(video, settings)
    areas = picture_areas(project_id, settings, canvas, directory, stop, deadline)
    widths = {}

    def sample(name, cue, style, binding, text):
        """Ink box of `text` at size 10 on a 256-pixel high canvas, anchored at its middle."""
        with temporary(directory / name) as stage:
            prepared = fonts.prepare(project_id, binding, [cue], stage, deadline)
            box, _ = appearance.render_sample(
                style.model_copy(
                    update={
                        "size_percent": 10.0,
                        "color": "white",
                        "outline_percent": 0.0,
                        "shadow_percent": 0.0,
                        "horizontal": 0.5,
                        "vertical": 0.5,
                    }
                ),
                binding,
                text,
                4096,
                256,
                stage,
                prepared,
                deadline,
                with_mask=False,
            )
            return box

    result = []
    for i, cue in enumerate(harmonize(cues)):
        appearance_value = cue.appearance or captions.Appearance(
            style=captions.Style(), font_binding=fonts.Binding()
        )
        style = appearance_value.style.model_copy(deep=True)
        if style.font_origin == "assisted" and style.outline_percent is None:
            style.outline_percent = 0.0
        binding = appearance_value.font_binding or fonts.selected(project_id, style.font)
        appearance_value = appearance_value.model_copy(update={"font_binding": binding})
        if style.font != binding.choice:
            raise ReferenceError(
                422, "caption_font_unavailable", "Caption style and font identity do not match."
            )
        longest = max(cue.text.split("\n"), key=len)
        key = (appearance_value.font_binding.sha256, longest)
        if key not in widths:
            if len(widths) >= 24:
                raise ReferenceError(
                    413, "caption_appearance_limit", "Caption width calibration reached its bound."
                )
            widths[key] = sample(f"review-width-{i}", cue, style, binding, longest)[2]
        size = style.size_percent or {"small": 3.5, "medium": 5.0, "large": 7.0}[style.size]
        left, top, w, h = 0.0, 0.0, 1.0, 1.0
        if style.font_origin == "assisted" and cue.appearance:
            left, top, w, h = into_picture(cue, style, areas)
        anchor = (style.horizontal if style.horizontal is not None else 0.5) - left
        available = {"left": w - anchor, "right": anchor, "center": 2 * min(anchor, w - anchor)}[
            style.alignment
        ]
        if available <= 0:
            raise ReferenceError(
                422, "caption_appearance_limit", "Move the caption anchor inside the output canvas."
            )
        block, width = None, widths[key]
        if h < 1 and style.vertical is not None:  # Bars above and below: every line counts.
            block = sample(f"review-height-{i}", cue, style, binding, cue.text)
            width = max(width, block[2])
        style.size_percent = fit_width(max(0.5, size), width, min(0.9 * w, available), canvas)
        if block:
            fit_height(style, block, top, h)
        result.append(
            cue.model_copy(
                update={"appearance": appearance_value.model_copy(update={"style": style})}
            )
        )
    return result


def handwriting_progress(stage, names):
    progress = stage / "progress.json"
    if not progress.is_file():
        return {"results": [], "engine": ""}
    if progress.stat().st_size > 128 * 1024:
        raise ReferenceError(422, "ocr_output_invalid", "Handwriting progress exceeds its bound.")
    return validate_handwriting(progress.read_bytes(), names, allow_partial=True)


def run_handwriting(args, stage, names, deadline, stage_limit=70, *, persist=None):
    try:
        result = engine.run_command(
            args,
            stage,
            "caption-handwriting",
            deadline,
            stage_limit,
            output_limit=128 * 1024,
            temp_budget=16 * 1024 * 1024,
        )
    except (engine.ProbeTimeout, engine.ProbeInterrupted) as error:
        # Owned termination is confirmed before reading or persisting its checkpoint.
        payload = handwriting_progress(stage, names)
        if persist:
            persist(payload)
        if isinstance(error, engine.ProbeInterrupted):
            raise
        return payload, True
    if result.returncode:
        raise ReferenceError(
            503,
            "handwriting_unavailable",
            "Local handwriting reading failed. "
            "Run its explicit setup or continue without captions.",
        )
    payload = validate_handwriting(result.stdout, names)
    if persist:
        persist(payload)
    return payload, False


def cached_handwriting(project_id, namespace, stage, names, deadline):
    saved_results, saved_engine = [], ""
    for name in names:
        value = caption_readings.read(project_id, "handwriting", namespace, name)
        if value is not None:
            saved = validate_handwriting(value, [name])
            saved_results.extend(saved["results"])
            saved_engine = saved["engine"]
    cached_names = {row["name"] for row in saved_results}
    pending = [name for name in names if name not in cached_names]

    def persist(payload):
        for row in payload["results"]:
            value = json.dumps({"engine": payload["engine"], "results": [row]}).encode()
            caption_readings.save(project_id, "handwriting", namespace, row["name"], value)

    attempted = 0
    if pending and deadline - time.monotonic() <= 30:
        payload, timed_out = {"results": [], "engine": saved_engine}, True
    elif pending:
        attempted = len(pending)
        request = stage / "request.json"
        request.write_text(json.dumps(pending), encoding="utf-8")
        payload, timed_out = run_handwriting(
            [
                str(handwriting.executable()),
                str(Path(handwriting.__file__)),
                "recognize",
                str(request),
            ],
            stage,
            pending,
            deadline,
            persist=persist,
        )
    else:
        payload, timed_out = {"results": [], "engine": saved_engine}, False
    payload["results"].extend(saved_results)
    return payload, timed_out, attempted, len(saved_results)


def native_geometry(video):
    width, height = framing.display_dimensions(video)
    factor = min(1.0, 1920 / max(width, height))
    return tuple(max(2, math.floor(v * factor / 2) * 2) for v in (width, height))


def ink_size(glyph_height, sample_ink_height):
    """Caption size whose rendered ink matches the reference line's glyph height.

    The sample is the cue's own line rendered at size 10 on a 256-pixel canvas, so the ratio
    holds for its actual font and letters (libass ink per point differs by font: about 0.78 for
    Patrick Hand and 0.82 for DejaVu Sans, not the 0.67 a fixed 150x factor assumed)."""
    return min(15.0, max(2.0, 10 * glyph_height * 256 / sample_ink_height))


RAISED_MARKS = str.maketrans("", "", "'\"`‘’“”")


def letter_sample(text):
    """The line without apostrophes/quotation marks, for measuring rendered letter height.

    Some faces draw these above their ascenders (Patrick Hand's straight apostrophe adds 16%
    to the line's ink height), while reference lettering keeps them inside the letter band."""
    return text.translate(RAISED_MARKS).strip() or text


PRINTED_FACES = (fonts.Binding(), fonts.builtin("barlowcondensed-regular"))


def printed_face(boxes, aspect):
    """Bundled face whose rendered line proportions (width / ink height) match the observed."""
    return min(
        boxes, key=lambda choice: abs(math.log(boxes[choice][2] / boxes[choice][3] / aspect))
    )


def baseline_vertical(ink_bottom, size, box):
    """Bottom-centre anchor that puts rendered ink bottom on `ink_bottom` (fractions of height).

    `box` is the same line rendered at size 10 on a 256-pixel canvas anchored at its middle."""
    return min(1.0, max(0.0, ink_bottom + (128 - box[1] - box[3]) / 256 * size / 10))


def fit_height(style, box, top, height):
    """Keep all lines and their edge inside a picture with bars above and below: move them just
    enough, and shrink only lines that are taller than it. `box` is the cue's ink at size 10 on a
    256-pixel canvas anchored at its middle, widened here by the pixel it may be off."""
    above, below = (129 - box[1]) / 2560, (box[1] + box[3] - 127) / 2560
    edge = (style.outline_percent or 0) / 100
    under = edge + style.shadow_percent / 100
    room = height - edge - under
    style.size_percent = max(0.5, min(style.size_percent, room / (above + below)))
    highest = top + edge + above * style.size_percent
    lowest = top + height - under - below * style.size_percent
    style.vertical = min(1.0, max(highest, min(style.vertical, lowest)))


def fit_width(size, measured_width, fraction, canvas):
    width, height = canvas
    limit = 10 * fraction * width * 256 / (measured_width * height)
    fitted = max(0.5, min(size, limit))
    if measured_width * height / 256 * fitted / 10 > width * 0.96:
        raise ReferenceError(
            422,
            "caption_appearance_limit",
            "Caption text cannot fit this canvas within supported sizes. "
            "Correct or shorten the cue.",
        )
    return fitted


def glyph_similarity(a, b):
    mass = sum(a) + sum(b)
    if not mass:
        return 0.0
    try:
        import numpy as np
    except ImportError:
        return 2 * sum(map(min, a, b)) / mass
    length = min(len(a), len(b))
    return (
        2
        * int(
            np.minimum(
                np.frombuffer(a, dtype="uint8", count=length),
                np.frombuffer(b, dtype="uint8", count=length),
            ).sum()
        )
        / mass
    )


def visible_shape(image, rectangle, ink):
    """Match observed glyph pixels independently of a fresh word recognition."""
    import colorsys

    import numpy as np
    from PIL import Image

    x, y = round(rectangle.x * image.width), round(rectangle.y * image.height)
    right = round((rectangle.x + rectangle.width) * image.width)
    bottom = round((rectangle.y + rectangle.height) * image.height)
    crop = image.crop((x, max(0, y - 5), right, min(image.height, bottom + 5)))
    hsv = np.asarray(crop.convert("HSV"))
    rgb = tuple(int(ink[i : i + 2], 16) / 255 for i in (1, 3, 5))
    hue, saturation, _ = colorsys.rgb_to_hsv(*rgb)
    if saturation > 0.2:
        distance = np.abs(hsv[:, :, 0].astype(float) - hue * 255)
        mask = (np.minimum(distance, 255 - distance) < 16) & (hsv[:, :, 1] > 40)
    else:
        mask = hsv[:, :, 1] < 40
    # Relative contrast follows fades; zero/quantization-only pixels remain unknown.
    peak = float(np.quantile(hsv[:, :, 2][mask], 0.99)) if mask.any() else 0.0
    mask &= (peak >= 4) & (hsv[:, :, 2] > max(2, peak * 0.7))
    if mask.mean() > 0.65:
        mask[:] = False  # A broad background is not evidence of reusable lettering.
    return Image.fromarray((mask * 255).astype("uint8")).resize((128, 32)).convert("RGB").tobytes()


def read_tracked(index, read_frame, cache, signatures, prototypes):
    found = read_frame(index)
    cache[index] = (
        recover_lines(index, signatures.get(index, []), prototypes, found) if prototypes else found
    )
    return cache[index]


def remember_lines(index, signatures, readings, prototypes):
    for rectangle, shape in signatures:
        for d in readings:
            if (
                reliable_wording(d)
                and abs(d.rectangle.y - rectangle.y) < 0.025
                and 0.8 <= d.rectangle.width / rectangle.width <= 1.25
                and overlaps_line(d.rectangle, rectangle)
            ):
                prototypes.append((index, rectangle, shape, d))


def conflicting_reading(index, detected, conflicts):
    return any(
        abs(frame - index) <= 90
        and overlaps_line(old.rectangle, detected.rectangle)
        and word_key(old.text) == word_key(detected.text)
        for frame, old in conflicts
    )


def recover_lines(index, signatures, prototypes, fallback):
    recovered = []
    for rectangle, signature in signatures:
        candidates = [
            (f, d)
            for f, r, shape, d in prototypes
            if abs(f - index) <= 90
            and abs(rectangle.y - r.y) < 0.025
            and 0.8 <= rectangle.width / r.width <= 1.25
            and glyph_similarity(signature, shape) >= 0.9
        ]
        trusted = [(f, d) for f, d in candidates if reliable_wording(d)]
        if trusted:
            candidates = trusted
        model = [(f, d) for f, d in candidates if d.recognizer == "trocr"]
        if len({f for f, _ in model}) >= 2:
            candidates = model
        if candidates:
            counts = Counter(d.text for _, d in candidates)
            chosen = max(
                (d for _, d in candidates),
                key=lambda d: (reliable_wording(d), counts[d.text], d.confidence, d.sharpness),
            )
            conflicting = [
                d
                for d in fallback
                if overlaps_line(d.rectangle, rectangle)
                and reliable_wording(d)
                and wording_conflicts(d.text, chosen.text)
            ]
            if conflicting:
                # The same glyphs show the same text: an unstable OCR variant yields only to a
                # wording read on more frames (at least two); otherwise the frame keeps its own.
                def support(text):
                    return len({f for f, d in candidates if word_key(d.text) == word_key(text)})

                majority = support(chosen.text)
                if majority < 2 or majority <= max(support(d.text) for d in conflicting):
                    continue
            recovered = merge_readings(
                recovered,
                [
                    replace(
                        chosen,
                        rectangle=rectangle,
                        glyph_height=chosen.glyph_height or rectangle.height,
                        sample_rectangle=chosen.sample_rectangle,
                        sample_text=chosen.sample_text,
                        frame_index=chosen.frame_index if chosen.sample_rectangle else index,
                    )
                ],
            )
    if not recovered:
        return fallback
    return recovered + [
        d for d in fallback if not any(overlaps_line(d.rectangle, r.rectangle) for r in recovered)
    ]


def line_layout(binary):
    """Reject horizontal reflections/solid scenery, not low OCR confidence."""
    import numpy as np

    ink = np.asarray(binary.convert("L"))[16:-16, 16:-16] < 128
    if not ink.size or not ink.any():
        return "uncertain"
    edges = np.flatnonzero(np.diff(np.r_[False, ink.any(axis=0), False]))
    glyphs, broad_mass = 0, 0
    for left, right in zip(edges[::2], edges[1::2]):
        ys = np.flatnonzero(ink[:, left:right].any(axis=1))
        height = int(ys[-1] - ys[0] + 1)
        mass = int(ink[:, left:right].sum())
        if right - left > height * 3:
            broad_mass += mass
        if (
            height >= ink.shape[0] * 0.45
            and 0 < right - left <= height * 2
            and mass / ((right - left) * height) >= 0.12
        ):
            glyphs += 1
    return "glyphs" if glyphs >= 3 else "scenery" if broad_mass / ink.sum() > 0.7 else "uncertain"


def completion_evidence(
    cache,
    signatures,
    layouts,
    suspects,
    unresolved,
    expected,
    first,
    total,
    ignored,
    *,
    diagnostic=False,
    stop=None,
    deadline=math.inf,
    unfinished=None,
):
    """Decide from distinct source regions and observed coverage, not raw retry counts.

    Out of time, the pictures left unchecked (and captions from frame `unfinished` on, which were
    not built) make the reading partial; Cancel raises.
    """
    regions, resolved = [], Counter()
    reliable = [
        (f, d)
        for f, ds in cache.items()
        for d in ds
        if reliable_wording(d) and d.text not in ignored
    ]

    # Each earlier reading notes its area again in every later picture: judge each area once.
    areas = {}
    for frame, rows in signatures.items():
        seen = {}
        for r, shape in rows:
            seen.setdefault((r.x, r.y, r.width, r.height, shape), [r, shape, 0])[2] += 1
        areas[frame] = list(seen.values())

    def repeated(frame, rectangle, shape):
        return any(
            overlaps_line(rectangle, box) and glyph_similarity(shape, before) >= 0.9
            for other in range(frame - 15, frame + 16)
            if other != frame
            for box, before, _ in areas.get(other, [])
        )

    def add(frame, rectangle, reason):
        prior = next(
            (
                r
                for r in reversed(regions)
                if r["reason"] == reason
                and r["start"] <= frame / 30 <= r["end"] + 0.5
                and (
                    (rectangle is None and r["rectangle"] is None)
                    or rectangle is not None
                    and r["rectangle"] is not None
                    and overlaps_line(rectangle, match.Rectangle(**r["rectangle"]))
                )
            ),
            None,
        )
        if prior:
            if (frame + 1) / 30 > prior["end"]:
                prior["observations"] += 1
            prior["end"] = max(prior["end"], (frame + 1) / 30)
        else:
            regions.append(
                dict(
                    start=frame / 30,
                    end=(frame + 1) / 30,
                    rectangle=rectangle.model_dump() if rectangle else None,
                    reason=reason,
                    observations=1,
                )
            )

    unchecked = set() if unfinished is None else {unfinished}
    for frame in sorted(set(cache) | set(unresolved) | set(layouts)):
        try:
            color.guard(stop, deadline)
        except engine.ProbeTimeout:
            unchecked.add(frame)
            break
        values = [d for d in cache.get(frame, []) if d.text not in ignored]
        reason = unresolved.get(frame, "")
        if (
            reason == "Detected region has no completed representative reading"
            and not signatures.get(frame)
        ):
            add(frame, None, "unreadable_caption")
            continue
        if reason == "Credible recognizers disagree":
            for detected in values:
                add(frame, detected.rectangle, "conflicting_readings")
            continue
        if frame not in cache:
            # Missing discovery blocks completion; a refinement gap only limits timing.
            resolved["unobserved_refinement"] += 1
            continue
        if any(
            token in reason
            for token in (
                "Detector output",
                "crop retry failed",
                "memory bound",
                "More than three",
                "padding artifact",
            )
        ):
            add(frame, None, "detector_failure")
            continue
        candidates = [
            (
                r,
                shape,
                next(
                    (good for box, good in layouts.get(frame, []) if overlaps_line(r, box)),
                    "uncertain",
                ),
                count,
            )
            for r, shape, count in areas.get(frame, [])
        ]
        for d in values:
            if not any(overlaps_line(d.rectangle, r) for r, *_ in candidates):
                candidates.append((d.rectangle, b"", "glyphs", 1))
        if not candidates and suspects.get(frame):
            if frame in layouts:
                resolved["non_text_scenery"] += 1
            else:
                for rectangle in suspects[frame]:
                    add(frame, rectangle, "unreadable_caption")
        for rectangle, shape, textlike, count in candidates:
            if any(
                d.text in ignored and overlaps_line(rectangle, d.rectangle)
                for d in cache.get(frame, [])
            ):
                resolved["background_incidental_text"] += count
                continue
            local = [d for d in values if overlaps_line(rectangle, d.rectangle)]
            if (
                not local
                and not any(overlaps_line(rectangle, box) for box, _ in layouts.get(frame, []))
                and not any(overlaps_line(rectangle, box) for box in suspects.get(frame, []))
            ):
                resolved["checked_prior_region"] += count
                continue
            trusted = [
                d
                for f, d in reliable
                if abs(f - frame) <= 90 and overlaps_line(rectangle, d.rectangle)
            ]
            if len({word_key(d.text) for d in local if reliable_wording(d)}) > 1:
                add(frame, rectangle, "conflicting_readings")
                continue
            if local and all(
                reliable_wording(d)
                or any(word_key(d.text) == word_key(old.text) for old in trusted)
                for d in local
            ):
                resolved["readable_region"] += count
                continue
            if not any(reliable_wording(d) for d in local) and (
                textlike == "scenery"
                or textlike != "glyphs"
                and not repeated(frame, rectangle, shape)
            ):
                resolved["non_text_scenery"] += count
                continue
            add(frame, rectangle, "unreadable_caption")
        if reason.startswith(("Brief or isolated", "Partial wording reappeared")) and any(
            reliable_wording(d) for d in values
        ):
            add(frame, values[0].rectangle, "uncertain_caption_timing")
    missing = sorted(set(expected) - set(cache))
    for frame in missing:
        add(frame, None, "unobserved_interval")
    if diagnostic:
        add(first, None, "unobserved_interval")
    if unchecked:
        regions.append(
            dict(
                start=min(unchecked) / 30,
                end=total / 30,
                rectangle=None,
                reason="evidence_limit",
                observations=1,
            )
        )
    if len(regions) > 200:
        regions = regions[:199] + [
            dict(
                start=first / 30,
                end=total / 30,
                rectangle=None,
                reason="evidence_limit",
                observations=len(regions) - 199,
            )
        ]
    reasons = Counter(r["reason"] for r in regions)
    reason = (
        "Caption reading ran out of time, so some captions are missing or unchecked. "
        "Retry reading or continue without captions."
        if unchecked
        else "Some reference intervals were not observed within the reading budget. Retry reading."
        if reasons["unobserved_interval"]
        else (
            "Some possible caption regions remain unreadable or conflicting. "
            "Retry reading or continue without captions."
        )
        if regions
        else "Observed caption regions have supported readings."
        if reliable
        else "No captions detected in the observed frames."
    )
    return dict(
        status="partial" if regions else "complete" if reliable else "no_captions",
        reason=reason,
        unresolved_regions=regions,
        resolved=dict(resolved),
        discovery_frames=len(expected),
        observed_discovery_frames=len(set(expected) & set(cache)),
    )


def persistent_edge_text(cache, discovery):
    """Small, unchanged corner labels are likely incidental overlays, not changing captions."""
    if not discovery or not set(discovery) <= set(cache):
        return set()
    groups = {}
    for frame in discovery:
        for d in cache[frame]:
            r = d.rectangle
            if (
                reliable_wording(d)
                and r.height <= 0.025
                and (r.y < 0.1 or r.y + r.height > 0.95)
                and (r.x < 0.1 or r.x + r.width > 0.9)
            ):
                groups.setdefault(d.text, []).append((frame, r))
    return {
        text
        for text, rows in groups.items()
        if len({f for f, _ in rows}) / len(discovery) >= 0.8
        and max(f for f, _ in rows) - min(f for f, _ in rows) >= 30
        and all(overlaps_line(rows[0][1], r) for _, r in rows)
    }


def discovery_order(frames):
    if len(frames) < 3:
        return frames
    order = [frames[0], frames[-1]]
    pending = deque([(1, len(frames) - 1)])
    while pending:
        left, right = pending.popleft()
        if left >= right:
            continue
        middle = (left + right) // 2
        order.append(frames[middle])
        pending.extend(((left, middle), (middle + 1, right)))
    return order


def handwriting_companions(rows, first, total):
    isolated = sorted(
        {
            min(total - 1, frame + 3)
            for frame, rectangle, _ in rows
            if not any(
                3 <= abs(other - frame) <= 90
                and abs(box[1] - rectangle[1]) < 0.025
                and 0.8 <= box[2] / rectangle[2] <= 1.25
                for other, box, _ in rows
            )
        }
    )
    isolated = [f for f in isolated if first <= f < total]
    if len(isolated) > 8:
        isolated = [isolated[round(i * (len(isolated) - 1) / 7)] for i in range(8)]
    return isolated


def select_handwriting(rows, limit, *, signatures=None, readings=None, cached_names=None):
    if signatures is None:
        count = min(len(rows), limit)
        if count == 1:
            return [rows[len(rows) // 2]]
        return [rows[round(i * (len(rows) - 1) / (count - 1))] for i in range(count)]
    groups = []
    # In time order, each row joins the group whose latest row it continues, so a line that stays
    # visible longer than the 3-second window is one group and costs one model pair.
    for row in sorted(rows, key=lambda row: row[0]):
        index, rect, _ = row
        rectangle = match.Rectangle(x=rect[0], y=rect[1], width=rect[2], height=rect[3])
        shapes = [
            shape for box, shape in signatures.get(index, []) if overlaps_line(box, rectangle)
        ]
        if not shapes:
            continue
        shape = shapes[0]
        group = next(
            (
                g
                for g in groups
                if abs(g[-1][0] - index) <= 90
                and abs(g[-1][1][1] - rect[1]) < 0.025
                and 0.9 <= rect[2] / g[-1][1][2] <= 1.1
                and glyph_similarity(g[-1][3], shape) >= 0.9
            ),
            None,
        )
        item = (*row, shape)
        if group is None:
            groups.append([item])
        else:
            group.append(item)

    def priority(group):
        ambiguous = any(
            any(
                not reliable_wording(d) and any(t in {"1", "0", "|"} for t in d.text.split())
                for d in (readings or {}).get(row[0], [])
            )
            for row in group
        )
        return ambiguous, len({row[0] for row in group})

    def settled(group):
        """OCR already read this line reliably and alike on two frames of the agreement window."""
        found = []
        for index, rect, *_ in group:
            box = match.Rectangle(x=rect[0], y=rect[1], width=rect[2], height=rect[3])
            found.extend(
                (index, word_key(d.text))
                for d in (readings or {}).get(index, [])
                if reliable_wording(d) and overlaps_line(d.rectangle, box)
            )
        return any(a[1] == b[1] and 3 <= abs(a[0] - b[0]) <= 90 for a in found for b in found)

    chosen = []
    pending = set()
    ordered = sorted(groups, key=lambda group: min(row[0] for row in group))
    ordered = [ordered[i] for i in discovery_order(list(range(len(ordered))))]
    if cached_names is not None:
        ordered.sort(
            key=lambda group: not any(name in cached_names for row in group for name in row[2])
        )
    else:
        ordered.sort(key=priority, reverse=True)
    for group in ordered:

        def sharp(row):
            return (
                sum(name in (cached_names or set()) for name in row[2]),
                max((d.sharpness for d in (readings or {}).get(row[0], [])), default=0),
            )

        first = max(group, key=sharp)
        # Pair selection must obey the same temporal window as agreement below.
        others = [row for row in group if 3 <= abs(row[0] - first[0]) <= 90]
        pair = [first] + ([max(others, key=sharp)] if others else [])
        missing = {
            name for row in pair for name in (row[2][2:] if len(row[2]) == 3 else row[2])
        } - (cached_names or set())
        # The model's few inputs go to lines OCR could not settle; settled ones cost nothing only
        # when cached.
        if missing and settled(group):
            continue
        if cached_names is None:
            if len(chosen) + len(pair) > limit:
                continue
        elif (
            len(pending | missing) > limit * 2
            or len({name for row in [*chosen, *pair] for name in row[2]}) > 96
        ):
            continue
        pending.update(missing)
        chosen.extend(tuple(row[:3]) for row in pair)
    return chosen


def word_key(text):
    import re

    return tuple(re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text.casefold().replace("’", "'")))


def vote_key(text):
    """Wording identity for stability votes; OCR often drops apostrophes ("i'm" -> "im")."""
    return tuple(word.replace("'", "") for word in word_key(text))


def wording_conflicts(first, second):
    a, b = word_key(first), word_key(second)
    if "".join(a) == "".join(b):
        return False  # Spacing differences alone are not competing character readings.
    return not any(tuple(b[i : i + len(a)]) == tuple(a) for i in range(len(b) - len(a) + 1))


def observed_punctuation(model, reader):
    """Use punctuation read from the same pixels only when word positions agree."""
    import re

    model_words = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", model)
    reader_words = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", reader)
    if len(model_words) != len(reader_words) or not all(
        a.casefold().replace("’", "'") == b.casefold().replace("’", "'")
        or (b in {"1", "0"} and len(a) == 1 and a.isalpha())
        for a, b in zip(model_words, reader_words)
    ):
        return model
    words = iter(
        b if a.casefold().replace("’", "'") == b.casefold().replace("’", "'") else a
        for a, b in zip(model_words, reader_words)
    )
    return re.sub(r"[^\W_]+(?:['’][^\W_]+)*", lambda _: next(words), reader)


def overlaps_line(a, b):
    intersection = max(0, min(a.x + a.width, b.x + b.width) - max(a.x, b.x)) * max(
        0, min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
    )
    return intersection / min(a.width * a.height, b.width * b.height) >= 0.5


def validate_handwriting(raw, names, *, allow_partial=False):
    try:
        value = json.loads(raw)
        rows = value["results"]
        if (
            not isinstance(rows, list)
            or len(rows) > len(names)
            or len({r["name"] for r in rows}) != len(rows)
            or not {r["name"] for r in rows}.issubset(names)
            or (not allow_partial and len(rows) != len(names))
            or not isinstance(value["engine"], str)
            or len(value["engine"]) > 180
        ):
            raise ValueError("Missing handwriting output")
        for row in rows:
            if (
                not isinstance(row["text"], str)
                or len(row["text"]) > 200
                or type(row["score"]) not in {int, float}
                or not math.isfinite(row["score"])
                or not 0 <= row["score"] <= 1
                or type(row["capped"]) is not bool
            ):
                raise ValueError("Invalid handwriting values")
            if row["text"].strip():
                captions.Cue(start=0.0, end=1.0, text=row["text"])
        return value
    except (KeyError, TypeError, ValueError, UnicodeError):
        raise ReferenceError(
            422, "ocr_output_invalid", "Handwriting output could not be read safely."
        ) from None


def decode_picture(source, video, index, last, canvas, target, deadline):
    """The picture at grid frame `index` as RGB, or UnreadablePicture."""
    from PIL import Image

    target.unlink(missing_ok=True)  # an earlier picture must never stand in for this one
    seek, timing_filter = frame_seek(video, index, last)
    try:
        render.tool(
            [
                shutil.which("ffmpeg") or "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-xerror",
                "-threads",
                "2",
                "-protocol_whitelist",
                "file",
                *seek,
                "-i",
                str(source["path"]),
                "-vf",
                timing_filter + render.resize_filter(*canvas, color.inspect_colors(video)),
                "-frames:v",
                "1",
                str(target),
            ],
            target.parent,
            "caption-native-frame",
            deadline,
            15,
            temp_budget=16 * 1024 * 1024,
        )
    except engine.RetrievalFailure as error:
        # FFmpeg decodes ahead and also fails on a bad later picture, after writing this one.
        if error.code != "render_failed":
            raise
    try:
        with Image.open(target) as image:
            return image.convert("RGB")
    except OSError:  # no picture, or not a complete one
        pass
    logger.warning("Caption picture %d could not be decoded; skipped", index)
    raise UnreadablePicture


def discovery_images(
    source, video, frames, canvas, directory, stop, deadline, max_edge=960, last=math.inf
):
    """(frame, thumbnail) for each frame, in lossless batches of four; no OCR or model inference.

    `last` is when the last picture starts: later frames get that picture. A frame whose picture
    cannot be decoded is left out."""
    from PIL import Image

    factor = min(1, max_edge / max(canvas)) if max_edge else 1
    size = tuple(max(2, math.floor(v * factor / 2) * 2) for v in canvas)
    try:
        origin = float(video.get("start_time", "nan"))
    except (TypeError, ValueError):
        origin = math.nan
    for at in range(0, len(frames), 4):
        color.guard(stop, deadline)
        batch = frames[at : at + 4]
        shown = [min(frame, math.floor(min(last, 3600) * 30 + 0.5)) for frame in batch]
        wanted = sorted(set(shown))
        seek = []
        base = 0
        if math.isfinite(origin) and origin >= 0:
            # Seek before the requested frame: the last visible image may start earlier at low fps.
            base = max(0, (shown[0] // 30 - 1) * 30)
            seek = ["-ss", str(origin + base / 30), "-seek_timestamp", "1"]
        selected = "+".join(f"eq(n,{frame - base})" for frame in wanted)
        timeline = (
            f"setpts=PTS-({origin})/TB,fps=30:start_time={base / 30}:round=near,"
            if math.isfinite(origin) and origin >= 0
            else "setpts=PTS-STARTPTS,fps=30:start_time=0:round=near,"
        )
        with temporary(directory / "discovery-batch") as stage:
            try:
                render.tool(
                    [
                        shutil.which("ffmpeg") or "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-xerror",
                        "-threads",
                        "2",
                        "-protocol_whitelist",
                        "file",
                        "-copyts",
                        *seek,
                        "-i",
                        str(source["path"]),
                        "-an",
                        "-vf",
                        timeline
                        + f"select='{selected}',"
                        + render.resize_filter(*size, color.inspect_colors(video)),
                        "-pix_fmt",
                        "rgb24",
                        "-fps_mode",
                        "vfr",
                        "-frames:v",
                        str(len(wanted)),
                        str(stage / "%03d.png"),
                    ],
                    stage,
                    "caption-discovery-batch",
                    deadline,
                    15,
                    temp_budget=16 * 1024 * 1024,
                )
            except engine.RetrievalFailure as error:
                if error.code != "render_failed":
                    raise
                paths = []  # FFmpeg may have filled the bad picture's place with the one before
            else:
                paths = sorted(stage.glob("*.png"))
            if len(paths) == len(wanted):
                pictures = dict(zip(wanted, paths))
                for index, frame in zip(batch, shown):
                    color.guard(stop, deadline)
                    with Image.open(pictures[frame]) as image:
                        yield index, image.convert("RGB")
                continue
            # One bad picture stops a whole batch: read its frames one by one instead.
            for index in batch:
                color.guard(stop, deadline)
                try:
                    picture = decode_picture(
                        source, video, index, last, size, stage / "single.png", deadline
                    )
                except UnreadablePicture:
                    continue
                yield index, picture


def free_pieces(covered, a, b):
    """Parts of [a, b) that no (start, end) interval in covered overlaps."""
    pieces = [(a, b)]
    for start, end in covered:
        pieces = [
            part
            for x, y in pieces
            for part in ((x, min(y, start)), (max(x, end), y))
            if part[0] < part[1]
        ]
    return pieces


def gap_frames(covered, grid, total):
    """Grid frames whose 0.5 s slot is at least partly free of main's captions."""
    return [f for f in grid if free_pieces(covered, f, min(f + 15, total))]


def vision_crop(image, rect):
    """PNG of one line (the discovery rectangle, padded so no glyph is clipped) or the frame."""
    if rect is None:
        scale = min(1.0, 960 / max(image.size))
        part = image.resize((round(image.width * scale), round(image.height * scale)))
    else:
        w, h, px, py = image.width, image.height, rect.width * 0.04, rect.height * 0.35
        part = image.crop(
            (
                max(0, round((rect.x - px) * w)),
                max(0, round((rect.y - py) * h)),
                min(w, round((rect.x + rect.width + px) * w)),
                min(h, round((rect.y + rect.height + py) * h)),
            )
        )
    out = io.BytesIO()
    part.save(out, format="PNG")
    return out.getvalue()


def vision_fill(
    gaps,
    crops_for,
    decode,
    read_text,
    main_readings,
    *,
    total,
    reads=VISION_READS,
    confirms=VISION_CONFIRMS,
    offset=VISION_OFFSET,
):
    """Read caption crops in main's gaps with the local model and keep only guarded lines.

    gaps: grid frames where main shows no caption. crops_for(frame) -> rectangles (None: the
    whole frame). decode(frames) -> {frame: image}. read_text(frame, rect, png, prompt) -> reply.
    main_readings: (frame, text) OCR and handwriting-model readings.
    Guards: a reading with no letter is dropped; a reading seen on only one grid frame is kept
    when OCR or the handwriting model read the same words within 3 s, or when one extra read
    `offset` frames later has the same words (line breaks ignored) or those words plus later ones.
    A line from a whole-frame read is kept only when OCR or the handwriting model agree.
    Returns ({frame: [(rect, text, ink)]}, stats)."""
    stats = dict.fromkeys(
        (
            "reads",
            "confirm_reads",
            "dropped_no_letters",
            "confirmed_by_main",
            "confirmed_by_read",
            "rejected_unconfirmed",
            "rejected_scene_text",
            "accepted",
        ),
        0,
    )
    plan = [(f, rect) for f in gaps for rect in crops_for(f)][:reads]
    images = decode(sorted({f for f, _ in plan})) if plan else {}

    def ask(frame, rect, image):
        prompt = local_vision.FRAME_PROMPT if rect is None else local_vision.LINE_PROMPT
        reply = read_text(frame, rect, vision_crop(image, rect), prompt).strip()
        lines = [
            line.strip()
            for line in reply.split("\n")
            if line.strip() and line.strip().upper() != "NONE"
        ]
        kept = [line for line in lines if local_vision.has_letters(line)]
        return "\n".join(kept), len(lines) - len(kept)

    readings = []
    for frame, rect in plan:
        if frame not in images:
            continue
        stats["reads"] += 1
        text, dropped = ask(frame, rect, images[frame])
        stats["dropped_no_letters"] += dropped
        ink = glyph_color(images[frame], rect) if text and rect is not None else None
        # Guards apply per line: a whole-frame read returns every visible line at once.
        readings += [(frame, rect, line, ink) for line in text.split("\n") if line]
    accepted, pending = {}, []
    for frame, rect, text, ink in readings:
        if rect is None:
            # A whole-frame read also returns signs and other scene text, which stays on screen
            # and so repeats across frames; keep such a line only if main's OCR read it too.
            if local_vision.main_agrees(text, frame, main_readings):
                stats["confirmed_by_main"] += 1
                accepted.setdefault(frame, []).append((rect, text, ink))
            else:
                stats["rejected_scene_text"] += 1
            continue
        support = {
            other
            for other, _, seen, _ in readings
            if abs(other - frame) <= 90 and local_vision.words(seen) == local_vision.words(text)
        }
        if len(support) >= 2:
            accepted.setdefault(frame, []).append((rect, text, ink))
        elif local_vision.main_agrees(text, frame, main_readings):
            stats["confirmed_by_main"] += 1
            accepted.setdefault(frame, []).append((rect, text, ink))
        else:
            pending.append((frame, rect, text, ink))
    # One extra read per crop, shared by that crop's pending lines.
    crops = {(f, id(rect)): (f, rect) for f, rect, _, _ in pending}  # rectangles are unhashable
    crops = dict(list(crops.items())[:confirms])
    later = sorted({min(total - 1, f + offset) for f, _ in crops.values()})
    later_images = decode(later) if later else {}
    again = {}
    for key, (frame, rect) in crops.items():
        image = later_images.get(min(total - 1, frame + offset))
        if image is not None:
            stats["confirm_reads"] += 1
            again[key] = ask(min(total - 1, frame + offset), rect, image)[0]
    for frame, rect, text, ink in pending:
        second = again.get((frame, id(rect)))
        if second and local_vision.confirms(text, second):
            stats["confirmed_by_read"] += 1
            accepted.setdefault(frame, []).append((rect, text, ink))
        else:
            stats["rejected_unconfirmed"] += 1
    stats["accepted"] = sum(len(rows) for rows in accepted.values())
    return accepted, stats


def merge_vision(changes, segments, total):
    """Lay (start, end, detection) vision segments over main's changes in the free time.

    Segments only cover time main's kept captions leave free, so main's captions are never
    replaced; what main showed before a segment resumes after it."""
    if not segments:
        return changes

    def main_at(frame):
        return next((d for f, d in reversed(changes) if f <= frame), None)

    def vision_at(frame):
        return next((d for a, b, d in segments if a <= frame < b), None)

    frames = {f for f, _ in changes} | {a for a, _, _ in segments}
    frames |= {b for _, b, _ in segments if b < total}
    merged = []
    for frame in sorted(frames):
        detected = vision_at(frame) or main_at(frame)
        previous = merged[-1][1] if merged else None
        if (
            detected is not None
            and previous is not None
            and detected.recognizer == previous.recognizer == "vision"
            and detected.text == previous.text
        ):
            continue  # the same reading over consecutive slots is one caption
        merged.append((frame, detected))
    return merged


def recognition_frames(signatures):
    """Two real observations per distinct glyph group, spread across the timeline."""
    groups = []
    for frame, rows in sorted(signatures.items()):
        for rectangle, shape in rows:
            group = next(
                (
                    g
                    for g in groups
                    if frame - g[0][0] <= 90
                    and abs(rectangle.y - g[0][1].y) < 0.025
                    and 0.9 <= rectangle.width / g[0][1].width <= 1.1
                    and glyph_similarity(shape, g[0][2]) >= 0.9
                ),
                None,
            )
            if group is None:
                groups.append([(frame, rectangle, shape)])
            else:
                group.append((frame, rectangle, shape))
    selected = set()
    for group in groups:
        middle = group[len(group) // 2][0]
        selected.add(middle)
        companions = [row[0] for row in group if abs(row[0] - middle) >= 3]
        if companions:
            selected.add(max(companions, key=lambda frame: abs(frame - middle)))
    return discovery_order(sorted(selected))


def detect(project_id, source, directory, stop, deadline, *, frame_window=None):
    started = time.monotonic()
    overall_deadline = deadline
    deadline = min(deadline - 10, started + TOTAL_SECONDS - 10)
    engine._control.stop = stop
    inference_deadline = min(deadline - min(45, max(0, (deadline - started) * 0.15)), started + 200)
    frame_deadline = min(inference_deadline, started + 120)
    available = ocr.inspect_capability(directory, deadline)
    if not available["available"]:
        raise ReferenceError(
            503,
            "ocr_unavailable",
            "Set up local English/Arabic text reading, or choose captions Off.",
        )
    video, _, duration = render.probe(
        source["path"], directory, deadline, temp_budget=16 * 1024 * 1024
    )
    color.inspect_colors(video)
    footage_source = render.footage.source(project_id, stop, deadline)
    output_video, _, _ = render.probe(
        footage_source["path"], directory, deadline, temp_budget=16 * 1024 * 1024
    )
    _, output_canvas, _ = framing.geometry(output_video, framing.read(project_id).settings)
    canvas = native_geometry(video)
    factor = 960 / max(canvas)
    width, height = (max(2, math.floor(v * factor / 2) * 2) for v in canvas)
    total = max(1, math.floor(duration * 30 + 0.00001))
    first = 0
    if frame_window is not None:
        start, end = frame_window
        if (
            not all(type(v) in {int, float} and math.isfinite(v) for v in frame_window)
            or not 0 <= start < end <= duration
        ):
            raise ValueError("Diagnostic window must lie inside the reference timeline")
        first, total = math.ceil(start * 30), min(total, math.floor(end * 30))
        if total <= first:
            raise ValueError("Diagnostic window must contain a frame")
    frames = sorted(set([first, *range((first // 15 + 1) * 15, total, 15), total - 1]))
    cache = {}
    reads = [0]
    unresolved = {}
    ignored = set()
    excluded = {}
    creator = source["identity"].canonical_url.split("/@")[-1].split("/")[0].casefold()
    script_votes = Counter()
    crop_cache = {}
    source_identity = source["identity"].model_dump(mode="json")
    ocr_namespace = caption_readings.identity(
        source_identity,
        {
            "engine": available["engine_version"],
            "assets": ocr.MANIFEST,
            "method": "tsv-v1",
        },
    )
    model_namespace = caption_readings.identity(
        source_identity, {"assets": handwriting.MANIFEST, "algorithm": "fp32-greedy80-v1"}
    )
    cached_ocr_reads = 0
    cached_handwriting_requests = 0
    cached_handwriting_found = 0
    handwriting_ready = handwriting.available()
    handwriting_images, handwriting_rows = {}, []
    line_inks = {}
    handwriting_bytes = 0
    handwriting_engine = None
    handwriting_requests = 0
    handwriting_completed_requests = 0
    signatures = {}
    prototypes = []
    conflicting_readings = []
    absent_frames = set()
    skipped = set()  # pictures that could not be decoded
    last = frame_preview.picture_times(source["path"], video, directory, deadline)[-1]
    discovery = set(frames)
    candidate_layouts = {}
    suspect_regions = {}

    def cached_ocr(args, stage, name):
        nonlocal cached_ocr_reads
        key = hashlib.sha256(
            json.dumps([args[2:], hashlib.sha256(Path(args[1]).read_bytes()).hexdigest()]).encode()
        ).hexdigest()
        if key in crop_cache:
            return crop_cache[key]
        saved = caption_readings.read(project_id, "ocr", ocr_namespace, key)
        if saved is not None:
            cached_ocr_reads += 1
            import subprocess

            result = subprocess.CompletedProcess(args, 0, saved, b"")
            if len(crop_cache) >= 32:
                crop_cache.pop(next(iter(crop_cache)))
            crop_cache[key] = result
            return result
        reads[0] += 1
        result = engine.run_command(
            args,
            stage,
            name,
            frame_deadline,
            15,
            output_limit=128 * 1024,
            temp_budget=16 * 1024 * 1024,
        )
        if result.returncode == 0:
            from PIL import Image

            with Image.open(args[1]) as image:
                parse(result.stdout, image.width, image.height, [])
            caption_readings.save(project_id, "ocr", ocr_namespace, key, result.stdout)
            if len(crop_cache) >= 32:
                crop_cache.pop(next(iter(crop_cache)))
            crop_cache[key] = result
        return result

    def read_frame(index):
        nonlocal handwriting_bytes
        if index in skipped:
            raise UnreadablePicture
        previous = cache.get(index)
        if index in cache:
            nearby = [
                r for f, r, _, d in prototypes if abs(f - index) <= 90 and reliable_wording(d)
            ]
            # An unrecognized thumbnail is not absence; verify prior lettering at native size.
            if (
                not nearby
                or previous
                and any(
                    overlaps_line(r, box) for r, _ in signatures.get(index, []) for box in nearby
                )
            ):
                return cache[index]
            # Discovery preceded prototypes: verify the source region before claiming absence.
            if reads[0] >= MAX_READS or frame_deadline - time.monotonic() < 20:
                unresolved[index] = "Prior caption region not rechecked within the reading budget"
                return previous
        color.guard(stop, frame_deadline)
        if reads[0] >= MAX_READS or frame_deadline - time.monotonic() < 20:
            unresolved[index] = "Frame not observed: caption reading budget reached"
            raise engine.ProbeTimeout("Caption reading budget reached")
        stage = directory / f"read-{index}"
        with temporary(stage):
            native_target = stage / "native.png"
            try:
                native = decode_picture(
                    source, video, index, last, canvas, native_target, frame_deadline
                )
            except UnreadablePicture:
                skipped.add(index)
                cache.pop(index, None)
                raise
            from PIL import Image

            native_crops = retry_crops(native, [])
            if prototypes:
                image = native
                crops = native_crops
                lines = handwriting.line_crops(image, crops[0][0], crops[0][1]) if crops else []
                observed = []
                candidate_layouts[index] = []
                for rect, variants in lines:
                    rectangle = match.Rectangle(x=rect[0], y=rect[1], width=rect[2], height=rect[3])
                    candidate_layouts[index].append((rectangle, line_layout(variants[0])))
                    nearby = [
                        (f, r, shape, d)
                        for f, r, shape, d in prototypes
                        if abs(f - index) <= 90
                        and overlaps_line(r, rectangle)
                        and reliable_wording(d)
                    ]
                    for _, _, _, d in nearby:
                        observed.append((rectangle, visible_shape(image, rectangle, d.ink)))
                # A missing crop is not disappearance: check previously observed regions too.
                for frame, rectangle, _, d in prototypes:
                    if abs(frame - index) <= 90 and reliable_wording(d):
                        observed.append((rectangle, visible_shape(image, rectangle, d.ink)))
                observed = list(
                    {tuple(r.model_dump().values()): (r, shape) for r, shape in observed}.values()
                )
                signatures[index] = observed
                found = recover_lines(index, observed, prototypes, [])
                unique = merge_readings([], found)
                if previous is not None:
                    cache[index] = recover_lines(index, observed, prototypes, previous)
                    return cache[index]
                if (
                    unique
                    and (not lines or len(lines) == len(unique))
                    and all(reliable_wording(d) for d in unique)
                ):
                    signatures[index] = observed
                    cache[index] = unique
                    return unique
            ambiguous = False
            uncertain = []
            for sampling in ("area", "bicubic") if factor > 1 else ("area",):
                target = stage / f"frame-{sampling}.png"
                native.resize(
                    (width, height),
                    Image.Resampling.BICUBIC if sampling == "bicubic" else Image.Resampling.BOX,
                ).save(target)
                ocr_image = stage / "ocr-gray.png"
                with Image.open(target) as image:
                    image.convert("L").save(ocr_image)
                detections = []
                colored_region = bool(native_crops)
                # Prefer a detected colored-text crop to full-frame texture recognition.
                languages = () if colored_region else ("eng", "ara")
                ambiguous = colored_region
                if not colored_region and script_votes["latin"] > max(
                    12, 2 * script_votes["arabic"]
                ):
                    languages = ("eng",)
                elif not colored_region and script_votes["arabic"] > max(
                    12, 2 * script_votes["latin"]
                ):
                    languages = ("ara",)
                for language in languages:
                    color.guard(stop, frame_deadline)
                    if reads[0] >= MAX_READS:
                        unresolved[index] = "OCR work budget reached"
                        break
                    result = cached_ocr(
                        [
                            str(ocr.executable()),
                            str(ocr_image),
                            "stdout",
                            "--tessdata-dir",
                            str(ocr.DATA),
                            "-l",
                            language,
                            "--oem",
                            "1",
                            "--psm",
                            "11",
                            "--dpi",
                            "300",
                            "-c",
                            "tessedit_create_tsv=1",
                        ],
                        stage,
                        f"caption-tsv-{language}",
                    )
                    if result.returncode:
                        raise ReferenceError(
                            422,
                            "ocr_failed",
                            "Reference text reading failed. Retry, choose Off or Customize.",
                        )
                    try:
                        candidates = parse(result.stdout, width, height, uncertain)
                    except ReferenceError as error:
                        if error.code not in {
                            "caption_unreadable",
                            "caption_region_limit",
                            "ocr_output_invalid",
                        }:
                            raise
                        ambiguous = True
                        continue
                    detections = merge_readings(detections, candidates)
                if detections:
                    break
            # Native-resolution, contrast-separated crops recover thin/colored text lost in gray.
            from PIL import Image

            line_candidate = None
            if (
                uncertain
                or not detections
                or any(not reliable_wording(d) for d in detections)
                or (handwriting_ready and colored_region)
            ):
                if not native_crops and uncertain:
                    native_crops = retry_crops(native, uncertain)
                for attempt, (native_crop, box, language) in enumerate(native_crops):
                    crop = native_crop
                    color.guard(stop, frame_deadline)
                    if reads[0] >= MAX_READS:
                        unresolved[index] = "OCR work budget reached"
                        break
                    factor_crop = min(2, 1600 / max(crop.size))
                    crop = crop.resize(
                        (
                            max(8, round(crop.width * factor_crop)),
                            max(8, round(crop.height * factor_crop)),
                        )
                    )
                    from PIL import ImageOps

                    crop = ImageOps.expand(crop, border=16, fill=255)
                    path = stage / f"retry-{attempt}.png"
                    crop.save(path)
                    result = cached_ocr(
                        [
                            str(ocr.executable()),
                            str(path),
                            "stdout",
                            "--tessdata-dir",
                            str(ocr.DATA),
                            "-l",
                            language,
                            "--oem",
                            "1",
                            "--psm",
                            "6",
                            "--dpi",
                            "300",
                            "-c",
                            "tessedit_create_tsv=1",
                        ],
                        stage,
                        "caption-crop-retry",
                    )
                    if result.returncode:
                        unresolved[index] = "OCR crop retry failed"
                        continue
                    low = []
                    try:
                        found = parse(result.stdout, crop.width, crop.height, low)
                    except ReferenceError as error:
                        if error.code not in {
                            "caption_unreadable",
                            "caption_region_limit",
                            "ocr_output_invalid",
                        }:
                            raise
                        unresolved[index] = "Detector output requires review"
                        continue
                    for d in found:
                        if d.confidence >= 70 and len(d.text) >= 8:
                            script_votes["latin"] += sum(
                                c.isascii() and c.isalpha() for c in d.text
                            )
                            script_votes["arabic"] += sum("\u0600" <= c <= "\u06ff" for c in d.text)
                        if map_crop_detection(d, box, crop.size, factor_crop, native.size) is None:
                            d.minimum_confidence = 0.0
                            unresolved[index] = "OCR padding artifact requires review"
                    reliable = [d for d in found if reliable_wording(d)]
                    if found or low:
                        ambiguous = len(reliable) != len(found) or bool(low)
                    readable = [
                        d
                        for d in found
                        if d.confidence >= 55
                        and d.minimum_confidence >= 35
                        and sum(c.isalnum() for c in d.text) >= 4
                    ]
                    if readable:
                        detections = readable
                    if len(reliable) == len(found) and reliable:
                        line_candidate = (native_crop, box, language)
                        break
            if handwriting_ready or colored_region or uncertain or ambiguous:
                candidate_layouts[index] = []
                candidates = native_crops if native_crops is not None else retry_crops(native, [])
                if candidates:
                    mask, box, _ = line_candidate or candidates[0]
                    lines = handwriting.line_crops(native, mask, box)
                    if len(lines) > 3:
                        unresolved[index] = "More than three visible lines require review"
                        lines = []
                    for rect, variants in lines:
                        rectangle = match.Rectangle(
                            x=rect[0], y=rect[1], width=rect[2], height=rect[3]
                        )
                        if any(
                            sum("\u0600" <= c <= "\u06ff" and c.isalpha() for c in d.text)
                            > sum(c.isascii() and c.isalpha() for c in d.text)
                            and overlaps_line(d.rectangle, rectangle)
                            for d in detections
                        ):
                            continue
                        from PIL import ImageOps

                        ink = glyph_color(native, rectangle)
                        shape = visible_shape(native, rectangle, ink or "#FFFFFF")
                        signatures.setdefault(index, []).append((rectangle, shape))
                        candidate_layouts.setdefault(index, []).append(
                            (rectangle, line_layout(variants[0]))
                        )
                        if not handwriting_ready or index not in discovery:
                            continue
                        related = [
                            d
                            for d in detections
                            if reliable_wording(d) and overlaps_line(d.rectangle, rectangle)
                        ]
                        context_verified = False
                        if related and reads[0] < MAX_READS:
                            context = variants[2]
                            path = stage / "line-context.png"
                            context.save(path)
                            result = cached_ocr(
                                [
                                    str(ocr.executable()),
                                    str(path),
                                    "stdout",
                                    "--tessdata-dir",
                                    str(ocr.DATA),
                                    "-l",
                                    "eng",
                                    "--oem",
                                    "1",
                                    "--psm",
                                    "7",
                                    "--dpi",
                                    "300",
                                    "-c",
                                    "tessedit_create_tsv=1",
                                ],
                                stage,
                                "caption-line-context",
                            )
                            found = (
                                parse(result.stdout, context.width, context.height, [])
                                if result.returncode == 0
                                else []
                            )
                            context_verified = (
                                result.returncode == 0
                                and all(
                                    rectangle.width >= old.rectangle.width * 0.98 for old in related
                                )
                                and any(
                                    word_key(d.text) == word_key(old.text)
                                    for d in found
                                    for old in related
                                )
                            )
                            # A failed retry is not a competing credible reading.
                            if not context_verified and any(reliable_wording(d) for d in found):
                                for old in related:
                                    old.needs_review = True
                        names = []
                        for crop in variants:
                            crop.thumbnail((2048, 256))
                            encoded = io.BytesIO()
                            crop.save(encoded, format="PNG")
                            raw = encoded.getvalue()
                            name = hashlib.sha256(raw).hexdigest() + ".png"
                            if name not in handwriting_images:
                                if (
                                    len(raw) > 256 * 1024
                                    or handwriting_bytes + len(raw) > 8 * 1024 * 1024
                                ):
                                    unresolved[index] = "Handwriting crop memory bound reached"
                                    break
                                handwriting_images[name] = raw
                                handwriting_bytes += len(raw)
                            names.append(name)
                        if context_verified and (
                            len(names) != 3
                            or caption_readings.read(
                                project_id, "handwriting", model_namespace, names[2]
                            )
                            is None
                        ):
                            # Reuse existing independent checks without starting new inference.
                            continue
                        if len(names) == len(variants):
                            line_inks[(index, tuple(rect))] = glyph_color(native, rectangle)
                            handwriting_rows.append((index, rect, names))
            # Do not export isolated texture-like glyphs or low-confidence word fragments.
            reliable = [d for d in detections if reliable_wording(d)]
            if uncertain and not reliable or ambiguous:
                unresolved[index] = "Text could not be read confidently"
            if len(detections) > 3:
                unresolved[index] = "More than three visible lines require review"
            detections = [
                d
                for d in detections
                if d.confidence >= 55
                and d.minimum_confidence >= 35
                and sum(c.isalnum() for c in d.text) >= 4
            ]
            if detections:
                for detected in detections:
                    detected.frame_index = index
                    from PIL import ImageFilter, ImageStat

                    box = (
                        int(detected.rectangle.x * native.width),
                        int(detected.rectangle.y * native.height),
                        max(
                            1, int((detected.rectangle.x + detected.rectangle.width) * native.width)
                        ),
                        max(
                            1,
                            int((detected.rectangle.y + detected.rectangle.height) * native.height),
                        ),
                    )
                    detected.sharpness = ImageStat.Stat(
                        native.crop(box).convert("L").filter(ImageFilter.FIND_EDGES)
                    ).var[0]
                    detected.ink = glyph_color(native, detected.rectangle) or detected.ink
                    detected.glyph_height = detected.rectangle.height
            if index in signatures:
                normalized = []
                for rectangle, shape in signatures[index]:
                    related = [d for d in detections if overlaps_line(d.rectangle, rectangle)]
                    if related:
                        ink = max(related, key=lambda d: d.confidence).ink
                        shape = visible_shape(native, rectangle, ink or "#FFFFFF")
                    normalized.append((rectangle, shape))
                signatures[index] = normalized
            # Word failure does not imply disappearance: verify the same glyphs in this frame.
            for frame, rectangle, _, detected in prototypes:
                if abs(frame - index) <= 90 and reliable_wording(detected):
                    signatures.setdefault(index, []).append(
                        (rectangle, visible_shape(native, rectangle, detected.ink))
                    )
            suspect_regions[index] = list(uncertain)
            for detected in detections:
                rectangle = detected.rectangle
                shape = visible_shape(native, rectangle, detected.ink)
                signatures.setdefault(index, []).append((rectangle, shape))
                if reliable_wording(detected):
                    prototypes.append((index, rectangle, shape, detected))
            cache[index] = detections
            return detections

    def read(index):
        try:
            result = read_tracked(index, read_frame, cache, signatures, prototypes)
            for d in result:
                if conflicting_reading(index, d, conflicting_readings):
                    d.needs_review = True
                    unresolved[index] = "Credible recognizers disagree"
                compact = "".join(c for c in d.text.casefold() if c.isalnum())
                if creator and SequenceMatcher(None, compact, creator).ratio() >= 0.85:
                    ignored.add(d.text)
                    if d.text in excluded or len(excluded) < 30:
                        prior = excluded.get(
                            d.text, {"start": index / 30, "end": (index + 1) / 30, "text": d.text}
                        )
                        prior["start"] = min(prior["start"], index / 30)
                        prior["end"] = max(prior["end"], (index + 1) / 30)
                        excluded[d.text] = prior
            if dominant(result, ignored) is None:
                nearby = [
                    (box, shape)
                    for f, box, shape, d in prototypes
                    if abs(f - index) <= 90 and reliable_wording(d) and d.text not in ignored
                ]
                checked = [
                    (box, shape)
                    for box, shape in signatures.get(index, [])
                    if any(overlaps_line(box, old) for old, _ in nearby)
                ]
                # Only source-pixel checks of prior regions establish disappearance.
                if checked and not any(
                    overlaps_line(box, old) and glyph_similarity(shape, before) >= 0.65
                    for box, shape in checked
                    for old, before in nearby
                ):
                    absent_frames.add(index)
            return result
        except engine.ProbeTimeout:
            # The contained runner confirms termination before raising a timeout.
            unresolved[index] = "Frame not observed: caption reading deadline reached"
            raise

    discovery_started = time.monotonic()
    observed_frames = set()
    scan_signatures = {}
    try:
        for f, image in discovery_images(
            source,
            video,
            frames,
            canvas,
            directory,
            stop,
            min(frame_deadline - 20, started + 75),
            last=last,
        ):
            crops = retry_crops(image, [])
            lines = handwriting.line_crops(image, crops[0][0], crops[0][1]) if crops else []
            if len(lines) > 3:
                unresolved[f] = "More than three visible lines require review"
                lines = []
            if len(crops) > 2:
                # A separate solid-text band (e.g. a bottom caption under bright scenery).
                lines += handwriting.line_crops(image, crops[2][0], crops[2][1])[:3]
            signatures[f], candidate_layouts[f] = [], []
            for rect, variants in lines:
                rectangle = match.Rectangle(x=rect[0], y=rect[1], width=rect[2], height=rect[3])
                ink = glyph_color(image, rectangle) or "#FFFFFF"
                signatures[f].append((rectangle, visible_shape(image, rectangle, ink)))
                candidate_layouts[f].append((rectangle, line_layout(variants[0])))
            scan_signatures[f] = list(signatures[f])
            observed_frames.add(f)
            if not lines:
                cache[f] = []
        skipped |= discovery - observed_frames
    except engine.ProbeTimeout:
        pass  # Missing discovery still blocks completion; never infer absence after a timeout.
    discovery_seconds = time.monotonic() - discovery_started
    discovery_exhausted = observed_frames | skipped != discovery
    frames = sorted(observed_frames)
    # Recognition gets its existing remaining bound, after every affordable observation.
    frame_deadline = min(inference_deadline, started + 150)
    recognition = discovery_order(
        sorted(
            set(recognition_frames(scan_signatures))
            | {f for f, rows in scan_signatures.items() if not rows and f not in unresolved}
        )
    )
    for f in recognition:
        if not scan_signatures[f]:
            cache.pop(f, None)  # No color mask is not proof of no text; retain full-frame OCR.
    for f in recognition:
        try:
            read(f)
        except UnreadablePicture:
            continue
        except engine.ProbeTimeout:
            break
    frames = [f for f in frames if f not in skipped]
    if not frames:
        raise ReferenceError(
            422,
            "caption_unreadable",
            "None of the reference video's pictures could be read, so its captions were not read. "
            "Retry caption reading, or continue without captions."
            if skipped
            else "Caption frames could not be observed. Retry reading.",
        )
    if handwriting_rows and script_votes["latin"] > script_votes["arabic"]:
        for frame in handwriting_companions(handwriting_rows, first, total):
            if frame not in cache:
                try:
                    read(frame)
                except UnreadablePicture:
                    continue
                except engine.ProbeTimeout:
                    break
        frames = sorted(set(frames) | {f for f in cache if first <= f < total})
        allowed = min(handwriting.MAX_LINES // 2, (MAX_READS - reads[0]) // 2)
        cached_names = {
            name
            for _, _, variants in handwriting_rows
            for name in variants
            if caption_readings.read(project_id, "handwriting", model_namespace, name) is not None
        }
        selected = select_handwriting(
            handwriting_rows,
            allowed,
            signatures=signatures,
            readings=cache,
            cached_names=cached_names,
        )
        names = list(
            dict.fromkeys(
                variants[i]
                for i in (2, 1, 0)
                for _, _, variants in selected
                if i == 2 or variants[i] in cached_names
            )
        )
        cached_handwriting_found = sum(name in cached_names for name in names)
        if names:
            with temporary(directory / "handwriting") as stage:
                for name in names:
                    (stage / name).write_bytes(handwriting_images[name])
                request = stage / "request.json"
                request.write_text(json.dumps(names), encoding="utf-8")
                try:
                    payload, timed_out, attempted, restored = cached_handwriting(
                        project_id,
                        model_namespace,
                        stage,
                        names,
                        inference_deadline,
                    )
                    handwriting_requests = attempted
                    cached_handwriting_requests += restored
                    reads[0] += attempted
                    if timed_out:
                        unresolved[0] = (
                            "Handwriting deadline reached; completed readings retained for review"
                        )
                    handwriting_completed_requests = len(payload["results"])
                    handwriting_engine = payload["engine"]
                    results = {row["name"]: row for row in payload["results"]}
                    observed = []
                    for index, rect, variants in selected:
                        choices = [results[name] for name in variants if name in results]
                        if not choices:
                            unresolved[index] = "Handwriting reading did not complete"
                            continue
                        usable = [
                            row
                            for row in choices
                            if row["score"] >= 0.85 and not row["capped"] and row["text"].strip()
                        ]
                        if not usable:
                            unresolved[index] = "Handwriting did not produce a reliable reading"
                            continue
                        context = next((row for row in usable if row["name"] == variants[2]), None)
                        # A complete source crop supersedes mask-clipped alternatives;
                        # separate-frame agreement below is still required.
                        considered = [context] if context is not None else usable
                        chosen = max(considered, key=lambda row: row["score"])
                        text = chosen["text"]
                        if (
                            not text.strip()
                            or sum(c.isalnum() for c in text) < 4
                            or chosen["capped"]
                        ):
                            unresolved[index] = (
                                "Handwriting reading was empty or reached its token bound"
                            )
                            continue
                        d = Detection(
                            text,
                            match.Rectangle(x=rect[0], y=rect[1], width=rect[2], height=rect[3]),
                            chosen["score"] * 100,
                            ink=line_inks.get((index, tuple(rect))) or "#FFFFFF",
                            minimum_confidence=100,
                            frame_index=index,
                            recognizer="trocr",
                            needs_review=not usable
                            or len({word_key(row["text"]) for row in considered}) != 1
                            or chosen["score"] < 0.85,
                        )
                        observed.append((index, d))
                    for index, d in observed:
                        agreement = len(
                            {
                                f
                                for f, other in observed
                                if word_key(other.text) == word_key(d.text)
                                and abs(other.rectangle.y - d.rectangle.y) < 0.08
                                and abs(f - index) <= 90
                            }
                        )
                        d.needs_review = d.needs_review or agreement < 2
                        related = [
                            old for old in cache[index] if overlaps_line(old.rectangle, d.rectangle)
                        ]
                        competing = [
                            old
                            for old in related
                            if reliable_wording(old) and wording_conflicts(old.text, d.text)
                        ]
                        if competing:
                            for old in competing:
                                old.needs_review = True
                                conflicting_readings.append((index, old))
                            unresolved[index] = "Credible recognizers disagree"
                            continue
                        if not d.needs_review and related:
                            reader = max(related, key=lambda old: old.confidence)
                            d.text = observed_punctuation(d.text, reader.text)
                        if any(
                            reliable_wording(old)
                            and old.minimum_confidence >= 90
                            and old.text.casefold() == d.text.casefold()
                            for old in cache[index]
                        ):
                            continue
                        if d.needs_review and any(reliable_wording(old) for old in related):
                            continue
                        cache[index] = merge_readings(
                            [
                                existing
                                for existing in cache[index]
                                if not overlaps_line(existing.rectangle, d.rectangle)
                            ],
                            [d],
                        )
                        if d.needs_review or not reliable_wording(d):
                            unresolved[index] = "Handwriting variants or adjacent frames disagree"
                    # Selected frames retain their own geometry/color; uncertainty stays disclosed.
                    for index in {f for f, _ in observed}:
                        rows = cache[index]
                        if (
                            rows
                            and all(reliable_wording(d) for d in rows)
                            and unresolved.get(index) != "Credible recognizers disagree"
                        ):
                            unresolved.pop(index, None)
                        for d in rows:
                            if d.recognizer == "trocr":
                                d.glyph_height = d.rectangle.height
                except engine.ProbeTimeout:
                    unresolved[0] = "Handwriting reading reached its contained deadline"
        else:
            unresolved[0] = "Handwriting inference budget unavailable"
    frame_deadline = inference_deadline
    for f in observed_frames - skipped:
        if f not in cache:
            cache[f] = []
            unresolved[f] = "Detected region has no completed representative reading"
    handwriting_images.clear()
    for index, readings in cache.items():
        for d in readings:
            if conflicting_reading(index, d, conflicting_readings):
                d.needs_review = True
                unresolved[index] = "Credible recognizers disagree"
    for index in cache:
        remember_lines(index, signatures.get(index, []), cache[index], prototypes)
    for index in sorted(cache):
        cache[index] = recover_lines(index, signatures.get(index, []), prototypes, cache[index])
        # Carry wording only through glyphs verified at this frame, retaining the sample origin.
        remember_lines(index, signatures.get(index, []), cache[index], prototypes)
    counts = Counter()
    for f in frames:
        try:
            counts.update(d.text for d in read(f))
        except UnreadablePicture:
            continue

    # Read nearby frames at their own timestamps; never assign recovered text to an earlier frame.
    nearby = sorted(
        {min(total - 1, max(first, f + 3)) for f in discovery_order(sorted(unresolved))[:8]}
        - set(frames)
    )
    for f in nearby:
        try:
            read(f)
        except UnreadablePicture:
            continue
        except engine.ProbeTimeout:
            break
    frames = sorted({f for f in frames + nearby if f in cache})
    for values in cache.values():
        for d in values:
            if counts[d.text] < 2 and not reliable_wording(d):
                unresolved[d.frame_index or min(frames)] = (
                    "Unstable isolated readings require review"
                )
    creator = source["identity"].canonical_url.split("/@")[-1].split("/")[0].casefold()
    for text in counts:
        compact = "".join(c for c in text.casefold() if c.isalnum())
        if creator and SequenceMatcher(None, compact, creator).ratio() >= 0.85:
            ignored.add(text)
    for text in persistent_edge_text(cache, discovery):
        ignored.add(text)
        if len(excluded) < 30:
            excluded[text] = {"start": first / 30, "end": total / 30, "text": text}
    color.guard(stop, deadline)
    # Boundary refinement runs last; give it the remaining overall budget, not the
    # later-reading cap, so whole-reference runs still refine to 1/30 second.
    frame_deadline = deadline
    boundaries, absence = {}, []
    changes = track(
        read,
        frames,
        ignored,
        boundaries=boundaries,
        absence=absence,
        verified_absence=absent_frames,
    )
    # Refinement can supply the reliable observations missing during discovery.
    for text in persistent_edge_text(cache, discovery) - ignored:
        ignored.add(text)
        if len(excluded) < 30:
            excluded[text] = {"start": first / 30, "end": total / 30, "text": text}
    changes = [(f, None if d and d.text in ignored else d) for f, d in changes]
    stable = Counter(
        vote_key(d.text)
        for _, values in sorted(cache.items())
        if (d := dominant(values, ignored)) is not None
    )
    if frame_window is not None:
        unresolved[first] = (
            "Only a diagnostic interval was observed; the full track is not certified"
        )

    def supports(frame):
        d = dominant(cache.get(frame, []), ignored)
        return (
            frame in {0, total} or frame in absent_frames or d is not None and reliable_wording(d)
        )

    def screen(start, end, detected, notes):
        """The caption to show for one change, or None; review reasons go into notes."""
        vision_line = detected.recognizer == "vision"  # already guarded and confirmed
        if not vision_line and any(
            start <= frame < end and reason == "Credible recognizers disagree"
            for frame, reason in unresolved.items()
        ):
            notes[start] = "Credible recognizers disagree"
            return None
        block = detected
        if not vision_line and not reliable_wording(detected):
            supported = [
                d
                for f, values in cache.items()
                for d in values
                if abs(f - start) <= 90
                and reliable_wording(d)
                and word_key(d.text) == word_key(detected.text)
                and overlaps_line(d.rectangle, detected.rectangle)
            ]
            if supported:
                detected = replace(
                    max(supported, key=lambda d: d.confidence),
                    rectangle=detected.rectangle,
                    ink=detected.ink,
                )
            elif (partial := reliable_lines(detected, cache, start)) is not None:
                detected = partial
                notes[start] = "An unreadable line was left out; check the remaining lines"
            else:
                notes[start] = "Wording is unresolved; no missing words were supplied"
                return None
        # Stability is judged on the observed caption, not on its readable subset.
        if end - start < 3 or (not vision_line and stable[vote_key(block.text)] < 2):
            notes[start] = "Brief or isolated wording needs review"
            return None
        return detected

    vision, vision_notes, vision_dropped = {"status": "off"}, [], set()
    if local_vision.enabled() and frame_window is None:
        ready, message = local_vision.available()
        if not ready:
            vision = {"status": "unavailable"}
            vision_notes.append(message)
        else:
            vision_started = time.monotonic()
            # The model never takes the time main still has for building its captions, nor
            # the time needed to style the captions it adds.
            reserve = max(VISION_CUE_SECONDS, deadline - vision_started)
            vision_deadline = min(overall_deadline - 10 - reserve, vision_started + VISION_SECONDS)
            vision_namespace = caption_readings.identity(
                source_identity, {"model": local_vision.MODEL, "prompts": "v1"}
            )
            cached_vision, vision_errors = [0], []

            def read_text(frame, rect, png, prompt):
                key = hashlib.sha256(png + prompt.encode()).hexdigest()
                saved = caption_readings.read(project_id, "vision", vision_namespace, key)
                if saved is not None:
                    cached_vision[0] += 1
                    return json.loads(saved)["text"]
                remaining = vision_deadline - time.monotonic()
                if remaining < 10 and not vision_errors:
                    vision_errors.append("out of time")
                if vision_errors:
                    return "NONE"  # stopped: the rest of the gaps stay as main left them
                try:
                    reply = local_vision.read(png, prompt, min(120, remaining - 5))
                except (OSError, ValueError, KeyError) as error:
                    vision_errors.append(type(error).__name__)
                    return "NONE"
                caption_readings.save(
                    project_id,
                    "vision",
                    vision_namespace,
                    key,
                    json.dumps({"text": reply[:1500]}).encode(),
                )
                return reply

            def decode(wanted):
                return dict(
                    discovery_images(
                        source, video, wanted, canvas, directory, stop, vision_deadline, None, last
                    )
                )

            def crops_for(frame):
                rows = [rect for rect, _ in scan_signatures.get(frame, [])]
                return rows or ([None] if frame in unresolved or suspect_regions.get(frame) else [])

            # Which of main's changes become captions; the rest of the timeline is free.
            outcome = [
                (a, b, d, d is not None and b > a and screen(a, b, d, {}) is not None)
                for a, b, d in (
                    (f, changes[i + 1][0] if i + 1 < len(changes) else total, d)
                    for i, (f, d) in enumerate(changes)
                )
            ]
            covered = [(a, b) for a, b, _, shown in outcome if shown]
            shown_ids = {id(d) for _, _, d, shown in outcome if shown}
            # A dropped change cut short by a filled caption stays dropped.
            vision_dropped = {id(d) for _, _, d, shown in outcome if d and not shown} - shown_ids
            grid = sorted(f for f in discovery if first <= f < total)
            gaps = discovery_order(gap_frames(covered, grid, total))
            main_readings = [
                (f, d.text) for f, values in cache.items() for d in values if d.text not in ignored
            ]
            try:
                accepted, counts = vision_fill(
                    gaps, crops_for, decode, read_text, main_readings, total=total
                )
            except engine.ProbeTimeout:  # out of model time: keep main's result unchanged
                accepted, counts = {}, {}
                vision_errors.append("ProbeTimeout")
            segments = []
            for frame in sorted(accepted):
                rows = sorted(accepted[frame], key=lambda r: (r[0] is None, r[0].y if r[0] else 0))
                rects = [r for r, _, _ in rows if r is not None]
                box = (
                    match.Rectangle(
                        x=min(r.x for r in rects),
                        y=min(r.y for r in rects),
                        width=max(r.x + r.width for r in rects) - min(r.x for r in rects),
                        height=max(r.y + r.height for r in rects) - min(r.y for r in rects),
                    )
                    if rects
                    else VISION_DEFAULT_LINE
                )
                detected = Detection(
                    "\n".join(text for _, text, _ in rows),
                    box,
                    90.0,
                    ink=next((ink for _, _, ink in rows if ink), "#FFFFFF"),
                    glyph_height=rects[0].height if rects else None,
                    minimum_confidence=90.0,
                    frame_index=frame,
                    recognizer="vision",
                )
                for a, b in free_pieces(covered, frame, min(frame + 15, total)):
                    segments.append((a, b, detected))
            changes = merge_vision(changes, segments, total)
            elapsed = time.monotonic() - vision_started
            # Building captions keeps main's reserve, and at least the time the added ones need.
            deadline = min(
                overall_deadline - 10,
                max(deadline + elapsed, time.monotonic() + VISION_CUE_SECONDS),
            )
            vision = {
                "status": "stopped early" if vision_errors else "ran",
                **counts,
                "cached": cached_vision[0],
                "seconds": round(elapsed, 1),
                "segments": len(segments),
            }
            if vision_errors:
                vision_notes.append(
                    "Accurate captions stopped early: the local model was slow or did not answer."
                )
            if segments:
                vision_notes.append(
                    "Accurate captions: a local model filled captions main could not read; "
                    "check their wording in Customize."
                )
    preserve_saved_analysis = match.read(project_id, deadline)["revision"] > 0
    cues, notes, observations = [], [], []
    if ignored:
        notes.append(
            "Persistent edge text was excluded as likely logos/usernames; check Customize."
        )
    notes.extend(vision_notes)
    styles = {}
    baselines = {}
    partial_fits = 0
    width_cache = {}
    uncalibrated = set()  # Styles sized by the font-independent estimate, not a fitted render.
    printed = set()  # Unfitted printed styles: the closest bundled face is chosen by proportions.
    printed_choice = []  # One face per read: style groups split by exact ink, not by face.

    def measure(binding, style, text, index):
        """The line rendered at size 10 on a 256-pixel canvas (bounded, cached per face/text)."""
        if (binding.sha256, text) not in width_cache:
            # Up to two samples per line (full line, letters only) plus the printed faces.
            if len(width_cache) >= 48:
                raise ReferenceError(
                    413,
                    "caption_appearance_limit",
                    "Caption width calibration reached its bound. Review the partial captions.",
                )
            with temporary(directory / f"width-{index}-{len(width_cache)}") as stage:
                prepared = fonts.prepare(
                    project_id,
                    binding,
                    [captions.Cue(start=0.0, end=1.0, text=text)],
                    stage,
                    deadline,
                )
                measured, _ = appearance.render_sample(
                    style.model_copy(
                        update={
                            "font": binding.choice,
                            "size_percent": 10.0,
                            "horizontal": 0.5,
                            "vertical": 0.5,
                            "color": "white",
                            "outline_percent": 0.0,
                            "shadow_percent": 0.0,
                        }
                    ),
                    binding,
                    text,
                    4096,
                    256,
                    stage,
                    prepared,
                    deadline,
                    with_mask=False,
                )
            width_cache[binding.sha256, text] = measured
        return width_cache[binding.sha256, text]

    unfinished = None
    begin_by, deadline = deadline, deadline + CUE_SECONDS
    for i, (start, detected) in enumerate(changes):
        color.guard(stop, math.inf)
        if time.monotonic() >= begin_by:
            unfinished = start
            break
        end = changes[i + 1][0] if i + 1 < len(changes) else total
        if detected is None or end <= start:
            continue
        kept = screen(start, end, detected, unresolved)
        if kept is None or id(detected) in vision_dropped:
            continue
        detected = kept
        if len(cues) >= 200:
            raise ReferenceError(
                413, "caption_cue_limit", "More than 200 captions were detected. Open Customize."
            )
        if i and changes[i - 1][1] is None:
            prior = next(
                ((j, d) for j, (_, d) in reversed(list(enumerate(changes[:i]))) if d), None
            )
            if (
                prior
                and start - changes[prior[0] + 1][0] <= 15
                and partial_reappearance(prior[1], detected)
            ):
                unresolved[start] = (
                    "Partial wording reappeared after a visibility gap; remaining words need review"
                )
        rectangle = detected.rectangle
        # Similar text height/anchor share a fit; color is estimated separately for each cue.
        key = (
            round(
                (detected.glyph_height or rectangle.height / (detected.text.count("\n") + 1)) * 50
            ),
            round(rectangle.y * 20),
            detected.ink,
        )
        if key not in styles:
            if unresolved or preserve_saved_analysis:
                # Preserve partial text before spending time on font fitting.
                font = (
                    fonts.builtin("amiri-regular")
                    if any("\u0600" <= c <= "\u06ff" for c in detected.text)
                    else (
                        fonts.builtin("patrickhand-regular")
                        if detected.recognizer == "trocr"
                        else fonts.Binding()
                    )
                )
                styles[key] = captions.Appearance(
                    style=captions.Style(
                        font=font.choice,
                        font_origin="assisted",
                        color=detected.ink,
                        horizontal=rectangle.x + rectangle.width / 2,
                        vertical=min(1.0, rectangle.y + rectangle.height + 0.025),
                        size_percent=min(
                            15.0,
                            max(
                                2.0,
                                150
                                * (
                                    detected.glyph_height
                                    or rectangle.height / (detected.text.count("\n") + 1)
                                ),
                            ),
                        ),
                        outline_percent=0.0,
                    ),
                    font_binding=font,
                )
                baselines[key] = 0.025
                uncalibrated.add(key)
                if detected.recognizer != "trocr" and not font.choice.startswith("amiri"):
                    printed.add(key)
                if (
                    frame_window is None
                    and not preserve_saved_analysis
                    and partial_fits < 2
                    and sum(c.isalnum() for c in (detected.sample_text or detected.text)) >= 4
                    and begin_by - time.monotonic() >= 40
                ):
                    partial_fits += 1
                    try:
                        styles[key], messages = infer(
                            project_id,
                            source,
                            detected,
                            (detected.frame_index or start) / 30,
                            start / 30,
                            end / 30,
                            directory,
                            stop,
                            min(deadline, time.monotonic() + 35),
                            len(styles),
                            motion_fit=False,
                        )
                        sample = detected.sample_rectangle or rectangle
                        baselines[key] = styles[key].style.vertical - sample.y - sample.height
                        uncalibrated.discard(key)
                        printed.discard(key)  # A fitted face beats the proportions fallback.
                        notes.extend(messages)
                    except engine.ProbeTimeout:
                        notes.append(
                            "Appearance fitting reached its bound; supported default used."
                        )
                notes.append(
                    "Saved appearance analyses are preserved; "
                    "automatic font/placement are approximate."
                    if preserve_saved_analysis
                    else "Partial wording remains a proposal; font/placement are approximate."
                )
            elif len(styles) >= MAX_APPEARANCES:
                notes.append("Appearance budget reached; approximate style used.")
                nearest = min(styles, key=lambda k: abs(k[0] - key[0]) + abs(k[1] - key[1]))
                styles[key] = styles[nearest]
                baselines[key] = baselines[nearest]
                if nearest in uncalibrated:
                    uncalibrated.add(key)
            else:
                fitted, messages = infer(
                    project_id,
                    source,
                    detected,
                    (
                        detected.frame_index / 30
                        if detected.frame_index is not None
                        else (start + end - 1) / 60
                    ),
                    start / 30,
                    end / 30,
                    directory,
                    stop,
                    deadline,
                    len(styles),
                )
                styles[key] = fitted
                sample = detected.sample_rectangle or rectangle
                baselines[key] = fitted.style.vertical - sample.y - sample.height
                notes.extend(messages)
        longest = max(detected.text.split("\n"), key=len)
        glyph = detected.glyph_height or rectangle.height / (detected.text.count("\n") + 1)
        if key in printed:
            printed.discard(key)
            if not printed_choice:
                # Rendering every candidate per group would exhaust the width-sample bound.
                boxes = {b.choice: measure(b, styles[key].style, longest, i) for b in PRINTED_FACES}
                aspect = rectangle.width * canvas[0] / (glyph * canvas[1])
                printed_choice.append(
                    next(b for b in PRINTED_FACES if b.choice == printed_face(boxes, aspect))
                )
            face = printed_choice[0]
            styles[key] = styles[key].model_copy(
                update={
                    "font_binding": face,
                    "style": styles[key].style.model_copy(update={"font": face.choice}),
                }
            )
        fitted = styles[key].model_copy(deep=True)
        # Every cue gets its own placement, even when reusing a fitted static face.
        fitted.style.color = detected.ink
        fitted.style.horizontal = rectangle.x + rectangle.width / 2
        fitted.style.vertical = min(1.0, max(0.0, rectangle.y + rectangle.height + baselines[key]))
        box = measure(fitted.font_binding, fitted.style, longest, i)
        if key in uncalibrated:
            letters = letter_sample(longest)
            height = (
                box[3]
                if letters == longest
                else measure(fitted.font_binding, fitted.style, letters, i)[3]
            )
            fitted.style.size_percent = ink_size(glyph, height)
        fitted.style.size_percent = fit_width(
            fitted.style.size_percent, box[2], rectangle.width, output_canvas
        )
        if key in uncalibrated:
            # Measured baseline: rendered ink bottom lands on the observed ink bottom.
            fitted.style.vertical = baseline_vertical(
                rectangle.y + rectangle.height, fitted.style.size_percent, box
            )
        # Font proportions stay intact; a different output aspect can reduce glyph height.
        cues.append(
            captions.Cue(start=start / 30, end=end / 30, text=detected.text, appearance=fitted)
        )
        observations.append(
            {
                "start": start / 30,
                "end": end / 30,
                "text": detected.text,
                "start_window": boundaries.get(start, (start / 30, start / 30)),
                "start_supported": supports(start),
                "end_supported": supports(end),
                "end_window": boundaries.get(end, ((total - 1) / 30, total / 30)),
                "wording": (
                    "unresolved"
                    if not reliable_wording(detected)
                    else "paired_model"
                    if detected.recognizer == "trocr"
                    else "ocr"
                ),
            }
        )
    if frame_window is not None:
        unresolved[first] = (
            "Only a diagnostic interval was observed; the full track is not certified"
        )
    # A few lone unread pictures between read ones are skipped and disclosed; more, or a longer
    # gap, leave the reading incomplete.
    grid = sorted(discovery)
    lone = {
        f
        for before, f, after in zip([None, *grid], grid, [*grid[1:], None])
        if f in skipped and not {before, after} & skipped
    }
    if len(lone) > max(1, len(grid) // 10):
        lone = set()
    completion = completion_evidence(
        cache,
        signatures,
        candidate_layouts,
        suspect_regions,
        unresolved,
        discovery - lone,
        first,
        total,
        ignored,
        diagnostic=frame_window is not None,
        stop=stop,
        deadline=overall_deadline - SOURCE_CHECK_SECONDS,
        unfinished=unfinished,
    )
    if skipped:
        times = ", ".join(f"{f / 30:.1f} s" for f in sorted(skipped)[:5])
        notes.insert(
            0,
            f"{len(skipped)} reference picture(s) could not be read and were skipped (near "
            f"{times}{', …' if len(skipped) > 5 else ''}). Captions there may be missing.",
        )
        if discovery & skipped - lone:
            completion["reason"] = (
                "Part of the reference video could not be read, so captions there are unknown. "
                "Retry reading or continue without captions."
            )
    if completion["status"] == "no_captions":
        notes.append("No captions detected in the observed frames; none were invented.")
    elif completion["status"] == "partial":
        notes.append(completion["reason"])
    notes.extend(
        [
            "Visible words/timing come from OCR. Check wording in Customize.",
            "Timing: 0.5-second discovery, observed changes refined to 1/30 second. "
            "Short or hidden captions can be missed.",
            "Closest available fonts/effects approximate the reference. "
            "Complex effects and shadow are not reconstructed.",
        ]
    )
    if color.source(project_id, stop, overall_deadline) != source:
        raise ReferenceError(409, "source_changed", "Reference changed during caption reading.")
    return (
        cues,
        list(dict.fromkeys(notes)),
        {
            **({"observed_window": frame_window} if frame_window is not None else {}),
            "excluded_intervals": list(excluded.values()),
            "observations": observations,
            "observed_absence": absence,
            "reading_budget_exhausted": time.monotonic() >= frame_deadline - 20,
            "discovery_budget_exhausted": discovery_exhausted,
            "discovery_seconds": discovery_seconds,
            "vision": vision,
            "recognition_frames": len(recognition),
            "unreadable_samples": len(completion["unresolved_regions"]),
            "completion": completion,
            "method": METHOD,
            "reads": reads[0],
            "engine_version": available["engine_version"]
            + ("; " + handwriting_engine if handwriting_engine else ""),
            "assets_commit": available["assets_commit"],
            "native_frame_width": canvas[0],
            "native_frame_height": canvas[1],
            "handwriting_requests": handwriting_requests,
            "handwriting_completed_requests": handwriting_completed_requests,
            "cached_ocr_reads": cached_ocr_reads,
            "cached_handwriting_requests": cached_handwriting_requests,
            "cached_handwriting_found": cached_handwriting_found,
            "elapsed_seconds": time.monotonic() - started,
            "source": source["identity"].model_dump(mode="json"),
            "reference_operation_id": source["reference_operation_id"],
        },
    )


def infer(
    project_id,
    source,
    detected,
    timestamp,
    start,
    end,
    directory,
    stop,
    deadline,
    index,
    *,
    motion_fit=True,
):
    stage = directory / f"fit-{index}"
    stage.mkdir()
    safe = True
    color.guard(stop, deadline)
    messages = []
    r = detected.sample_rectangle or detected.rectangle
    # Give outlines a narrow margin without requiring a user crop.
    left, top = max(0.0, r.x - 0.02), max(0.0, r.y - 0.02)
    region = match.Rectangle(
        x=left, y=top, width=min(1 - left, r.width + 0.04), height=min(1 - top, r.height + 0.04)
    )
    font = (
        fonts.builtin("patrickhand-regular") if detected.recognizer == "trocr" else fonts.Binding()
    )
    if any("\u0600" <= c <= "\u06ff" for c in detected.text):
        font = fonts.builtin("amiri-bold")
    base = captions.Style(
        font=font.choice,
        font_origin="assisted",
        outline_percent=0.0,
        size_percent=min(15.0, max(2.0, r.height * 140)),
        horizontal=r.x + r.width / 2,
        vertical=r.y + r.height,
    )
    animation = captions.Animation()
    try:
        selection = match.read(project_id, deadline)
        result = match.generate(
            project_id,
            match.Request(
                expected_revision=selection["revision"],
                expected_reference_operation_id=source["reference_operation_id"],
                expected_source_hash=source["identity"].media_sha256,
                timestamp_seconds=timestamp,
                rectangle=region,
                text=detected.sample_text or detected.text[:80],
            ),
            stage=(stage, deadline),
        )
        font = fonts.Binding.model_validate(result["ranked"][0]["font"])
        if detected.recognizer == "trocr" and not any(
            "\u0600" <= c <= "\u06ff" for c in detected.text
        ):
            font = fonts.builtin("patrickhand-regular")
            messages.append(
                "English handwriting uses the available Patrick Hand approximation; "
                "raw mask ranking can favor printed fonts."
            )
        match.review(
            project_id,
            match.Review(
                expected_revision=result["revision"],
                token=result["token"],
                choice=font.choice,
                expected_font_hash=font.sha256,
            ),
        )
        base.font = font.choice
        calibration = stage / "height-calibration"
        calibration.mkdir()
        sample_text = detected.sample_text or detected.text.split("\n")[0][:80]
        prepared_font = fonts.prepare(
            project_id,
            font,
            [captions.Cue(start=0, end=1, text=sample_text)],
            calibration,
            deadline,
        )
        measured, _ = appearance.render_sample(
            base.model_copy(
                update={
                    "size_percent": 10.0,
                    "horizontal": 0.5,
                    "vertical": 0.5,
                    "color": "white",
                    "outline_percent": 0.0,
                }
            ),
            font,
            sample_text,
            640,
            360,
            calibration,
            prepared_font,
            deadline,
        )
        measured_size = min(
            15.0, max(2.0, 10.0 * (detected.glyph_height or r.height) * 360 / measured[3])
        )
        base.size_percent = measured_size
        base.vertical = min(
            1.0,
            max(
                0.0,
                r.y + r.height + (0.5 - (measured[1] + measured[3]) / 360) * (measured_size / 10),
            ),
        )
        revision, _, token = appearance.current(project_id, deadline)
        fit_stage = stage / "appearance"
        fit_stage.mkdir()
        row = appearance.record(project_id)
        request = appearance.Request(
            expected_revision=row["revision"] if row else 0,
            expected_selection_revision=revision,
            expected_selection_token=token,
            base_style=base,
        )
        fitted = appearance.generate(project_id, request, stage=(fit_stage, deadline))
        suggestion = appearance.Suggestion.model_validate(fitted["suggestion"])
        base = base.model_copy(update=suggestion.values.model_dump(exclude_none=True))
        if not 0.85 * measured_size <= base.size_percent <= 1.15 * measured_size:
            base.size_percent = measured_size
            messages.append(
                "Caption size uses observed glyph height; closest font width can differ."
            )
        if motion_fit and 0.4 <= end - start <= 4:
            motion_stage = stage / "motion"
            motion_stage.mkdir()
            previous = motion.record(project_id)
            analyzed = motion.analyze(
                project_id,
                motion.Request(
                    **request.model_dump(exclude={"expected_revision"}),
                    expected_revision=previous["revision"] if previous else 0,
                    start=start,
                    end=end,
                    region=region,
                ),
                stage=(motion_stage, deadline),
            )
            suggested = motion.Suggestion.model_validate(analyzed["suggestion"])
            if suggested.outcome in {"supported", "static"} and suggested.values.mode is not None:
                animation = captions.Animation.model_validate(
                    suggested.values.model_dump(exclude_none=True)
                )
            else:
                messages.append(
                    "Caption motion was inconclusive; a static supported appearance was used."
                )
    except engine.ProcessCleanupError:
        safe = False
        raise
    except engine.RetrievalFailure as error:
        safe = error.cleanup_safe
        raise
    except ReferenceError as error:
        if error.code == "cleanup_failure":
            safe = False
        if error.code == "motion_decode_incomplete":
            messages.append("Caption motion sampling was incomplete; static appearance used.")
        elif error.code in {"no_useful_font_match", "appearance_unusable", "invalid_interval"}:
            messages.append("A caption fit was unreliable; supported font/placement approximated.")
        else:
            raise
    finally:
        if safe:
            try:
                shutil.rmtree(stage)
            except OSError:
                raise ReferenceError(
                    500, "cleanup_failure", "Caption fitting staging needs cleanup."
                ) from None
    return captions.Appearance(style=base, animation=animation, font_binding=font), messages

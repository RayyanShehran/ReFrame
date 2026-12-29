"""The caption reader's last steps: no repeated work, stoppable, and never the end of a Generate."""

import automatic_captions as automatic
from tests.test_automatic_captions import detection


def check(cache, signatures=None, layouts=None, **limits):
    return automatic.completion_evidence(
        cache, signatures or {}, layouts or {}, {}, {}, set(cache), 0, 300, set(), **limits
    )


def lettering(frames, copies):
    """The same areas noted again and again, as every earlier reading is checked in each picture."""
    boxes = [detection("Words").rectangle.model_copy(update={"y": y}) for y in (0.2, 0.4, 0.6)]
    shapes = [bytes([255, 0, 0, 0]), bytes([0, 255, 0, 0]), bytes([0, 0, 255, 0])]
    rows = {
        f: [(box.model_copy(), bytes(shapes[(i + f) % 3])) for i, box in enumerate(boxes)] * copies
        for f in frames
    }
    return rows, {f: [(box, "uncertain") for box in boxes] for f in frames}


def test_repeated_areas_give_the_same_answer_without_repeated_comparisons(monkeypatch):
    frames = range(0, 60, 3)
    compared = []
    real = automatic.glyph_similarity
    monkeypatch.setattr(
        automatic, "glyph_similarity", lambda a, b: compared.append(1) or real(a, b)
    )
    once = check({f: [] for f in frames}, *lettering(frames, 1))
    needed = len(compared)
    compared.clear()
    repeated = check({f: [] for f in frames}, *lettering(frames, 30))
    assert needed and len(compared) == needed
    assert repeated["unresolved_regions"] == once["unresolved_regions"]
    assert repeated["status"] == once["status"] == "partial"


def test_repeated_areas_are_still_counted_one_by_one():
    frames = (0, 15)
    rows, layouts = lettering(frames, 30)
    scenery = {f: [(box, "scenery") for box, _ in layouts[f]] for f in frames}
    assert check({f: [] for f in frames}, rows, scenery)["resolved"] == {"non_text_scenery": 180}

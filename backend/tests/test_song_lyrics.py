import pytest

import captions
import song_lyrics as lyrics


def heard(*items):
    """(start, end, word) triples from "word@start-end" strings."""
    out = []
    for item in items:
        word, times = item.split("@")
        a, b = times.split("-")
        out.append((float(a), float(b), word))
    return out


def review_rules(cues, duration):
    """The transcription review screen's rules (transcription-review.tsx `valid`)."""
    assert 0 < len(cues) <= 200
    for i, cue in enumerate(cues):
        assert 0 <= cue.start < cue.end <= duration
        assert cue.text.strip() and len(cue.text) <= 200 and len(cue.text.split("\n")) <= 2
        assert not i or cue.start >= cues[i - 1].end
    captions.Choices(cues=cues)
    captions.validate_duration(cues, duration)


def test_pasted_lines_take_the_heard_words_times_and_stay_one_cue_each():
    words = heard(
        " Hello@1.0-1.4",
        " darkness,@1.5-2.0",
        " my@2.1-2.3",
        " old@2.4-2.7",
        " friend@2.8-3.4",
        " I've@5.0-5.3",
        " come@5.4-5.7",
        " to@5.8-5.9",
        " talk@6.0-6.4",
    )
    text = "Hello darkness my old friend\n\nI've come to talk with you again\n"
    cues, mode, matched, total = lyrics.align(text, words, [(0.9, 7.5)], 10)
    assert mode == "lyrics" and (matched, total) == (9, 12)
    assert [c.text for c in cues] == [
        "Hello darkness my old friend",
        "I've come to talk with you again",
    ]
    assert (cues[0].start, cues[0].end) == (1.0, 3.4)
    assert cues[1].start == 5.0
    assert 6.4 < cues[1].end <= 7.5  # "with you again" share the time to the vocals' end.
    review_rules(cues, 10)


def test_unmatched_pasted_words_are_interpolated_between_matched_neighbours():
    words = heard(" one@1.0-1.5", " four@4.0-4.5")
    cues, mode, *_ = lyrics.align("one\ntwo three\nfour", words, [], 6)
    assert mode == "lyrics"
    assert [(c.start, c.end) for c in cues] == [(1.0, 1.5), (1.5, 4.0), (4.0, 4.5)]
    review_rules(cues, 6)


def test_an_unheard_word_starting_a_line_stays_beside_its_heard_words_not_the_gap():
    words = heard(" you@1.0-1.5", " know?@1.6-2.0", " parties@9.6-10.0", " go@10.1-10.4")
    cues, mode, *_ = lyrics.align("you know?\nAny parties go\nthe end", words, [], 12)
    assert mode == "lyrics"
    assert (cues[1].start, cues[1].end) == (9.2, 10.4)  # "Any" takes 0.4 s, not 2.0-9.6.
    assert cues[2].start == 10.4 and cues[2].end <= 12  # A whole unheard line still fills.
    review_rules(cues, 12)


def test_lines_are_spread_over_the_vocals_when_almost_nothing_was_heard():
    words = heard(" la@3.0-3.2")
    text = "first line here\nsecond line here\nthird line"
    cues, mode, matched, total = lyrics.align(text, words, [(2.0, 6.0), (8.0, 12.0)], 15)
    assert mode == "spread" and matched == 0 and total == 8
    assert [c.text for c in cues] == text.split("\n")
    assert cues[0].start == 2.0 and cues[-1].end == 12.0
    assert all(not (6.0 < c.start < 8.0) for c in cues)  # No cue starts in the gap.
    review_rules(cues, 15)
    cues, *_ = lyrics.align(text, [], [], 15)  # No vocals found: the whole song.
    assert cues[0].start == 0.0 and cues[-1].end == 15.0
    review_rules(cues, 15)


def test_long_lines_split_and_crowded_or_late_times_stay_valid():
    long = " ".join(["word"] * 40)  # 199 characters: three cues of at most 80.
    assert [len(line) for line in lyrics.lines_of(long)] == [79, 79, 39]
    many = "\n".join(f"line {n}" for n in range(150))
    cues, mode, *_ = lyrics.align(many, heard(" line@0.0-0.1", " 0@0.1-0.2"), [], 16.7)
    assert len(cues) == 150 and [c.text for c in cues] == many.split("\n")
    review_rules(cues, 16.7)
    late = heard(" a@9.9-10.0", " b@9.95-10.0")  # Heard right at the end of a 10 s output.
    cues, *_ = lyrics.align("a\nb\nc", late, [], 10)
    review_rules(cues, 10)


@pytest.mark.parametrize("word,expected", [("Don't,", "dont"), ("ÉTÉ", "été"), ("قلبي،", "قلبي")])
def test_words_match_without_case_or_punctuation(word, expected):
    assert lyrics.normal(word) == expected

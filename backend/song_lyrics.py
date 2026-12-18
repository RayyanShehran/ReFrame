"""Pasted lyrics timed to the words the local model heard in a song (docs/SONG_MODE.md).

Pure functions: no I/O. Cues follow the caption review rules: ordered, non-overlapping, inside
the output, nonempty, at most 200 characters and one line each (lines are the pasted ones).
"""

import difflib
import unicodedata

import captions

MAX_CHARS = 5000
MAX_LINES = 200
LINE_CHARS = 80  # A pasted line longer than this is split at words into several cues.
MATCHED = 0.2  # Below this share of pasted words heard, lines are spread over the vocals.
MIN_CUE = 0.3  # Seconds a cue keeps when the times are crowded (less if the song is too short).
WORD = 0.4  # Seconds per unheard word that sits beside heard words of its own line.


def normal(word):
    """Case-folded letters and digits only, so "Don't," matches "dont"."""
    return "".join(c for c in unicodedata.normalize("NFKC", word).casefold() if c.isalnum())


def lines_of(text):
    """The pasted lines, stripped and without blanks; long lines split at words."""
    lines = []
    for raw in text.splitlines():
        words = raw.split()
        piece = ""
        for word in words:
            joined = f"{piece} {word}" if piece else word
            if piece and len(joined) > LINE_CHARS:
                lines.append(piece)
                joined = word
            piece = joined[:200]
        if piece:
            lines.append(piece)
    return lines


def repair(spans, duration):
    """Make (start, end) spans ordered, non-overlapping and inside [0, duration], each at least
    MIN_CUE long (or an even share of the duration when there are too many)."""
    least = min(MIN_CUE, duration / (len(spans) + 1))
    out, previous = [], 0.0
    for start, end in spans:
        start = max(start, previous)
        end = max(end, start + least)
        out.append([start, end])
        previous = end
    limit = duration
    for span in reversed(out):  # Pull back anything pushed past the end.
        span[1] = min(span[1], limit)
        span[0] = min(span[0], span[1] - least)
        limit = span[0]
    return [(round(max(0.0, a), 3), round(b, 3)) for a, b in out]


def cues(lines, spans, duration):
    spans = repair(spans, duration)
    return [captions.Cue(start=a, end=b, text=line) for line, (a, b) in zip(lines, spans)]


def spread(lines, speech, duration):
    """Lines over the vocal regions (or the whole song), each in proportion to its length."""
    regions = speech or [(0.0, duration)]
    total = sum(b - a for a, b in regions)
    weights = [len(line) for line in lines]
    scale = total / sum(weights)

    def place(t):  # Speech-time offset -> song time.
        for a, b in regions:
            if t <= b - a:
                return a + t
            t -= b - a
        return regions[-1][1]

    spans, offset = [], 0.0
    for weight in weights:
        spans.append((place(offset), place(offset + weight * scale)))
        offset += weight * scale
    return spans


def align(text, words, speech, duration):
    """(cues, mode, matched, total) for pasted `text` against heard (start, end, word) `words`.

    Pasted and heard words are normalised and matched in order (difflib). A matched pasted word
    takes its heard word's times; unmatched words share the time between their matched
    neighbours, but at most 0.4 s each beside heard words of their own line. Each pasted line is
    a cue. With fewer than 20% of pasted words heard, mode is "spread":
    lines spread over the voice-activity regions instead."""
    lines = lines_of(text)
    tokens = [(i, w) for i, line in enumerate(lines) for w in line.split()]
    pasted = [normal(w) for _, w in tokens]
    heard = [normal(w) for _, _, w in words]
    matcher = difflib.SequenceMatcher(None, pasted, heard, autojunk=False)
    pairs = {
        block.a + k: block.b + k
        for block in matcher.get_matching_blocks()
        for k in range(block.size)
    }
    pairs = {a: b for a, b in pairs.items() if pasted[a]}  # Punctuation-only tokens never match.
    if len(pairs) < max(2, MATCHED * len(tokens)):
        return (
            cues(lines, spread(lines, speech, duration), duration),
            "spread",
            len(pairs),
            len(tokens),
        )
    start = speech[0][0] if speech else 0.0
    end = speech[-1][1] if speech else duration
    times, k = [None] * len(tokens), 0
    while k < len(tokens):
        if k in pairs:
            times[k] = words[pairs[k]][:2]
            k += 1
            continue
        run = k
        while k < len(tokens) and k not in pairs:
            k += 1
        left = (
            times[run - 1][1] if run else min(start, words[pairs[k]][0] if k < len(tokens) else end)
        )
        right = words[pairs[k]][0] if k < len(tokens) else max(end, left)
        step = (right - left) / (k - run)
        same_left = run > 0 and tokens[run - 1][0] == tokens[run][0]
        same_right = k < len(tokens) and tokens[k][0] == tokens[k - 1][0]
        if same_left != same_right:  # Keep a line's unheard edge next to its heard words.
            step = min(step, WORD)
            left = right - step * (k - run) if same_right else left
        for n in range(run, k):
            times[n] = (left + (n - run) * step, left + (n - run + 1) * step)
    spans = []
    for i in range(len(lines)):
        own = [times[n] for n, (line, _) in enumerate(tokens) if line == i]
        spans.append((own[0][0], own[-1][1]))
    return cues(lines, spans, duration), "lyrics", len(pairs), len(tokens)

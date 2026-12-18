"""Reference music rhythm (NumPy only) and snapping slot cuts to the output's music.

Onsets: log-band spectral flux, and the same below 150 Hz (the kick). Tempo: autocorrelation per
8 s window with a log-normal prior around 120 BPM; the pick's 3:4, 4:3, 2:3 and 3:2 relatives
are rechecked with the kick's autocorrelation added. Beats: Ellis (2007) dynamic programming with
the local tempo. Only beats in windows with a clear periodic pulse are kept, plus weaker
neighbours of those where the tempo holds and the beats still meet onsets; see docs/BEAT_SYNC.md.
"""

import math
from typing import Annotated

from pydantic import Field

import color_analysis as color

SR = 22050
HOP = 256
NFFT = 1024  # 46 ms: short enough to place a click within a hop or two.
RATE = SR / HOP  # Onset-envelope frames per second (about 86).
WINDOW_SECONDS, WINDOW_HOP_SECONDS = 8.0, 4.0
LOW_BPM, HIGH_BPM = 60, 200
CLEAR = 0.5  # Normalized autocorrelation: click tracks reach 0.9, the references 0.09-0.36.
CONTINUE = 0.4  # A weaker window next to a clear one keeps its beats if the tempo holds.
TEMPO_HOLD = 0.04  # Relative period change between neighbouring windows that still "holds".
ALIGN = 0.5  # A continued window's beats must meet onsets this well, relative to clear ones.
TIGHTNESS = 100
TOLERANCE_FRAMES = 2
MIN_SLOT_FRAMES = 3
LAG_MIN_CUTS = 6
MAX_BEATS = 1000
MAX_SLOTS = 60  # A sequence holds at most 60 slots.
LOW_HZ = 150
RATIOS = (4 / 3, 3 / 4, 3 / 2, 2 / 3)
Seconds = Annotated[float, Field(ge=0, le=120, allow_inf_nan=False)]


class Rhythm(color.Schema):
    tempo_bpm: float = Field(ge=0, le=HIGH_BPM, allow_inf_nan=False)
    strength: float = Field(ge=-1, le=1, allow_inf_nan=False)
    clear: bool
    beats: list[Seconds] = Field(default_factory=list, max_length=MAX_BEATS)


def onset_envelope(np, samples, low=False):
    """Positive log-band spectral flux per hop, centred frames, normalized to unit std.

    With `low`, returns (all bands, bands below LOW_HZ)."""
    y = np.concatenate([np.zeros(NFFT // 2), np.asarray(samples, np.float32), np.zeros(NFFT // 2)])
    count = 1 + (len(y) - NFFT) // HOP
    if count < 2:
        return np.zeros(max(count, 0))
    frames = np.lib.stride_tricks.as_strided(y, (count, NFFT), (y.strides[0] * HOP, y.strides[0]))
    spectrum = np.abs(np.fft.rfft(frames * np.hanning(NFFT).astype(np.float32), axis=1))
    freqs = np.fft.rfftfreq(NFFT, 1 / SR)
    edges = np.geomspace(30, 11000, 65)
    bands = np.stack(
        [spectrum[:, (freqs >= lo) & (freqs < hi)].sum(1) for lo, hi in zip(edges, edges[1:])], 1
    )
    rise = np.maximum(0, np.diff(np.log1p(100 * bands), axis=0))
    k = max(1, int(RATE * 0.5))
    out = []
    for part in (rise, rise[:, edges[1:] <= LOW_HZ]):
        flux = np.concatenate([[0.0], part.mean(1)])
        envelope = np.maximum(0, flux - np.convolve(flux, np.ones(k) / k, mode="same"))
        out.append(envelope / (envelope.std() + 1e-9))
    return tuple(out) if low else out[0]


def autocorrelation(np, envelope, lags):
    e = envelope - envelope.mean()
    energy = float(np.dot(e, e))
    if energy <= 0:
        return np.zeros(len(lags))
    return np.array([np.dot(e[:-lag], e[lag:]) for lag in lags]) / energy


def window_tempo(np, envelope, low=None):
    """(period in envelope frames, normalized autocorrelation of the strongest pulse).

    The strength, which decides clarity, always comes from `envelope` alone."""
    lags = np.arange(int(RATE * 60 / HIGH_BPM), int(RATE * 60 / LOW_BPM) + 1)
    lags = lags[lags < len(envelope) // 2]
    if not len(lags) or float(np.ptp(envelope)) <= 0:
        return RATE * 0.5, 0.0
    ac = autocorrelation(np, envelope, lags)
    bpm = 60 * RATE / lags
    prior = np.exp(-0.5 * np.log2(bpm / 120) ** 2)
    best = int(np.argmax(ac * prior))
    if low is None:
        return float(lags[best]), float(ac[best])
    # Hats and melody can repeat every 3 subdivisions while the kick marks every 4 (or the
    # reverse): try the 3:4, 4:3, 2:3 and 3:2 relatives of the pick, scored with the low band.
    # Octaves are left alone, because kicks often land on every other beat.
    score = (ac + autocorrelation(np, low, lags)) * prior
    choice = best
    for ratio in RATIOS:
        centre = int(round(lags[best] * ratio)) - int(lags[0])
        near = [i for i in range(centre - 1, centre + 2) if 0 <= i < len(lags)]
        if near:
            i = max(near, key=lambda i: score[i])
            if score[i] > score[choice]:
                choice = i
    return float(lags[choice]), float(ac[best])


def clear_windows(windows, aligned):
    """Which (start, period, strength) windows keep beats: those at CLEAR, and, once the song has
    one, aligned neighbours at CONTINUE or more whose tempo is within TEMPO_HOLD of a kept one."""
    keep = [s >= CLEAR for _, _, s in windows]
    grown = any(keep)
    while grown:
        grown = False
        for i, (_, period, strength) in enumerate(windows):
            if keep[i] or strength < CONTINUE or not aligned[i]:
                continue
            for j in (i - 1, i + 1):
                if 0 <= j < len(windows) and keep[j]:
                    if abs(period / windows[j][1] - 1) <= TEMPO_HOLD:
                        keep[i] = grown = True
                        break
    return keep


def analyze(np, samples):
    """Rhythm of a mono SR signal: local tempo, clarity, and the clear beats in seconds."""
    envelope, low = onset_envelope(np, samples, low=True)
    n = len(envelope)
    if n < RATE * 2:
        return Rhythm(tempo_bpm=0, strength=0, clear=False)
    size, hop = int(RATE * WINDOW_SECONDS), int(RATE * WINDOW_HOP_SECONDS)
    starts = list(range(0, max(1, n - size + 1), hop))
    if starts[-1] + size < n:
        starts.append(max(0, n - size))
    windows = [(s, *window_tempo(np, envelope[s : s + size], low[s : s + size])) for s in starts]
    centres = np.array([s + min(size, n - s) / 2 for s, _, _ in windows])
    frame = np.arange(n)
    period = np.interp(frame, centres, [p for _, p, _ in windows])
    nearest = np.abs(frame[:, None] - centres[None, :]).argmin(1)
    # Dynamic programming: each beat is preceded by one about a local period earlier.
    score = envelope.astype(float).copy()
    back = np.full(n, -1)
    for i in range(n):
        lo, hi = i - int(2 * period[i]), i - int(period[i] / 2)
        if hi <= 0:
            continue
        previous = np.arange(max(0, lo), hi)
        candidates = score[previous] - TIGHTNESS * np.log((i - previous) / period[i]) ** 2
        j = int(np.argmax(candidates))
        if candidates[j] > 0:
            score[i] += candidates[j]
            back[i] = previous[j]
    tail = np.arange(max(0, n - int(period[-1])), n)
    i = int(tail[np.argmax(score[tail])])
    found = []
    while i >= 0:
        found.append(i)
        i = back[i]
    # Phase check: beats on onset peaks (+-2 frames) as well as in the song's clear windows.
    peak = np.lib.stride_tricks.sliding_window_view(np.pad(envelope, 2), 5).max(1)
    tracked = np.array(found)

    def alignment(chosen):
        beats_in = tracked[np.isin(nearest[tracked], chosen)]
        region = peak[np.isin(nearest, chosen)]
        return float(peak[beats_in].mean() / region.mean()) if len(beats_in) else 0.0

    base = alignment([i for i, (_, _, s) in enumerate(windows) if s >= CLEAR])
    aligned = [alignment([i]) >= ALIGN * base for i in range(len(windows))]
    clear = np.array(clear_windows(windows, aligned))[nearest]
    # The tracker keeps its grid going through silence; beats belong where the music plays.
    strong = np.nonzero(envelope >= 2)[0]
    first, last = (strong[0], strong[-1]) if len(strong) else (n, -1)
    margin = 0.1 * RATE
    beats = [
        round(f / RATE, 4)
        for f in reversed(found)
        if clear[f] and first - margin <= f <= last + margin
    ][:MAX_BEATS]
    periods = [p for _, p, s in windows if s >= CLEAR] or [p for _, p, _ in windows]
    tempo_period = float(np.median(periods))
    return Rhythm(
        tempo_bpm=round(60 * RATE / tempo_period, 2),
        strength=round(max(s for _, _, s in windows), 4),
        clear=bool(beats),
        beats=beats,
    )


def nearest(times, t):
    return min(times, key=lambda b: abs(b - t))


def cut_lag(cuts, reference_beats):
    """The editor's steady cut delay after the beat, in seconds, or 0 without a clear one.

    Offsets are each cut's signed distance to its nearest beat, for cuts within half the median
    beat period of one. Their median is the lag when there are at least 6 such cuts, more than
    half lie within 1 frame of it, and it is over 1 frame and at most a quarter beat.
    """
    gaps = sorted(b - a for a, b in zip(reference_beats, reference_beats[1:]))
    if not gaps:
        return 0.0
    period = gaps[len(gaps) // 2]
    offsets = [t - nearest(reference_beats, t) for t in (c / 30 for c in cuts)]
    offsets = sorted(o for o in offsets if abs(o) < period / 2)
    if len(offsets) < LAG_MIN_CUTS:
        return 0.0
    lag = offsets[len(offsets) // 2]
    tight = sum(abs(o - lag) <= 1 / 30 + 1e-9 for o in offsets)
    # Under a frame is jitter the 2-frame window covers; over a quarter beat is syncopation.
    if 2 * tight <= len(offsets) or abs(lag) <= 1 / 30 or abs(lag) > period / 4:
        return 0.0
    return lag


def snap(cuts, reference_beats, output_beats, total_frames):
    """Move on-beat cuts onto the output music's beats, keeping their phase against the beat.

    `cuts` are slot boundaries in 30 fps frames on the reference timeline. A cut within 2 frames
    of a reference beat plus the editor's steady lag (`cut_lag`, usually 0) moves to the nearest
    output beat plus the same phase, when that moves it by 2 frames or less than half the local
    beat period, and keeps every slot at least 3 frames long. Returns (cuts, moved).
    """
    result, moved = list(cuts), 0
    if not reference_beats or not output_beats:
        return result, moved
    tolerance = TOLERANCE_FRAMES / 30 + 1e-9
    lag = cut_lag(cuts, reference_beats)
    for index, cut in enumerate(cuts):
        t = cut / 30
        beat = nearest(reference_beats, t - lag)
        if abs(t - lag - beat) > tolerance:
            continue  # Off-beat in the reference: keep it off-beat.
        frame = math.floor((nearest(output_beats, t - lag) + t - beat) * 30 + 0.5)
        # Up to half a beat any offset lands on its own beat; further would mean a missing one.
        gaps = [b - a for a, b in zip(reference_beats, reference_beats[1:]) if beat in (a, b)]
        half = min(gaps) * 15 if gaps else 0
        if frame == cut or (abs(frame - cut) > TOLERANCE_FRAMES and abs(frame - cut) >= half):
            continue
        before = result[index - 1] if index else 0
        after = cuts[index + 1] if index + 1 < len(cuts) else total_frames
        if frame - before < MIN_SLOT_FRAMES or after - frame < MIN_SLOT_FRAMES:
            continue
        result[index], moved = frame, moved + 1
    return result, moved


def grid_cuts(beat_times, every=2, total_frames=3600, min_frames=MIN_SLOT_FRAMES):
    """Song-mode slot cuts on every `every`th beat, in 30 fps frames, and the step used.

    Beats at or past `total_frames` (at most the song's first 120 s) are ignored, and a cut
    closer than `min_frames` to the previous cut or to the end is dropped. While that leaves more
    than 60 slots the step doubles: every 2 beats, then 4, then 8.
    """
    frames = [math.floor(t * 30 + 0.5) for t in beat_times]
    step = every
    while True:
        cuts = []
        for frame in frames[::step]:
            previous = cuts[-1] if cuts else 0
            if frame - previous >= min_frames and total_frames - frame >= min_frames:
                cuts.append(frame)
        if len(cuts) < MAX_SLOTS:
            return cuts, step
        step *= 2


# Song cutting styles (docs/SONG_MODE.md). Each turns the song's beats into candidate cut frames
# and a step per candidate; `style_cuts` then walks them, widening while over 60 slots.
STYLES = ("every_1", "every_2", "every_4", "strong", "energy")
FALLBACK_STRENGTH = 0.3  # Below this the unclear song's tempo is noise: use DEFAULT_SPACING.
DEFAULT_SPACING = 1.0  # Seconds: 2 beats at 120 BPM.
FALLBACK_BEATS = {"every_1": 1, "every_2": 2, "every_4": 4, "strong": 4, "energy": 2}
ENERGY_STEPS = (4, 2, 1)  # Beats per cut in the quietest, middle and loudest third of the song.
INTRO_SPLIT = 1.5  # An intro longer than 1.5 typical slots is split into slots of that length.
GAP_SPLIT = 2.0  # So is a beatless stretch or outro over 2 (shorter is a missed beat or two).
ENERGY_SECONDS = 2.0  # Loudness is the RMS over +-2 s: the section, not a single hit.


def beat_features(np, samples, beat_times):
    """(accent, energy) per beat: the kick onset peak within 2 frames, and the loudness in dB
    over +-2 s. Accent finds downbeats; energy finds loud and quiet sections."""
    _, low = onset_envelope(np, samples, low=True)
    n = len(low)
    if not n or not beat_times:
        return [], []
    peak = np.lib.stride_tricks.sliding_window_view(np.pad(low, 2), 5).max(1)
    power = np.concatenate([[0.0], np.cumsum(np.asarray(samples, np.float64) ** 2)])
    half = int(ENERGY_SECONDS * SR)
    accent, energy = [], []
    for t in beat_times:
        accent.append(round(float(peak[min(n - 1, int(round(t * RATE)))]), 4))
        centre = int(t * SR)
        lo, hi = max(0, centre - half), min(len(samples), centre + half)
        mean = (power[hi] - power[lo]) / max(1, hi - lo)
        energy.append(round(float(10 * np.log10(mean + 1e-10)), 3))
    return accent, energy


def downbeats(beat_times, accent):
    """The bar's first beats, assuming 4 beats to a bar.

    The beats are split into runs where no gap exceeds 1.5 median beat periods. In each run the
    phase (0-3) whose beats have the loudest kicks on average marks the downbeats."""
    if not beat_times:
        return []
    gaps = sorted(b - a for a, b in zip(beat_times, beat_times[1:]))
    period = gaps[len(gaps) // 2] if gaps else 0
    runs, start = [], 0
    for i in range(1, len(beat_times) + 1):
        if i == len(beat_times) or beat_times[i] - beat_times[i - 1] > 1.5 * period:
            runs.append(range(start, i))
            start = i
    chosen = []
    for run in runs:
        indexes = list(run)
        phase = max(
            range(min(4, len(indexes))),
            key=lambda p: sum(accent[i] for i in indexes[p::4]) / len(indexes[p::4]),
        )
        chosen.extend(indexes[phase::4])
    return [beat_times[i] for i in chosen]


def energy_steps(energy):
    """Beats per cut for each beat: 1 in the loudest third of the song, 2 in the middle, 4 in the
    quietest."""
    ranked = sorted(energy)
    low, high = ranked[len(ranked) // 3], ranked[(2 * len(ranked)) // 3]
    return [ENERGY_STEPS[(e >= low) + (e >= high)] for e in energy]


def style_cuts(times, steps, total_frames, min_frames=MIN_SLOT_FRAMES, intro=True):
    """(cuts, widen, intro slots) for candidate cut times in seconds and a step per candidate.

    From the first candidate, each cut moves on by its step (times `widen`). A cut closer than
    `min_frames` to the previous cut or to the end is dropped. An intro before the first cut that
    is longer than 1.5 typical slots is split evenly into slots near the median slot length, and
    so is a stretch over 2 typical slots between candidates or after the last one. While that
    leaves more than 60 slots, `widen` doubles."""
    frames = [math.floor(t * 30 + 0.5) for t in times]
    widen = 1
    while True:
        cuts, i = [], 0
        while i < len(frames):
            previous = cuts[-1] if cuts else 0
            if frames[i] - previous >= min_frames and total_frames - frames[i] >= min_frames:
                cuts.append(frames[i])
            i += steps[i] * widen
        added, filled = [], []
        if intro and len(cuts) >= 2:
            gaps = sorted(b - a for a, b in zip(cuts, cuts[1:]))
            typical = gaps[len(gaps) // 2]
            # Only a late first beat makes an intro; a first slot long by the style's step is not.
            if cuts[0] == frames[0] and cuts[0] > INTRO_SPLIT * typical:
                added = split(0, cuts[0], typical, min_frames)
            # Beatless stretches between beats, and after the last one, split the same way.
            ends = [f for f in frames if f < total_frames] + [total_frames]
            for start, end in zip(ends, ends[1:]):
                if end - start > GAP_SPLIT * typical:
                    filled += split(start, end, typical, min_frames)
        if len(cuts) + len(added) + len(filled) < MAX_SLOTS:
            merged = []
            for cut in sorted(set(added + cuts + filled)):
                if cut - (merged[-1] if merged else 0) >= min_frames and (
                    total_frames - cut >= min_frames
                ):
                    merged.append(cut)
            return merged, widen, len(added)
        widen *= 2


def split(start, end, typical, min_frames):
    """Cuts inside (start, end) frames that split it into even slots near `typical` frames."""
    pieces = max(1, min(round((end - start) / typical), (end - start) // min_frames))
    return [start + (end - start) * k // pieces for k in range(1, pieces)]


def fallback_spacing(rhythm, style):
    """Seconds between cuts for a song without a clear beat: the style's beats at the estimated
    tempo when its pulse is at least FALLBACK_STRENGTH, else DEFAULT_SPACING."""
    if rhythm.strength >= FALLBACK_STRENGTH and LOW_BPM <= rhythm.tempo_bpm <= HIGH_BPM:
        return round(FALLBACK_BEATS[style] * 60 / rhythm.tempo_bpm, 3)
    return DEFAULT_SPACING


def song_cuts(rhythm, total_frames, style="every_2", min_frames=MIN_SLOT_FRAMES, features=None):
    """(cuts, widen, intro slots, fallback seconds or None) for a song's cutting style.

    `features` is (accent, energy) per beat, needed by "strong" and "energy"."""
    if not rhythm.beats:
        spacing = fallback_spacing(rhythm, style)
        times = [spacing * k for k in range(1, int(total_frames / 30 / spacing) + 1)]
        cuts, widen, _ = style_cuts(times, [1] * len(times), total_frames, min_frames, False)
        return cuts, widen, 0, spacing
    times = rhythm.beats
    if style == "strong":
        times = downbeats(times, features[0])
        steps = [1] * len(times)
    elif style == "energy":
        steps = energy_steps(features[1])
    else:
        steps = [int(style.split("_")[1])] * len(times)
    cuts, widen, intro = style_cuts(times, steps, total_frames, min_frames)
    return cuts, widen, intro, None

import pytest

np = pytest.importorskip("numpy")  # Optional visual extra; CI installs it (conftest.py).

import beats  # noqa: E402

FRAME = 1 / 30


def clicks(times, duration, seed=0):
    """Percussive clicks (decaying noise bursts) at `times` over a quiet noise floor."""
    rng = np.random.default_rng(seed)
    y = 0.01 * rng.standard_normal(int(duration * beats.SR))
    n = int(0.03 * beats.SR)
    burst = rng.standard_normal(n) * np.exp(-np.arange(n) / (0.005 * beats.SR))
    for t in times:
        i = int(t * beats.SR)
        y[i : i + n] += 0.8 * burst[: len(y) - i]
    return y.astype(np.float32)


def near(found, truth, tolerance=FRAME):
    """Share of `truth` times with a `found` time within `tolerance`."""
    found = np.asarray(found)
    if not len(found):
        return 0.0
    return float(np.mean([np.min(np.abs(found - t)) <= tolerance for t in truth]))


def test_a_known_tempo_gives_clear_beats_on_the_clicks():
    truth = np.arange(0.5, 12, 0.5)  # 120 BPM
    rhythm = beats.analyze(np, clicks(truth, 12.5))
    assert rhythm.clear
    assert rhythm.tempo_bpm == pytest.approx(120, abs=2)
    assert near(rhythm.beats, truth) >= 0.9  # Beats on the clicks, within a frame...
    assert near(truth, rhythm.beats) >= 0.9  # ...and no beats between them.


def test_a_tempo_change_is_followed():
    first = np.arange(0.5, 8, 0.5)  # 120 BPM, then 90 BPM.
    second = 8 + np.arange(0, 8, 60 / 90)
    rhythm = beats.analyze(np, clicks(np.concatenate([first, second]), 16.5))
    assert rhythm.clear
    assert near(rhythm.beats, first) >= 0.85
    assert near(rhythm.beats, second) >= 0.85


def kick_and_hats(kicks, hats, duration, seed=0):
    """A 55 Hz kick at `kicks` and high, bright hats at `hats` over a quiet noise floor."""
    rng = np.random.default_rng(seed)
    y = 0.01 * rng.standard_normal(int(duration * beats.SR))
    t = np.arange(int(0.15 * beats.SR)) / beats.SR
    kick = 0.9 * np.sin(2 * np.pi * 55 * t) * np.exp(-t / 0.05)
    n = int(0.03 * beats.SR)
    hat = 1.5 * np.diff(rng.standard_normal(n + 1)) * np.exp(-np.arange(n) / (0.005 * beats.SR))
    for times, burst in ((kicks, kick), (hats, hat)):
        for s in times:
            i = int(s * beats.SR)
            y[i : i + len(burst)] += burst[: len(y) - i]
    return y.astype(np.float32)


def test_a_kick_every_beat_wins_over_hats_every_three_subdivisions():
    # 90 BPM: the kick marks every 0.667 s beat, the hats repeat every 3 sixteenths (0.5 s).
    # The hats alone read as 120 BPM, a 4:3 misread.
    kicks = np.arange(0.2, 16, 60 / 90)
    rhythm = beats.analyze(np, kick_and_hats(kicks, np.arange(0.2, 16, 0.5), 16.5))
    assert rhythm.clear
    assert rhythm.tempo_bpm == pytest.approx(90, abs=2)
    assert near(rhythm.beats, kicks) >= 0.9
    assert near(kicks, rhythm.beats) >= 0.9


def test_the_reverse_ratio_also_follows_the_kick():
    kicks = np.arange(0.2, 16, 0.5)  # 120 BPM kick under hats every 0.667 s.
    rhythm = beats.analyze(np, kick_and_hats(kicks, np.arange(0.2, 16, 60 / 90), 16.5))
    assert rhythm.clear
    assert rhythm.tempo_bpm == pytest.approx(120, abs=2)
    assert near(rhythm.beats, kicks) >= 0.9


def test_a_kick_on_every_other_beat_keeps_the_beat_tempo():
    hats = np.arange(0.2, 16, 0.5)  # 120 BPM hats; the kick on every other beat is not halved.
    rhythm = beats.analyze(np, kick_and_hats(np.arange(0.2, 16, 1.0), hats, 16.5))
    assert rhythm.tempo_bpm == pytest.approx(120, abs=2)
    assert near(rhythm.beats, hats) >= 0.9


def test_the_kick_never_changes_clarity():
    y = kick_and_hats(np.arange(0.2, 16, 60 / 90), np.arange(0.2, 16, 0.5), 16.5)
    envelope, low = beats.onset_envelope(np, y, low=True)
    window = slice(0, int(beats.RATE * beats.WINDOW_SECONDS))
    alone = beats.window_tempo(np, envelope[window])
    with_kick = beats.window_tempo(np, envelope[window], low[window])
    assert with_kick[1] == alone[1]  # Same strength: the kick only picks among related tempi.
    assert 60 * beats.RATE / alone[0] == pytest.approx(120, abs=2)
    assert 60 * beats.RATE / with_kick[0] == pytest.approx(90, abs=2)


def test_audio_without_a_beat_has_no_clear_beats():
    rng = np.random.default_rng(3)
    random_hits = np.sort(rng.uniform(0.2, 12, 24))  # Irregular sound events, no pulse.
    rhythm = beats.analyze(np, clicks(random_hits, 12.5, seed=3))
    assert not rhythm.clear
    assert rhythm.beats == []


def test_on_beat_cuts_follow_the_music_when_it_is_offset():
    reference_beats = [0.5 * k for k in range(1, 20)]
    cuts = [30, 60, 90, 120]  # Every 2nd beat.
    music = [b - FRAME for b in reference_beats]  # The output plays the music one frame early.
    snapped, moved = beats.snap(cuts, reference_beats, music, total_frames=300)
    assert snapped == [29, 59, 89, 119] and moved == 4
    assert np.diff(snapped).tolist() == [30, 30, 30]  # Still every 2nd beat.


def test_on_beat_cuts_follow_music_offset_by_more_than_two_frames():
    reference_beats = [0.5 * k for k in range(1, 20)]
    cuts = [30, 60, 90, 120]
    music = [b - 0.10 for b in reference_beats]  # 3 frames early.
    assert beats.snap(cuts, reference_beats, music, total_frames=300) == ([27, 57, 87, 117], 4)
    music = [b - 7 * FRAME for b in reference_beats]  # Just under half the 15-frame beat.
    assert beats.snap(cuts, reference_beats, music, total_frames=300) == ([23, 53, 83, 113], 4)


def test_a_small_offset_moves_cuts_as_before():
    reference_beats = [0.5 * k for k in range(1, 20)]
    cuts = [30, 60, 90]
    music = [b - 0.05 for b in reference_beats]  # 1.5 frames rounds to one frame.
    assert beats.snap(cuts, reference_beats, music, total_frames=300) == ([29, 59, 89], 3)


def test_a_cut_does_not_jump_half_a_beat_or_more_to_a_distant_music_beat():
    reference_beats = [0.5 * k for k in range(1, 20)]
    cuts = [30, 60]
    music = [2.0 - 8 * FRAME]  # The only output beat: 8 frames from cut 60, 22 from cut 30.
    assert beats.snap(cuts, reference_beats, music, total_frames=300) == (cuts, 0)


def test_a_cut_keeps_its_phase_against_the_beat():
    reference_beats = [1.0, 2.0]
    cuts = [31]  # One frame after its beat.
    music = [b - 2 * FRAME for b in reference_beats]
    assert beats.snap(cuts, reference_beats, music, total_frames=90) == ([29], 1)


def test_at_offset_zero_the_reference_cuts_are_kept_exactly():
    reference_beats = [0.5 * k for k in range(1, 20)]
    cuts = [31, 59, 92]  # Within 2 frames of a beat, but not exactly on it.
    assert beats.snap(cuts, reference_beats, reference_beats, total_frames=300) == (cuts, 0)


def test_off_beat_reference_cuts_are_not_snapped():
    reference_beats = [0.5 * k for k in range(1, 20)]
    cuts = [38, 68]  # A quarter second after the beat: deliberately off-beat.
    for offset in (FRAME, 0.10):
        music = [b - offset for b in reference_beats]
        assert beats.snap(cuts, reference_beats, music, total_frames=300) == (cuts, 0)


def test_no_clear_beats_falls_back_to_the_reference_cuts():
    cuts = [30, 60]
    assert beats.snap(cuts, [], [], total_frames=300) == (cuts, 0)
    assert beats.snap(cuts, [1.0, 2.0], [], total_frames=300) == (cuts, 0)


def test_snapping_follows_a_tempo_change():
    reference_beats = [0.5 * k for k in range(1, 16)] + [8 + k * 60 / 90 for k in range(12)]
    cuts = [round(b * 30) for b in reference_beats[::2]]
    music = [b - FRAME for b in reference_beats]
    snapped, moved = beats.snap(cuts, reference_beats, music, total_frames=480)
    assert moved == len(cuts)
    assert snapped == [c - 1 for c in cuts]


def test_snapping_never_makes_a_slot_shorter_than_three_frames():
    # A 3-frame montage shot: moving the on-beat cut two frames earlier would leave 1 frame.
    reference_beats = [33 / 30]
    cuts = [30, 33, 36]
    music = [31 / 30]
    assert beats.snap(cuts, reference_beats, music, total_frames=90) == (cuts, 0)


def test_a_wider_move_never_makes_a_slot_shorter_than_three_frames():
    # Cut 26 is off-beat and stays; moving on-beat cut 30 three frames earlier would leave 1.
    reference_beats = [0.5 * k for k in range(1, 20)]
    cuts = [26, 30, 60]
    music = [b - 0.10 for b in reference_beats]
    assert beats.snap(cuts, reference_beats, music, total_frames=300) == ([26, 30, 57], 1)


def quiet_stretch(noise):
    """120 BPM clicks over 24 s with background noise; from 8 to 16 s the music drops to 30%
    under extra noise, so the 8-16 s window's pulse weakens."""
    truth = np.arange(0.5, 24, 0.5)
    rng = np.random.default_rng(2)
    y = clicks(truth, 24.5, seed=1) + 0.03 * rng.standard_normal(int(24.5 * beats.SR))
    a, b = 8 * beats.SR, 16 * beats.SR
    y[a:b] = 0.3 * y[a:b] + noise * rng.standard_normal(b - a)
    return truth, y.astype(np.float32)


def window_strengths(y):
    envelope, low = beats.onset_envelope(np, y, low=True)
    size, hop = int(beats.RATE * 8), int(beats.RATE * 4)
    return [
        beats.window_tempo(np, envelope[s : s + size], low[s : s + size])[1]
        for s in range(0, len(envelope) - size + 1, hop)
    ]


def test_beats_continue_through_a_quieter_stretch_while_the_tempo_holds():
    truth, y = quiet_stretch(0.09)
    assert beats.CONTINUE <= window_strengths(y)[2] < beats.CLEAR  # The dip alone is unclear.
    rhythm = beats.analyze(np, y)
    dip = truth[(truth > 8) & (truth < 16)]
    assert near(rhythm.beats, dip) == 1  # Every beat in the dip is kept, on its click...
    assert near(truth, rhythm.beats) >= 0.95  # ...and no beats between them.


def test_a_dip_below_the_continuation_floor_still_loses_its_beats():
    truth, y = quiet_stretch(0.12)
    assert window_strengths(y)[2] < beats.CONTINUE
    rhythm = beats.analyze(np, y)
    assert near(rhythm.beats, truth[(truth > 10) & (truth < 14)]) == 0


def test_continuation_needs_a_clear_neighbour_a_steady_tempo_and_onsets():
    aligned = [True] * 4
    weak = [(0, 43.0, 0.45)] * 4
    assert beats.clear_windows(weak, aligned) == [False] * 4  # No beat anywhere: none found.
    chain = [(0, 43.0, 0.6), (0, 43.0, 0.45), (0, 43.5, 0.42), (0, 43.0, 0.3)]
    assert beats.clear_windows(chain, aligned) == [True, True, True, False]
    faster = [(0, 43.0, 0.6), (0, 40.0, 0.45), (0, 43.0, 0.6), (0, 43.0, 0.45)]
    assert beats.clear_windows(faster, aligned) == [True, False, True, True]
    off_onsets = [True, False, True, True]
    assert beats.clear_windows(chain, off_onsets) == [True, False, False, False]


def test_no_beat_references_with_moderate_pulses_still_find_no_beats():
    rng = np.random.default_rng(5)
    for seed in range(3):
        hits = np.sort(rng.uniform(0.2, 20, 50))
        rhythm = beats.analyze(np, clicks(hits, 20.5, seed=seed))
        assert not rhythm.clear and rhythm.beats == []


BEATS_120 = [0.5 * k for k in range(1, 20)]


def test_a_steady_75_ms_lag_now_snaps():
    # fk90: the editor cuts ~2.25 frames after every beat, so the 2-frame window missed them.
    cuts = [round((b + 0.075) * 30) for b in BEATS_120[1:17:2]]  # 2 frames late after rounding.
    assert beats.snap(cuts, BEATS_120, BEATS_120, total_frames=300)[0] == cuts
    cuts = [c + 1 for c in cuts]  # 3 frames late: off-beat without the lag.
    assert beats.cut_lag(cuts, BEATS_120) == pytest.approx(0.10)
    music = [b - 0.10 for b in BEATS_120]
    assert beats.snap(cuts, BEATS_120, music, total_frames=300) == ([c - 3 for c in cuts], 8)


def test_scattered_offsets_find_no_lag():
    rng = np.random.default_rng(0)
    cuts = [round(b * 30) + int(rng.integers(-6, 7)) for b in BEATS_120[:16]]
    assert beats.cut_lag(cuts, BEATS_120) == 0
    cuts = [round(b * 30) + d for b, d in zip(BEATS_120, [3, -4, 6, 0, -2, 5, -6, 4])]
    assert beats.cut_lag(cuts, BEATS_120) == 0


def test_a_lag_under_a_frame_or_over_a_quarter_beat_is_not_a_lag():
    on_beat = [round(b * 30) for b in BEATS_120[:10]]
    assert beats.cut_lag(on_beat, BEATS_120) == 0
    assert beats.cut_lag([c + 1 for c in on_beat], BEATS_120) == 0  # One frame: jitter.
    assert beats.cut_lag([c + 5 for c in on_beat], BEATS_120) == 0  # A third of a beat.
    assert beats.cut_lag([c + 3 for c in on_beat[:5]], BEATS_120) == 0  # Too few cuts.


def test_deliberate_off_beat_cuts_stay_put_beside_a_lag():
    lagged = [round(b * 30) + 3 for b in BEATS_120[:8]]
    off = [lagged[2] + 8, lagged[5] + 8]  # Half a beat later than the lag: off-beat.
    cuts = sorted(lagged + off)
    music = [b - 0.10 for b in BEATS_120]
    snapped, moved = beats.snap(cuts, BEATS_120, music, total_frames=300)
    assert moved == 8 and all(snapped[cuts.index(c)] == c for c in off)


def test_a_lag_never_makes_a_slot_shorter_than_three_frames():
    lagged = [round(b * 30) + 3 for b in BEATS_120[:8]]
    cuts = sorted(lagged + [lagged[3] - 3])  # A 3-frame shot before a lagged cut.
    music = [b - 0.10 for b in BEATS_120]
    snapped, _ = beats.snap(cuts, BEATS_120, music, total_frames=300)
    assert min(np.diff([0, *snapped, 300])) >= beats.MIN_SLOT_FRAMES
    assert snapped[cuts.index(lagged[3])] == lagged[3]


def test_zero_lag_gives_todays_result():
    cuts = [round(b * 30) for b in BEATS_120[:10]] + [round(BEATS_120[11] * 30) + 6]
    assert beats.cut_lag(cuts, BEATS_120) == 0
    music = [b - 0.10 for b in BEATS_120]
    expected = [c - 3 for c in cuts[:10]] + [cuts[10]]
    assert beats.snap(cuts, BEATS_120, music, total_frames=330) == (expected, 10)

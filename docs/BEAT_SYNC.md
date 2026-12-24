# Cuts on the music

Makes sequence slots cut where the reference cuts against its music. Design note written before
implementation; evidence is appended below once it exists.

## Findings that shape the design

Evidence lives in `evidence/beats/` in the isolated e2e copy.

- **One timeline:** every slot copies its reference shot's interval, so the output timeline is
  the reference timeline. With reference audio at offset 0, a slot boundary at a reference cut
  lands on the same musical moment as in the reference.
- **Today's music errors are missing cuts:** the exported cuts that exist sit exactly on true
  reference cuts, but slots come from scdet pacing, which misses 4 of 18 handwritten cuts and 8 of
  21 printed cuts. The missed cuts are the ones that carry the rhythm:
  - handwritten's ~1.76 s bar cuts;
  - printed's 3–5-frame montage cuts on a fast tick.
- **Detected beats are not reliable on these tracks:**
  - Handwritten is ambient music under dialogue with no clear beat (autocorrelation strength
    0.24); its cuts are on beat at chance rates.
  - Printed's montage follows a pulse rate, but whole frames make the phase wander ±1–2 frames.

  Snapping the references' own cuts to detected beats would move correct cuts away from the
  reference.

## Design

1. **Pacing finds every cut** (pacing blueprint schema **2**, algorithm `scdet-cut-detector-v3`; v2 before the caption-robust detector, see [CAMERA_MOTION.md](CAMERA_MOTION.md)).
   - The pacing operation keeps scdet and adds the camera-motion cut detector
     (`camera_motion.cut_frames`, PR #11) on its own 192-pixel 30 fps gray decode.
   - A detected cut within 2 frames of an scdet cut is the same cut, and the scdet timestamp is
     kept. Other detected cuts are added at `frame / 30`, and so are [cuts hidden by a
     blur](TRANSITIONS.md#cuts-hidden-by-a-blur).
   - The blueprint keeps both lists (`scdet_cut_timestamps`, `detected_cut_frames`) and their
     union as `candidate_cut_timestamps`.
   - Without NumPy (optional extra) the detector is `unavailable` and pacing is scdet only, as
     before.
2. **The reference's rhythm is measured** (`beats.py`, NumPy only, no new dependency).
   - The pacing operation decodes the reference audio (mono, 22,050 Hz, bounded) and computes:
     - a spectral-flux onset envelope;
     - a tempo per 8 s window (autocorrelation with a prior around 120 BPM). Since pacing
       `scdet-cut-detector-v4`, the pick's 3:4, 4:3, 2:3 and 3:2 relatives are rechecked with
       the autocorrelation of the onsets below 150 Hz (the kick) added, and the best one is
       kept. Octaves are not rechecked, and the window's strength stays that of the full-band
       pick;
     - dynamic-programming beats that follow the local tempo.
   - A window's beats are **clear** when its autocorrelation strength reaches the threshold
     (0.5) calibrated by the synthetic tests. Only clear beats are kept.
   - **Weaker stretches** (since `scdet-cut-detector-v5`): 0.5 stays the gate for "this song
     has a beat". Once a song has a clear window, a neighbouring window also keeps its beats
     when all of these hold (`beats.clear_windows`, repeated so a chain can grow):
     - its strength is at least 0.4 (`CONTINUE`);
     - its tempo period is within 4% of a kept neighbour's (`TEMPO_HOLD`);
     - **phase check:** its tracked beats sit on onset peaks (±2 envelope frames, against the
       window's mean) at least half as well as the beats in the song's clear windows
       (`ALIGN`).
     A song with no clear window keeps no beats, whatever its weaker windows score.
   - The blueprint stores tempo, strength and clear beats as `rhythm` (null without audio or
     NumPy). Like the other analyses it is an observation; it is not a setting.
3. **Slots follow every cut** (sequence schema **2**, algorithm `reference-slots-30fps-v2`).
   - Slot generation uses the schema-2 pacing shots, so slots cut at every true cut.
   - **Very short shots:**
     - shots of 3 frames or more stay their own slots, because the printed montage's 3–5-frame
       shots are its rhythm;
     - a 1–2-frame piece (a flash or scdet jitter, never a true shot in the references) joins the
       previous slot, after the weaker of two [double cuts](TRANSITIONS.md#double-cuts) is skipped;
     - a detected flash's cuts become one cut with a flash effect first
       ([TRANSITIONS.md](TRANSITIONS.md)).
     - [plain black](TRANSITIONS.md#plain-black) goes on the end of the slot before it, or the
       start of the first slot.
   - The 60-slot cap still applies.
4. **Beat snapping only where it can help.** The output's music is known only for `reference`
   and `mix` audio: output time t plays reference audio at t + offset. For each reference cut:
   - If the cut is within 2 frames of a clear reference beat (an on-beat cut, phase φ = cut −
     beat), it moves to the nearest clear output beat plus φ, but only when that moves it by 2
     frames or fewer, or by less than half the local beat period (the shorter gap to the
     neighbouring reference beats), and keeps every slot at least 3 frames long. Before
     2026-12-15 the cap was 2 frames, so an offset of 3+ frames moved nothing.
   - **Editor lag** (`beats.cut_lag`): some editors cut a steady few frames after the beat.
     Each cut's signed offset to its nearest reference beat is taken, for cuts within half the
     median beat period of one. Their median is the lag when there are at least 6 such cuts,
     more than half lie within 1 frame of it, and it is over 1 frame and at most a quarter
     beat. Then the on-beat test is "within 2 frames of beat + lag", and the target is the
     output beat nearest cut − lag, plus the cut's own phase. Otherwise the lag is 0 and
     snapping is exactly as before: a lag under a frame is jitter the 2-frame window already
     covers, and one over a quarter beat is syncopation.
   - Off-beat cuts, `original`/`mute` audio, and music without clear beats keep the reference's
     cut timing: the fallback.
   - At offset 0 the output beats are the reference beats, so every cut stays exactly where the
     reference cut. The reference's own pattern (every beat, every 2nd or 4th beat, or
     off-beat) carries over unchanged.
   - The sequence records what it was synced to (`music`: audio mode, offset, whether beats
     were clear, how many cuts moved).
   - The mode is the saved audio choice. Generation also passes its requested mode
     (`Generate.audio_mode`), because it saves the audio choice only after the slots. Before
     2026-11-24, every new project's first generation synced to the default `original`, so it
     never snapped. That was found on the third reference, a new project.
5. **Old data becomes stale through existing bindings.**
   - A saved v1 pacing result fails its ready check with `algorithm_changed`, so the next
     generation (or an explicit Analyze) re-runs pacing.
   - Sequences and edit plans are bound to the pacing operation, so they turn stale. Assignments
     are not silently changed, and rendering a stale sequence returns 409 until slots are
     regenerated, as for any pacing change.
   - Saved v1 sequences still load.
6. **Camera motion and captions are unchanged.** Motion already splits pacing shots at the same
   detected cuts, so its shots, curves and timing stay the same. Slots now begin at those shot
   boundaries, so motion curves line up with slot starts. Captions use reference/output time,
   which is unchanged.

## Bounds and timing

- **Decodes:** the video decode reuses camera motion's bounds (30 s, 80 MiB raw). The audio
  decode is capped at 16 MiB and 30 s.
- **Shared limit:** both decodes and the beat analysis run inside pacing's existing 120-second
  operation bound, with the same staging, containment and failure handling.
- **Failure:** exceeding a bound fails pacing, as today.
- **Logging:** stage times are saved in the blueprint (`timings`) and logged.

## Not changed

- Footage matching, captions and camera motion.
- Whole-clip and cut-plan renders: cut plans also gain the extra pacing shots.
- No new audio source is analyzed: the user's own clip audio is cut with its slots and has no
  continuous beat to follow.

## Evidence — 2026-11-23

**Synthetic tests:**

| File | Covers |
|---|---|
| `tests/test_beats.py` | **Known tempo:** a 120 BPM click track is clear, read at 120 ± 2 BPM, with ≥90% of beats within a frame and no extra beats. **Tempo change:** both halves of 120 → 90 BPM tracked within a frame. **No beat:** irregular hits give no clear beats. **Snapping:** on-beat cuts follow music offset by one frame and keep their every-2nd-beat pattern; they follow a 3-frame (0.10 s) and a 7-frame offset; a 0.05 s offset still moves them one frame; a cut never jumps half a beat or more to a distant music beat; a cut keeps its phase; at offset 0 the reference cuts stay exactly; off-beat cuts stay, at a 1-frame and a 0.10 s offset; no clear beats falls back; snapping follows a tempo change; snapping never leaves a slot under 3 frames, also with a 3-frame move. **Editor lag:** a steady 2–3-frame lag is found and those cuts snap; scattered offsets, a 1-frame or third-of-a-beat lag and fewer than 6 cuts find none; deliberate off-beat cuts beside a lag stay; a lag never leaves a slot under 3 frames; zero lag gives today's result.. **Weaker stretches:** beats continue through a 0.47 dip in a steady click track, every dip beat on its click and none between; a dip under 0.4 still loses its beats; continuation needs a clear neighbour, a held tempo and aligned onsets, and grows along a chain; irregular hits with no pulse still find no beats |
| `tests/test_beat_slots.py` | Sequences keep 3- and 5-frame shots and merge a 1–2-frame piece into the previous slot. On-beat cuts move with an offset; at offset 0, with `original`/`mute` audio, or without clear beats, slots keep the reference cuts. A sequence built on superseded pacing is stale. |
| `tests/test_pacing_analysis.py` | Dark cuts that scdet misses are added by the detector. A click-track reference's rhythm is measured. |
| `tests/test_generation.py` | Checkpoints from an older pacing algorithm are rebuilt, not reused. |

**Rhythm clarity** (normalized autocorrelation per 8 s window, threshold 0.5):

| Signal | Window strength |
|---|---|
| Click tracks | 0.58–0.94 |
| Irregular hits | 0.11–0.15 |
| Handwritten reference | 0.11–0.36 |
| Printed reference | 0.09–0.20 |

Neither reference has a clear beat.

**Real references** (isolated e2e). The PR #11 projects were regenerated with **Generate again**
in the UI, and the detected captions were then accepted:

| | Handwritten before | Handwritten after | Printed before | Printed after |
|---|---|---|---|---|
| Pacing | scdet v1: 14 cuts | 14 scdet + 4 detector = 18 | scdet v1: 13 cuts | 13 scdet + 8 detector = 21 |
| Slots | 15 | 19 | 14 | 22 |
| Export cuts on a true cut | 14/18 | **18/18, every one exact** | 13/21 | **21/21, every one exact** |
| Slot frames, min / median / max | 51 / 53 / 211 | 50 / 53 / 211 | 4 / 5 / 855 | 3 / 4 / 844 |
| Export cuts within ±1 / ±2 frames of an onset (reference: hw 28% / 50%, pr 52% / 86%) | 36% / 57% | 28% / 50% (= reference) | 69% / 85% | 52% / 86% (= reference) |
| Export cuts within ±1 / ±2 frames of a tracked beat (reference: hw 6% / 6%, pr 14% / 24%) | 7% / 7% | 6% / 6% (= reference) | 23% / 23% | 14% / 24% (= reference) |
| Rhythm | — | 132.5 BPM, not clear | — | 123.0 BPM, not clear |
| Cuts moved by snapping | — | 0 (offset 0, no clear beat) | — | 0 |

- **Slot lengths:**
  - Handwritten's 3.5 s slots, which spanned two bars, became two ~1.76 s bar slots.
  - Printed gained the eight missing 3–5-frame montage slots, and its long-take slot now starts
    at the true cut (frame 128, 844 frames).
- **Onset and beat rates:** the "before" rates differ from the reference only because cuts were
  missing. The "after" rates equal the reference's by construction.
- **Camera motion:** shots, keyframes and shake are identical to before. Every slot starts at a
  motion shot boundary, and no slot spans a motion cut.
- **Cut detection:** 18/18 and 21/21.
- **Captions:** the handwritten caption retry scores 251.61 / 0 / 0.47 / 2.55, 17/22, with
  byte-identical cues.

**Timing** (UI run, seconds from start):

| Stage | Handwritten | Printed |
|---|---|---|
| Reading reference (pacing re-analysis) | 14.6 (scdet 7.7, detector 4.0, rhythm 0.5) | 6.3 (scdet 2.3, detector 2.1, rhythm 0.3) |
| Choosing your clips | 52.1 | 45.4 |
| Matching the look (camera motion 16.8 / 20.2 s) | 125.7 | 53.4 |
| Recreating captions, to the review pause | 276.5 | 290.2 |
| Total to the pause | 468 | 395 |
| Accepting captions and rendering | 44 | 44 |

**Comparisons:**
- PR #12's regenerations through the API took 355 s and 336 s, and PR #11's new projects took
  539 s and 400 s.
- The handwritten caption retry ran from scratch this once (467 s, against 285 s), because its
  checkpoints came from the old pacing algorithm. That is the intended one-time cost after
  upgrading.

**Limits:**

- **Snapping on real music:** neither reference here has a clear beat, so on them snapping
  changes nothing. It was tested on real music on 2026-12-15; see below.
- **Clarity threshold:** 0.5 separates synthetic clicks from these references, but real music
  with a steady beat between 0.36 and 0.5 would also fall back.
- **When snapping runs:** it applies only when slots are generated. Changing the audio offset
  afterwards does not re-snap or mark slots stale, because regenerating slots would discard
  assignments. Use **Regenerate slots** after changing the offset.
- **Montage slots:** printed's 3–5-frame montage slots are now real slots. Footage matching ran
  on them without a footage shortage, but very short slots give the matcher little to compare.
- **First run after upgrading:** existing projects re-analyze pacing and rebuild slots, which
  discards saved slot assignments.

## Evidence — real music, 2026-12-15

Reference: a phonk car edit (`@fk.edits_`, video 7223406514659396870, 36 s, 720×720), cut on
the beat. Evidence is in `evidence/beats-hard/` in the e2e copy (`truth.json`, `report.md`).

- **Truth, frame-stepped:** 36 cuts, all within 39 ms of a beat. There are two songs: 120.6 BPM,
  then 126.2 BPM from 20.47 s. Beat grids were fitted to the cuts and checked against an
  independent onset envelope. No cut is deliberately off the beat.
- **Rhythm:** clear (strength 0.84). All 61 truth beats in its span are within 1 frame (mean
  15 ms), and the beats follow the tempo change. The first 1.5 s of music has no beats.
- **Cuts:** 30/36 detected and 13 false (title card, flash fades, beat pulses).

Output cuts that are real cuts (32), against the beats the output plays:

| Audio offset | Cuts moved | Within ±1 frame | Within ±50 ms | Mean error |
|---|---|---|---|---|
| 0 | 0 | 27 | 30 | 18.6 ms |
| 0.05 s | 34 (1–2 frames) | 25 (4 without snapping) | 30 (14 without) | 28.9 ms |
| 0.10 s, 2-frame cap | 0 | 0 | 0 | 108 ms |
| 0.10 s, half-beat cap | 34 (3 frames) | 26 | 29 | 27.5 ms |

- **No over-snapping:** all 9 off-beat cuts stayed at every offset, including a half-beat
  accent. The shortest slot is 4 frames.
- **Unchanged:** at offsets 0 and 0.05 s, the cuts are identical to the 2-frame cap's.
- **Remaining misses:** the first cut at 4.53 s has no app beat nearby, so it is not moved.
  Whole frames limit a 1.5-frame offset to ±17 ms.
- **Tempo label:** a 90 BPM reference (`@fk.edits_`, video 7713221569115360513) was reported as
  103.36 BPM. Fixed in pacing v4; see below.

## Evidence — tempo ratio check, 2026-12-15

Evidence is in `evidence/beats-hard/tempo/` and `evidence/beats-hard/fk90/` in the e2e copy.

**Cause:**
- fk90's hats and melody repeat every 3 sixteenths (0.5 s, 120 BPM). Its kick marks every 4
  (0.667 s, the 90 BPM beat).
- On the full-band envelope, three of four windows scored 120 higher (0.51 against 0.38) and
  picked it. `tempo_bpm`, the median of the two clear windows (120.2 and 90.7), was 103.36.
- Below 150 Hz the track repeats at 0.667 s (0.41) and not at 0.5 s (−0.02).
- Weighting the kick across all tempi was rejected: it also halved or mixed the tempo of three
  other clear-beat references, because kicks often fall on every other beat.

**Truth for fk90:** 20 cuts from frame-difference peaks, all on a 20-frame (90 BPM) grid. The
kick sits 75 ms before that grid, so the 25 truth beats are on the kick.

**Corpus:** 36 references were analyzed before and after (29 from the beat hunt, 7 e2e
references). fk90 is the only clear-beat result that changes. No reference changes clarity,
because the strength is computed as before. The labels of some unclear references change
(printed 123.0 → 124.5); they have no beats, so nothing is snapped.

**E2E** (pacing re-analyzed as v4):

| | fk before | fk after | fk90 before | fk90 after |
|---|---|---|---|---|
| Tempo label | 123.05 | 123.05 | 103.36 | **90.67** |
| App beats / within ±1 frame of truth | 62 / 61 of 64 | identical | 18 / 10 of 25 | 16 / 11 of 25 |
| App beats more than a frame off truth | 1 | 1 | 8 (a 0.5 s grid for 4 s) | 5 (one at 0 s, four +34–48 ms) |
| Cuts moved at 0.05 / 0.10 s | 34 / 34 | identical | 3 / 3 | 4 / 4 |

- **fk:** beats, slots and snapping are identical to before.
- **fk90 beats:** every beat is now on the 0.667 s grid. Two limits remain:
  - **Precision:** the tempo search works in whole envelope frames, so it reads 90.67, not
    90.0. The beats drift about 5 ms per beat between kicks, from +48 ms in the weak-kick
    intro to −32 ms.
  - **Coverage:** windows after 8 s have strength 0.46–0.47, under the 0.5 threshold, so
    beats stop at 9.9 s. Fixed in pacing v5; see "Evidence — weaker stretches".
- **fk90 snapping:** the editor cut 75 ms (2.25 frames) after each kick. That is just outside
  the 2-frame on-beat test, so 16 of 20 cuts count as off-beat and keep the reference timing
  at any offset. The 4 cuts that do move keep their phase to the beat.

## Evidence — editor lag, 2026-12-15

Evidence is in `evidence/beats-hard/lag/` in the e2e copy (`run.sh`, `evaluate.py`,
`evaluate.json`, `report.md`). Before is main 398302e, after is the cut-lag `beats.py`. Error is
the output cut minus the same musical moment (truth cut − offset), over real cuts.

| | Moved at 0 / 0.05 / 0.10 s | Within ±1 frame | Within ±50 ms | Mean error |
|---|---|---|---|---|
| fk90 before | 0 / 4 / 4 | 20 / 4 / 4 of 20 | 20 / 15 / 4 | 8.3 / 51.7 / 88.3 ms |
| fk90 after | 0 / 11 / 11 | 20 / 10 / 11 of 20 | 20 / 16 / 11 | 8.3 / 40.0 / 53.3 ms |
| fk before = after | 0 / 34 / 34 | 30 / 28 / 29 of 32 | 30 / 30 / 29 | 7.3 / 27.1 / 16.7 ms |

- **fk90:** the lag found against the app beats is +2.3 frames (truth: 75 ms). All 11 cuts
  inside the app beat span now snap; the 9 later cuts have no app beats (beats stop at 9.9 s).
- **fk:** its median offset is +0.5 frames, under 1 frame, so no lag: slots are identical.
- **No over-snapping:** no off-grid cut moved, no move reached half a beat, and the shortest
  slot is 7 frames (fk90) and 4 (fk).
- **No clear beat:** handwritten, printed and the third reference have identical slots before
  and after at every offset, with 0 cuts moved.

## Evidence — weaker stretches, 2026-12-17

Evidence is in `evidence/beats-hard/clarity/` in the e2e copy (`report.md`, `diagnose.py`,
`corpus.py`, `replay.py`, `evaluate.py`, `align.py`, `onoff.py`). Before is main 8ce0572
(pacing v4), after is pacing v5.

**Diagnosis:** fk90's windows read 0.51, 0.52, 0.47 and 0.46, all at 90.7 BPM. Beat frames take
the clarity of the nearest window, so everything from about 10 s was dropped. fk has one
unclear window (0–8 s, 0.07, before the music) and the rest at 0.54–0.84. The three
references with no beat peak at 0.36 (handwritten), 0.15 (printed) and 0.25 (third), so
lowering 0.5 globally to 0.4 would be safe for them only by a small margin, while the
continuation rule never applies to them.

**Phase check calibration:** a simple onset ratio does not separate beat from no-beat windows
(tracked beats find some onset either way: 1.4–4.7 in songs with no beat). Relative to the
song's own clear windows it does: fk90's continued windows reach 0.86–0.98 of the clear
windows' alignment, and all continued corpus windows pass 0.5. An on-beat against half-beat
onset ratio was rejected: fk90's correct beats score 0.95 on it, because its hats fall
between the kicks.

| | Moved at 0 / 0.05 / 0.10 s | Within ±1 frame | Within ±50 ms | Mean error |
|---|---|---|---|---|
| fk90 before | 0 / 11 / 11 | 20 / 10 / 11 of 20 | 20 / 16 / 11 | 8.3 / 40.0 / 53.3 ms |
| fk90 after | 0 / 20 / 20 | 20 / 17 / 20 of 20 | 20 / 20 / 20 | 8.3 / 21.7 / 8.3 ms |
| fk before = after | 0 / 34 / 34 | 30 / 28 / 29 of 32 | 30 / 30 / 29 | 7.3 / 27.1 / 16.7 ms |

- **fk90 beats:** they now run to 16.56 s instead of 9.93 s (26 beats, not 16). From 5.3 s on,
  each is within 12 ms of a detected kick, except one at 15.89 s (−70 ms).
- **fk90 truth beats:** the `truth.json` beats are the 20-frame cut grid moved to the kick. The
  music runs slightly faster than that grid, so late in the song the truth beats drift off the
  real kicks and no longer measure beat accuracy there.
- **fk90 cuts:** all 9 cuts after 9.9 s now snap at 0.05 and 0.10 s, with a 3.0-frame lag. The
  two false cuts stay where they are.
- **No over-snapping:** no off-grid cut moved, no move reached half a beat, and the shortest
  slots are 9–10 frames (fk90) and 4–5 (fk).
- **fk:** beats and slots are identical at every offset.
- **No clear beat:** handwritten, printed and third still find no beat, and their slots are
  identical with 0 cuts moved.
- **Corpus:** of 36 references, 4 clear-beat ones gain beats in continued windows (fk90,
  fk.edits_ 7716546189902073096, jxh0.20 and prodslxughter). No unclear reference changes.
- **Rejected:** sub-frame (parabolic) tempo refinement changed 30 tempo labels and did not
  move fk90's tempo off 90.67, because its autocorrelation peak at lag 57 is symmetric.

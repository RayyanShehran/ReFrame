# Transitions: flashes, blurs, plain black and cuts under light leaks

Reference edits often cut through a flash: a few frames of flat white, sometimes fading to black,
between two shots. Until this change both cut detectors cut at the flash's start, its end and
sometimes in between. The flash then became 2–3 slots of 3–10 frames, each filled with ordinary
footage. Now a flash is one cut plus a flash effect. A cut can also be hidden in a quick vertical
motion blur; that blur is copied onto the slots either side of the cut ([below](#blurs)). Plain
black at the start, at the end or between two shots is copied too ([below](#plain-black)). A cut
under a light leak is placed where the picture changes ([below](#cuts-under-a-light-leak)).

**Not copied:** title cards and logos on black (they stay ordinary slots filled with footage), the
light of light leaks, color washes, dissolves and slow fades.

## Detection (pacing analysis)

`pacing_analysis.flashes` runs on the camera-motion cut detector's gray frames (30 fps, long edge
192, full-range luma), so it needs the optional NumPy extra. Without it there are no flashes and
slots are as before. A flash:

- **starts** with a luma step of at least 75 (`FLASH_JUMP`) into a flat frame (luma std under 35):
  white (luma over 150) or black (luma under 20);
- **holds** for up to 4 frames. A white flash may then fade to black over up to 30 frames: steadily
  darker by more than 5 a frame, ending under 20. That shape is type `black` with its white as the
  peak; a held white is type `white`;
- **ends** with a luma step of at least 30 into the next shot, before the last frame. Longer white
  or black stretches (a dark shot, the ending black) step less and are not flashes;
- must have a **cut candidate** within 2 frames. A flash within one shot is left alone.

Each event is stored in the pacing blueprint's optional `flashes` list as `{type, start_frame,
frames, peak}`, where peak is luma 0–255. Blueprints saved before this change have none. The pacing
algorithm version did not change, because a new version would mark every saved pacing result for
re-analysis and make its slots stale. So a project whose pacing is already ready gets flashes and
blurs only when the user [re-analyses it](#existing-projects-re-analyse).

## Slots (`sequence.generate`)

The cut candidates from 2 frames before a flash to 2 frames after it become one cut, where the next
shot starts. The slot before that cut gets `flash: {type, frames, peak}`, which covers its last
`frames` frames. The [weaker double cuts](#double-cuts) are skipped, then the
usual 1–2-frame merge and beat snapping follow. A snapped flash cut keeps its
flash, which is shortened only if snapping made the slot shorter than the flash. Saving in the
editor keeps a slot's flash by slot ID, so reordering moves the flash with its slot. Slots without
a flash serialize exactly as before.

## Render

In its own FFmpeg step, a slot with a flash gets one `drawbox` fill per flash frame, after framing,
grading and camera motion, so the flash also covers any bars:

- `white` holds the peak;
- `black` fades linearly from the peak to 0 on the slot's last frame.

A preview of part of a slot keeps the same frame timing. Sequences with a flash render as
`sdr-eq-mp4-v13`. Others keep their version and graph.

## Evidence — 2026-12-21

All in the e2e worktree, `evidence/transitions/flash/`. The pacing for all five references was
re-run on the branch, and the slots were regenerated on main and on the branch from the same
saved audio settings.

| Reference | Flashes | Slots main → branch | Cuts |
|---|---|---|---|
| fk | 4 `black` (241, 464, 714, 956; 14–15 frames, peak 235–239) | 44 → 37 | 11 cut candidates become 4 cuts |
| third | 3 `white` (919, 1037, 1084; 1–3 frames, peak 208–234) | 25 → 23 | the 3-frame slots at 1036 and 1084 are gone |
| fk90, handwritten, printed | none | 23, 19, 22, unchanged | identical slots and cut candidates |

The light leak at third 357 steps up only 61 and is not a flash. In the rendered fk MP4 (one-click
Generate, `sdr-eq-mp4-v13`), each flash frame's luma is within 2.4 of the plan and within 15 of the
reference's own flash. Beat snapping moved fk's four flash cuts 3 frames earlier, as it moves main's
cuts there.

Tests: `test_pacing_analysis.py` (white, black and none cases, including the measured bright shots,
light leak, dark shot and ending black), `test_beat_slots.py` (one cut, the flash on the slot
before it, kept through a reordering save) and `test_flash_render.py` (the filter string, partial
previews, and the measured brightness of real FFmpeg output).

## Existing projects: Re-analyse

Customize > Cuts has a **Re-analyse** button under a finished reference analysis
(`reanalysis.py`, POST/GET `/api/projects/{UUID}/pacing/reanalysis`). It measures the stored
reference video again, with no download. Song projects do not have it; they keep "Find the beats
again".

The saved analysis stays in use while it runs. One transaction then replaces the analysis and
updates everything bound to it. A failure in either measurement, a restart or a deletion before that
leaves the database as it was. The run itself is kept in memory only, so a restart also forgets its result message.
A second request returns the running one. While a render or any other job runs, it is refused with
`reference_busy`. If the cut detector did not run (no visual extra), it fails and the saved
analysis stays.

What is measured the same as before is not written, so a second run changes nothing. Otherwise:

| | What happens |
| --- | --- |
| Slot with the same reference frame range | Keeps its id, so also its clip, start, length, place, framing and own color match. Only its flash, blurs and black change. |
| Slot the user added or removed | Stays added or removed. |
| Merged or moved slot | Follows the old slot that covers more than half of it, not counting its [black](#plain-black): the same clip, the same source frame at the same reference frame, and its framing. Its own color match and custom length are reset. |
| Merged or moved slot without such an old slot | Needs footage; the result names it. |
| Captions | Text, timing and style never change. They follow the new slot revision when no kept slot moved in the output; otherwise they ask for the usual confirmation. |
| Single-clip cut plan | Stays valid if the shot lengths are the same, otherwise stale. |
| Camera motion | [Measured again](CAMERA_MOTION.md#re-analyse) for the new shots and saved in the same transaction, with the on/off choice kept. A project where it was never measured stays without. |
| Clips, audio, finished renders | Not touched. A render of the old slots or the old motion is marked outdated. |

Slots keep the audio mode and offset they were cut to. Slots that were already stale are left
alone. Caption suggestions that were not applied yet become stale, as after any slot change.

Evidence — 2026-12-22, e2e worktree, `evidence/reanalyse/`: fk from a database saved before
flashes existed (44 slots, all with footage, 12 with framing, 2 with an own color match, captions).
One click gave 4 flashes, 25 blurs and 37 slots in about 9 s: 32 slots kept, 5 rebuilt, one color
match reset. The slots, flashes and blurs equal freshly generated ones. The render shows them. A
second run left the database identical.

## Blurs

### Detection

`pacing_analysis.blurs` runs on the same gray frames, so it also needs the NumPy extra. It only
looks at cuts the pacing analysis already found, including the [ones a blur
hid](#cuts-hidden-by-a-blur). On each side of the cut it counts the frames touching the cut (1 to 4) that are blurred compared with the next
three frames of the same shot:

- **Sharpness** (Laplacian energy) is under 40% (`BLUR_DROP`), as the median over a 4x4 grid. The
  comparison is with the same shot, so a soft or out-of-focus shot is not a blur. The grid keeps a
  caption that appears or vanishes, which changes one or two tiles, from counting.
- **Direction:** vertical detail falls clearly more than horizontal detail (`BLUR_VERTICAL`), so an
  even or horizontal blur is not copied as a vertical one.
- **Contrast** stays at 45% or more (`BLUR_CONTRAST`). A light leak or a flash washes it out.

Both sides must pass. A flash at the same cut wins, and two candidates within 2 frames get one blur.

The blur must also stay vertical (`steady_blur`). The frames measured above can be vertical while the
rest of the blur swirls or shakes sideways. So the 3 frames on each side of the cut are compared with
the sharp frames among the nearest 10 of their shot, wherever the blur ends. A shaken camera has one
sideways frame in a vertical blur; the second most sideways frame must keep less than 0.55 times as
much vertical as horizontal detail (`BLUR_STEADY`). The 49 labelled vertical blurs (fk, A) stay at
0.41 or less, B's mixed ones at 0.66 or more.

The threshold sits in the measured gap. The least blurred of fk's 25 found blurs keeps 29%
sharpness (0.11 under the threshold). The closest non-blur that is not a flash or a light leak keeps
87% on its weaker side; the closest of any kind, a light leak in third, keeps 62% (0.22 over).

Each event is stored in the blueprint's optional `blurs` list as `{cut_frame, before, after,
strength}`. Strength is the vertical Gaussian sigma in pixels of a 720 px wide picture. As with
flashes there is no pacing version bump, so a ready project gets blurs only after a fresh analysis.

### Cuts hidden by a blur

A blur can hide its own cut: the picture then changes so much on every frame of the blur that the
cut no longer stands out from its surroundings, and scdet's score stays under its threshold.
`pacing_analysis.hidden_cuts` runs after both cut detectors and the flash step. It can only add
cuts, at least 3 frames from every known one and never at a flash. Two things are needed:

- **A short blur:** the sharpness, direction and contrast tests pass on both sides, with at most 6
  blurred frames in all (`HIDDEN_FRAMES`). Every reference is measured at 30 fps, so that is 200 ms
  whatever its own frame rate. The limit applies to the whole blur: applied to each frame, it could
  split one blur into two cuts. `steady_blur` is not needed, as a mixed blur can hide a cut too.
- **Different shots:** the outlines of the sharp frames just before and just after the blur differ
  more than those of frames as far apart within either shot, by at least 0.29 (`HIDDEN_CUT`, on a
  scale of 0 to 1, at the best shift of up to a fifth of the frame). A blur inside one shot, or a
  camera or person that keeps moving fast, does not pass.

The cut goes on the frame with the largest step inside the blur, and `blurs` then measures its blur
like any other. The frame is stored in `detected_cut_frames` with the cut detector's own.

fk's six hidden cuts score 0.34 to 0.63. At 10,136 places inside single shots of all five references,
scored as if a blur of 2 to 4 frames were there, the highest is 0.24. The threshold is the middle.

`centred_cuts` then moves a cut of the cut detector by one frame when the picture changes more there
and both sides of that frame pass the same tests: the first blurred frame can look like the cut. Cuts
within 3 frames of another cut, at a flash, or found by scdet stay.

There is no pacing version bump: a ready project gets these cuts by re-analysing. A slot split by a
new cut continues with the same clip, so give one half other footage to see a new shot there.

### Slots

The slot before the cut gets `blur_out: {frames, strength}` and the slot after it `blur_in`. They
follow a snapped or merged cut, stay with their slot's ID through a reordering save, and are
shortened when the slot is too short (`blur_in` keeps its frames first). Slots without a blur
serialize exactly as before.

### Render

In the slot's own FFmpeg step the frames get a vertical `gblur`, equally strong on each, after
grading and camera motion and before any bars, flash or caption. The strength grows with the
output's width. Previews of part of a slot keep the same frames. Sequences with a blur render as
`sdr-eq-mp4-v14`; others keep their version and graph.

### Limits

- The rules were set on fk and three more edits, with blurs to copy in only two of them (fk and A):
  see [beyond fk](#beyond-fk--2026-12-22).
- A blur with one sideways frame is drawn as an even vertical one.
- fk has 32 blurs; 31 are copied. The first side of the one at 315 (also detected at 313, a
  [double](#double-cuts)) keeps 43% sharpness and it is missed.
- A hidden cut is missed when its shots move fast or look alike, are nearly plain, or are too short
  to compare (4 sharp frames on each side for a 3-frame blur). Of fk's 25 blurred cuts that the
  detectors find by themselves, this pass alone would add 18, all on the exact frame.
- The flashes ending at 255 and 479 are followed by 2 blurred frames. The flash wins, so those are
  not recreated.
- Only vertical blurs are copied. Horizontal, even, zoom and spin blurs are ignored.
- On almost flat footage the encoder takes a few frames to bring the faintest texture back after a
  blur (about 0.2 of one gray level in the fk render).

### Evidence — 2026-12-22

In the e2e worktree, `evidence/transitions/blur/` (`measurements.md` first). Pacing was re-run for
all five references on a copy of the e2e data, and slots were generated on main and on the branch.

| Reference | Blurs | False | Slots main → branch |
|---|---|---|---|
| fk | 25 of 26 at detected cuts | 0 | 37 → 37 |
| third | 0 | 0 | 23 → 23 |
| fk90, handwritten, printed | 0 | 0 | 23, 19, 22, unchanged |

Cut candidates, slots and flashes are identical to main for all five. The fk render was compared
frame by frame with the same sequence rendered without its blurs: the planned frames, and only
those, are blurred, apart from the encoder effect above. Rendering fk took 37.2-38.8 s with blurs
(4 runs) and 35.0-37.4 s without (3 runs).

Tests: `test_blur_detection.py`, `test_beat_slots.py` and `test_blur_render.py`.

Cuts hidden by a blur: `evidence/transitions/blur-cuts/` (`measurements.md` first), fresh analyses
on main and on the branch.

| Reference | Cuts | Slots | Flashes | Blurs | Analysis |
|---|---|---|---|---|---|
| fk | 45 → 51 | 37 → 43 | 4 → 4 | 25 → 31 | 6.3 → 7.0 s |
| fk90 | 27, identical | 23 | 0 | 0 | 3.0 → 3.8 s |
| handwritten | 18, identical | 19 | 0 | 0 | 9.5 → 10.4 s |
| printed | 21, identical | 22 | 0 | 0 | 4.2 → 5.1 s |
| third | 26, identical | 23 | 3 | 0 | 10.5 → 11.6 s |

fk's new cuts are 300, 524, 539, 553, 985 and 1027, all confirmed by eye in the reference and in a
render. Its earlier cuts, flashes and blurs are unchanged, and re-analysing an existing fk project
gives the same blueprint as a fresh analysis.

### Three new references — 2026-12-22

A measurement only; nothing was changed. Real cuts and blurs were listed by eye, frame by frame,
before reading ReFrame's result. Evidence: `evidence/transitions/blur-new-refs/` in the e2e worktree
(`measurements.md` first). A cut counts as found within 2 frames.

| Video | Cuts found | Missed | False | Vertical blurs found | False blurs |
|---|---|---|---|---|---|
| A `7655693661384068385`, dark, 60 fps | 12 of 20 | 8 | 1 | 5 of 18 | 0 |
| B `7488248908641078536`, mixed blurs | 22 of 30 | 8 | 3 | none exist | 4, 1 more uncertain |
| C `7471722667238837512`, 25 fps | 9 of 9 | 0 | 5 doubles | none exist | 0 |

- **Hidden cuts:** the pass added 4, all in B, all real but 1-2 frames early, and none in A. Six
  missed cuts fail only its 4-frame limit. The others fail on direction, contrast, sharpness or score.
- **Blurs:** A's misses come from the missed cuts, cuts detected one frame early, and the contrast
  and direction tests. B's false ones are blurs in several directions that pass as vertical.
- **Margin:** the highest score inside a single shot is now 0.30 for a 4-frame blur and 0.33 for 5 or
  6 (B, moving title letters), above the 0.29 threshold. No blur is there, so no cut was added.
- **Doubles:** in C a blurred frame at the cut makes the next, sharp frame look like a second cut.
  Slots merge the pair but five start 1-2 frames late.

Tried outside the app: a 6-frame limit finds 6 more real cuts and 3 more of A's blurs, with no false
cut and no change in the five earlier references. It also draws 3 more of B's mixed blurs as vertical.

### Beyond fk — 2026-12-22

The steady-direction test, the 6-frame limit, the one-frame move and the 45% contrast limit, against
the same labels. Evidence: `evidence/transitions/blur-general/` (`measurements.md` first).

| Reference | Cuts found | False or double | Vertical blurs | Other blurs drawn | Slots |
|---|---|---|---|---|---|
| A | 12 → 15 of 20 | 1 → 1 | 5 → 11 of 18 | 0 → 0 | 13 → 16 |
| B | 22 → 25 of 30 | 3 → 3 | none exist | 5 → 0 | 26 → 29 |
| C | 9 of 9 | 5 → 5 | none exist | 0 → 0 | 10 → 10 |
| fk | 51, identical | - | 31, identical | - | 43 |
| third, fk90, handwritten, printed | identical | - | 0 | - | identical |

- **Each change:** direction removed B's 5 blurs. The limit added 6 cuts and 3 blurs. The move made
  300 and 313 in A exact and added their blurs. Contrast added the blur at 380 and corrected the
  lengths at 313 and 341.
- **Margins:** the results of all eight stay the same with a direction limit from 0.40 to 0.70, a
  contrast limit from 0.30 to 0.45, or a hidden-cut limit from 5 frames up.
- **Still missed in A:** 5 cuts and 7 blurs. Lowering the 0.29 score would add 3 of the cuts.
  300's blur is copied with 1 frame after the cut instead of 4: its second frame is sideways.
- **Not changed here:** the doubles in C and the false cut on A's last frame, see below.

## Double cuts

A blurred, faded or warped frame at a cut can make both detectors, or one of them twice, report two
cuts 1-2 frames apart. Slots used to keep the later one, so a slot could start 1-2 frames late.

- **Rule (`pacing_analysis.double_cuts`):** of cuts 1-2 frames apart, the one with the biggest
  picture change (mean gray difference from the frame before) is the real one. The others are saved
  in the optional blueprint list `double_cut_timestamps`, and slots skip them. The candidate list
  still holds every detected cut.
- **Three or more in a row:** keep the biggest change, list the cuts within 2 frames of it, repeat
  on the rest. A listed cut is always next to one that stays, so a group never loses all its cuts.
- **Ties:** the earlier cut stays.
- **Start and end:** a cut within 3 frames of either end ranks last, because it cannot become a slot.
- **Flashes:** cuts at a flash are never listed; the flash rule above handles them.
- **Last frame:** a cut there is dropped if only ReFrame's own detector found it. A last-frame cut
  from FFmpeg's detector stays.
- **Older analyses** have no list and give the same slots as before, until the user
  [re-analyses](#existing-projects-re-analyse). There is no schema or pacing-algorithm bump.

### Limits

- **A warp or zoom before the cut can beat the cut itself.** The closest case is B at 153/155: 31.2
  against 36.9, a ratio of 1.18. The next closest pair is at 1.74. A stronger warp would keep the
  wrong frame, at most 2 frames off.
- The rule was set and checked on the same eight videos. None has two real cuts 1-2 frames apart;
  one of them would be lost, as it already was in slots.
- The single-clip plan and the per-shot camera motion still use every detected cut.

### Evidence — 2026-12-24

In the e2e worktree, `evidence/transitions/double-cuts/` (`measurements.md` first). All eight videos
were analysed on the branch. Slot counts, total lengths, flashes and blurs are the same as on main.

| Reference | Listed | Slot starts moved | Slots |
|---|---|---|---|
| C | 180, 198, 215, 288, 305 | to 179, 197, 214, 286, 304 | 10 |
| B | 153 | none, 155 stays | 29 |
| fk | 313, 814 | 814 to 813 | 43 |
| fk90 | 222, 342, 381, 402, 441 | each 1 earlier | 23 |
| third | 360 | none | 23 |
| A | none; the cut on its last frame, 405, is gone | none | 16 |
| handwritten, printed | none | none | 19, 22 |

C now has 9 of 9 cuts on the exact frame and no doubles.

Tests: `test_double_cuts.py` and `test_reanalysis.py`.

## Plain black

Some references end on black, open on it or hold it between two shots. It used to become a slot
filled with footage. Now it belongs to the slot before it, or to the first slot, and is drawn as
black.

### Detection

`pacing_analysis.black_parts` runs on the same gray frames, so it also needs the NumPy extra.

- **Plain:** at least 99.9% of a frame's pixels have a luma of 10 or less (`BLACK_PLAIN`,
  `BLACK_LEVEL`). The blackest frame of a normal scene in the first eight references is 88.8% black.
- **Length:** at least 5 frames, 0.17 s (`BLACK_FRAMES`). Black of 1-4 frames between bright shots
  is a [black flash](#detection-pacing-analysis), and three references open or end with 3-4 black
  frames.
- **Title cards:** if the picture right before or after the plain frames stays at least 90% black
  for 10 frames (`BLACK_CARD`), something small is appearing on the black, and it is left alone. A
  fade usually gets brighter than that sooner.

Each event is stored in the blueprint's optional `blacks` list as `{start_frame, frames}`. As with
flashes there is no schema or pacing-algorithm bump. Older analyses have no list and give the same
slots as before, until the user [re-analyses](#existing-projects-re-analyse).

### Slots

- Black after a shot is that slot's `black_out`: its last frames. The cuts around the black become
  one, where the next shot starts. The cut is added if a fade hid it from the detectors, unless that
  would make a 61st slot.
- Black at the start is the first slot's `black_in`.
- Total length and the length of the other slots do not change. A snapped cut takes its black along.
- Black joined by 1-2 other frames counts as one. A video that is all black keeps its slots.
- At least 3 frames of a slot stay visible. Saving in the editor keeps the black by slot ID.
- Slots without black serialize exactly as before.

### In the editor

The slot says "Starts in black for X s" or "Ends in black for X s". Playing its range goes black at
the same frame, to within about one frame of playback; moving the player by hand shows the footage
underneath. A still preview of a black moment is black with a note, and preview choices start in
the middle of the visible footage.
- Footage matching, the slot's own color match and the reference frame in the preview use only the
  visible part of the reference range. Own color matches made before stay valid.

### Render

A black fill covers the frames, after framing, grading, motion, blur and any bars. A flash right
after the black is drawn over it, and captions stay on top. Sequences with black render as
`sdr-eq-mp4-v15`; others keep their version and graph.

### Limits

- Only endings, and one opening, were seen in real references. Black between two shots was checked
  with a made reference.
- A caption, logo or watermark on the reference's black makes it not plain, so it is not copied.
- The footage plays on unseen under the black, so a clip must be long enough for the whole slot.
- Only the plain frames are copied. A fade into or out of them is not, so footage starts or stops at
  full brightness.
- A black flicker just before the black can make the detectors cut there. The last slot then shows
  other footage for only a few frames: 3 in `rddbll` below.
- Black at the start or the end does not move to a beat.
- The single-clip plan and the per-shot camera motion still use the detected shots.

### Evidence — 2026-12-24

In the e2e worktree, `evidence/transitions/part-3/` (`measurements.md` first).

| Reference | Plain black | Slots main → branch |
|---|---|---|
| third | 1138-1160, to the last frame | 23 → 22, the last is 1125-1161 with 23 black frames |
| fk, fk90, handwritten, printed, A, B, C | none, title and logo cards in fk, B and C included | identical |
| `rddbll` 7722096576167972109, not used to set the rule | 0-6 and 696-832, to the last frame | 23 → 23, same ranges |

Cuts, flashes, blurs and total lengths of the first eight are the same as on main.

- **third**, rendered in the app: footage up to 1137, black on 1138-1160, 1161 frames, and the same
  sound as before to within one 16-bit step. Re-analysing the project kept 21 slots with clip,
  framing and color, and its captions. The last slot follows the shot before the black. A second
  run changed nothing.
- **Gap in the middle:** third's first 468 frames with 261-280 painted black under a tone. In the
  render exactly 261-280 are black, the tone covers the same frames, and the sound is not shifted.
- **`rddbll`:** both ranges match a separate measurement of every frame, and nothing else matches.
  Its flicker of 1-2 black frames is too short. The opening passes the title-card test narrowly:
  its slow fade is down to 89.0% black by the tenth frame, and the limit is 90%.

Tests: `test_black_parts.py`.

## Cuts under a light leak

A light leak is a burst of light over the picture that brightens its dark parts too. Editors often
put one over a cut. The detectors then cut where the leak starts, peaks or ends, not where the
picture changes. The leak itself is **not drawn**; only the cut under it is corrected.

`pacing_analysis.leak_cuts` runs last, on the same gray frames, so it also needs the NumPy extra.
Flashes, blurs and plain black are already found by then and do not change.

- **Leak:** the darkest tenth of the picture, without black bars, gets at least 75 brighter
  (`LEAK_LIFT`) than it is within 20 frames on both sides. At most 12 frames in a row (`LEAK_FRAMES`)
  have half of that lift or more. A longer bright stretch is a scene.
- **Where to look:** those frames and 2 more on each side (`LEAK_MARGIN`).
- **The cut:** the frame whose outlines match the frames before it the least, at a correlation under
  0.4 (`LEAK_CUT`). Outlines survive even light over the picture. Frames washed out completely are
  passed over.
- **Detected cuts there:** one within a frame of the cut, or in the washed-out frames just before it,
  stays as the cut. The others are added to `double_cut_timestamps`, so slots skip them.
- **When unclear, nothing changes.** Cuts at a flash or a blur, and cuts that are clear by themselves
  (a match of 0.25 or less, `LEAK_REAL`), always stay. So does everything if no frame matches badly
  enough, if the leak touches either end of the video, or if a new cut could make a 61st slot. No cut
  is added within 2 frames of one that stays, or at a flash.

There is no new field and no schema or pacing-algorithm bump. Saved projects change only when the
user [re-analyses](#existing-projects-re-analyse).

### Limits

- The rule was set on the same eleven videos it was checked on. In the [blind
  test](#blind-test--2026-12-24) main already had every cut under a leak, so **adding or moving a cut
  is still not blind tested**; only skipping a false one is, once.
- The new cut can be one frame off. If the light leaves no outlines at all, it is the first frame
  that shows the new shot again.
- Kept as unclear, though wrong by eye: cuts at a leak without a cut under it (third 968, n9 245 and
  448), and cuts just outside the frames searched (xy 345 and 566). xy's 566 now leaves a slot of 4
  frames before the corrected cut at 570.
- One hidden cut is still missed: B 537, between two similar pictures. Color frames find it, but they
  need a second decode of 1-8 s, and third and xy are over its 80 MB limit, so gray is used.
- A strong brightening of one shot counts as a leak too. In fk90 this removes a false cut at 328.
- Leaks that only tint the picture, or brighten part of it, are not recognized.

### Evidence — 2026-12-24

In the e2e worktree, `evidence/transitions/light-leaks/` (`measurements.md` and `limits.md` first).
19 leaks were listed by eye before the rule was written; 15 hide a cut. The analysis had 9 of the 15
within a frame and now has 14.

| Reference | Cuts skipped | Cuts added | Slots |
|---|---|---|---|
| n9 (`n9thingsnew` 7720075014703254791) | 112, 161, 315, 364 | 107, 311 | 38 → 36 |
| xy (`2000sxyzdus` 7721129527417638145) | none | 570 | 44 → 45 |
| rd (`rddbll` 7722096576167972109) | 357, 363, 366, 571 | 359, 566 | 23 → 21 |
| third | 356 | none, 362 stays | 22 → 21 |
| fk90 | 328 | none | 23 → 22 |
| fk, handwritten, printed, A, B, C | none | none | identical |

Total lengths, flashes, blurs, plain black and music rhythm are the same as on main in all eleven.
A saved rd project was re-analysed in the app: 17 slots were kept and 4 changed, each with its clip,
clip position and framing. The render cuts at 359 and 566, and a second run changed nothing.

Tests: `test_leak_cuts.py`.

### Blind test — 2026-12-24

Three videos the rule had never seen, analysed with main and with the frozen rule. The results were
saved before any frame was looked at (`evidence/transitions/light-leaks/blind/`).

| Reference | Cuts under a leak or wash | Already right on main | Changed by the rule |
|---|---|---|---|
| `miguelberns` 7326159073425050885 | 4 | 4 | the false cut at 253 is skipped, 6 → 5 slots |
| `letyoursoulshinethrough` 7525235996464647438 | 12 | 12 | nothing; the washes lift 46-58, under the limit of 75 |
| `hugo.delhaye0` 7722823989780958497 | none seen | - | nothing |

The one change is right: 253 is where the light leaves, inside one shot. No right cut was lost. But
main already had all 16 cuts under leaks on the right frame, so the test says nothing about adding or
moving a cut. Only frames around detected cuts were looked at, so a cut that both versions miss would
not show.

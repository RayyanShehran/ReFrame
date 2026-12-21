# Transitions: flashes

Reference edits often cut through a flash: a few frames of flat white, sometimes fading to black,
between two shots. Until this change both cut detectors cut at the flash's start, its end and
sometimes in between. The flash then became 2–3 slots of 3–10 frames, each filled with ordinary
footage. Now a flash is one cut plus a flash effect. Other transition types (blur, light leak,
dissolve, black gap) are not recognised yet; see the recon notes in the e2e evidence
(`evidence/transitions/recon.md`).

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
re-analysis and make its slots stale. So a project whose pacing is already ready gets flashes only
after a fresh analysis.

## Slots (`sequence.generate`)

The cut candidates from 2 frames before a flash to 2 frames after it become one cut, where the next
shot starts. The slot before that cut gets `flash: {type, frames, peak}`, which covers its last
`frames` frames. The usual 1–2-frame merge and beat snapping follow. A snapped flash cut keeps its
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

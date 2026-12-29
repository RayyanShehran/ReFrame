# Implementation status

Current default is automatic reference-video generation; Customize retains the advanced editor. Earlier sections record historical milestone boundaries. [Current workflow, verification and limits](AUTOMATIC_GENERATION.md).

## Caption reading finishes in time — 2026-12-29

Generate no longer stops at "Recreating captions" with a deadline message when a reference's captions
change all the time. The [final step](CAPTION_DISCOVERY.md#the-final-step-and-the-time-limit) judged
the same areas again and again; its answer is the same, in 2.4 s instead of 62.5 s on the reference
that failed. It now also stops on Cancel and at its time limit. Running out of time gives the usual
incomplete-captions review with the captions found so far.

The 300 s limit, the reading itself and the saved format are unchanged.

## BT.601 references, HDR clips named — 2026-12-25

- References and clips stored as [BT.601](COLOR_TRANSFER.md#bt601-videos), like 6 of 33 downloaded
  TikToks, are analyzed and rendered in their real colors. They were refused before. BT.709 and
  untagged videos keep the same filters and results.
- Adding an [HDR or wide-color clip](COLOR_TRANSFER.md#hdr-and-wide-color-clips) names it and says how
  to fix it, and Generate names such clips before it starts. Both keep the clip.

No table change: a clip's saved details gain an optional `color_problem`.

Known, not from this change (fixed 2026-12-29): when a reference's captions change all the time, Generate can stop at
"Recreating captions" with a deadline message. The reader uses its whole time, and its last step
(`completion_evidence`, 74 s on the test PC) has no time check. Seen on one of the BT.601 references,
and the same with a BT.709 label.

## Newest video, camera motion after Re-analyse, leave warning — 2026-12-25

- After a render in Customize the result page plays and downloads
  [the new video](CUSTOMIZE_WORKSPACE.md#the-newest-video) without a reload. The other way round, an
  editor left open loads the new video and settings after Generate, but never over unsaved edits.
- [Re-analyse](CAMERA_MOTION.md#re-analyse) also measures the camera motion again and saves it with the
  slots in one step. Projects re-analysed before this get a note in Customize that asks for it.
- Reloading or closing the tab asks first while Customize has unsaved edits.
- Small display fixes: the creator comes from the link when TikTok names none, a new caption asks for
  its words instead of showing an error, and "Remove slot" stays inside its card.

No render or schema change.

## Smaller editor problems — 2026-12-25

- A slot that starts or ends in [plain black](TRANSITIONS.md#in-the-editor) says so and for how long.
  Its range preview and still previews are black where the render is black.
- An uploaded clip is listed once. Only the list was wrong: the saved projects held no clip twice.
- The result page of a song without a clear beat says that the cuts follow a fixed grid.
- Export says "Loading your last export…" until it knows whether there is one. After Re-analyse it
  names the slots, and captions, framing or color only when their content differs.
- Inter Tight loads again, from the app itself, in development and production.
- Reloading in Customize stays in Customize, on the same project and section.

No render, analysis or schema change.

## Captions over wide clips keep the reference size — 2026-12-25

Detected captions were multiplied by the picture's share of the frame height, so a wide clip in a
vertical video (31.6% of the height) drew them at about a third of the reference size. They now keep
the size that was read. The width limit still applies, and with bars above and below every line
stays inside the picture: a caption is moved just enough to fit, and shrunk only when its lines are
taller than the picture. Full pictures and side bars are unchanged, and so are manual styles.

On four copied projects, 37 of 39 captions keep their exact size, position and line breaks. The
other two, on one vertical video, went from 0.70-0.78% of the frame height to 2.34% in the full
render; the reference has 2.34%. Saved captions change only when they are generated again. A caption
that spans a cut is still placed for the clip at its middle. No schema change.

## Cuts under light leaks — 2026-12-24

A light leak over a cut now gives one slot start, where the picture changes, instead of cuts at the
leak's start, peak or end. The leak's light and color washes are not drawn. Unclear leaks keep their
cuts. On eleven references, cuts under a leak within a frame go from 9 to 14 of 15; five references
change slots, and flashes, blurs, black and lengths stay the same. Set and checked on the same
videos. In a blind test on three more, the only change was right (a false cut skipped), but main
already had all 16 cuts under leaks, so adding or moving a cut is still not blind tested. No schema or pacing-algorithm bump: existing projects get this
through Re-analyse. [Rule, evidence and limits](TRANSITIONS.md#cuts-under-a-light-leak).

## Plain black — 2026-12-24

Plain black of 5 frames or more at the start, at the end or between two shots is now drawn as black
over the last frames of the slot before it, or the first frames of the first slot, instead of being
filled with footage. Total length and sound do not change. Of eight references only third changes:
its last 23 frames are black and it has 22 slots instead of 23. Title cards, logos, light leaks and
color washes are not copied. No schema or pacing-algorithm bump: existing projects get this through
Re-analyse. [Rule, evidence and limits](TRANSITIONS.md#plain-black).

## Double cuts — 2026-12-24

When one transition is detected as two cuts 1-2 frames apart, slots now start at the one with the
bigger picture change instead of the later one. The weaker cut stays in the analysis and is named in
the optional `double_cut_timestamps`. A cut on the last frame that only ReFrame's own detector found
is dropped. On eight references, 11 slot starts move 1-2 frames earlier (5 in C, 5 in fk90, 1 in fk);
slot counts, lengths, flashes and blurs are unchanged. No schema or pacing-algorithm bump: existing
projects get this through Re-analyse. A strong warp just before a cut can still win.
[Rule, evidence and limits](TRANSITIONS.md#double-cuts).

## Blur rules beyond fk — 2026-12-22

A blur is now copied only if it stays vertical, a hidden cut may sit in a blur of up to 6 frames
(200 ms), a detected cut can move one frame to the cut inside its blur, and a blur may lose 55% of
the contrast. On the three new references: 43 → 49 of 59 cuts, 5 → 11 of 18 vertical blurs, and 5 → 0
blurs in other directions drawn as vertical, with no new false cut. fk, third, fk90, handwritten and
printed are unchanged. No schema or pacing-algorithm bump: existing projects get this through
Re-analyse. [Rules, margins and limits](TRANSITIONS.md#beyond-fk--2026-12-22).

## Blur rules measured on three new references — 2026-12-22

No code changed. Against cuts and blurs listed by eye, pacing analysis found 43 of 59 cuts and 5 of
18 vertical blurs, with 9 false or double cuts and at least 4 blurs in other directions recorded as
vertical. The rules hold only partly beyond fk; the largest single cause of missed cuts is the
4-frame limit for a hidden cut (6 of 16). [Results per
video](TRANSITIONS.md#three-new-references--2026-12-22).

## Cuts hidden by a blur — 2026-12-22

Pacing analysis now also finds a cut that a short vertical blur hides from both cut detectors. A
blur alone is not enough: the sharp frames around it must show different shots. The pass only adds
cuts. fk gains six (300, 524, 539, 553, 985, 1027) with their blurs, so 37 → 43 slots; the cut lists
of the other four e2e references are identical. Analysis takes about 1 s longer. No schema or
pacing-algorithm bump: existing projects get the cuts through Re-analyse. [Rule, margins and
limits](TRANSITIONS.md#cuts-hidden-by-a-blur).

## Re-analyse the reference in an existing project — 2026-12-22

Customize > Cuts can analyse a finished reference again from the stored video, so projects analysed
before flashes and blurs existed can get them. The old analysis stays in use until one transaction
swaps in the new one; a failure or restart leaves the project as it was. Slots whose cuts did not
move keep all the user's work, merged ones follow the slot that clearly maps, and the result says
what was reset. An up-to-date project is not written to. No schema or pacing-algorithm bump, and
nothing re-analyses by itself. On an fk project from before flashes: 44 → 37 slots, 4 flashes and
25 blurs, the same as freshly generated slots. [What is kept and
reset](TRANSITIONS.md#existing-projects-re-analyse).

## Blur transitions (Transitions PR2) — 2026-12-22

A cut hidden in a quick vertical motion blur in the reference now gets the same blur in the render:
the measured number of frames on each side of the cut, evenly strong, scaled to the output width.
Pacing analysis stores the blurs in an optional blueprint field, the slots either side of the cut
carry them, and each slot's own FFmpeg step draws them (`sdr-eq-mp4-v14`), under the captions. There
is no schema or pacing-algorithm bump, and cut lists and slot counts are identical to main for all
five e2e references. fk: 25 of the 26 blurs at detected cuts, 0 false; none in the other four. fk's
render takes about 2 s longer (about 38 s instead of 36 s). [Method, limits and
evidence](TRANSITIONS.md#blurs).

## Flash transitions (Transitions PR1) — 2026-12-21

A flash between two shots in the reference (flat white, held or fading to black) is now one cut
plus a flash effect on the slot before it, instead of 2–3 slivers of footage. Pacing analysis stores
the flashes in an optional blueprint field. Generation collapses their cuts, and the render draws
the flash in that slot's own FFmpeg step (`sdr-eq-mp4-v13`). There is no schema or pacing-algorithm
bump: old blueprints and sequences behave exactly as before, and existing ready pacing gets flashes
only after a fresh analysis. On the e2e references, fk has 4 flashes (44 → 37 slots) and third has
3 (25 → 23); fk90, handwritten and printed are identical to main. In the rendered fk video each
flash frame is within 2.4 luma of the plan. [Method, limits and evidence](TRANSITIONS.md).

## Song mode polish (Song mode PR4) — 2026-12-18

Song projects now have one-click **Generate video** (beats, slots every 2 beats, 9:16, song audio,
lyrics when the local model is installed, otherwise a plain notice, then render), a **trim** (Start
and End sliders with Play this part, at most 120 s; beats, slots, lyrics and render audio all follow
it), a framed 9:16 still of any slot under Framing, the Song/Reference choice on the Workspace create
form, a "Time my pasted lyrics" button that stays off until the text changes, and long beatless
gaps and outros split into slots like the intro. No schema bump: the trim lives in the song's
metadata and in the song binding, omitted when untrimmed.

Evidence (`evidence/song-mode/pr4/`): reference projects fk, fk90, handwritten, printed and third
give identical slots at three audio offsets, pacing, captions and transcription on main and the
branch. Generate on the sung (11 s) and spoken (39.6 s) tracks with the 7 IDK clips: 720 × 1280,
30 fps, song audio, 1 and 11 subtitle lines, every planned cut in the MP4 at its frame. A 10 s trim
of fk90 at 4-14 s: its 15 beats equal the whole-song beats inside the window, 7/7 cuts on them, the
render's audio matches the song from 4.000 s. The spoken track at 15-25 s: 3 subtitle lines, all
inside the window. Real runs found three bugs, fixed with tests: old subtitles blocked Generate's
render when no lyrics were heard; a 10 s excerpt alone fell under the beat detector's clarity (now
analysed with 10 s of song either side); a trim change reported the beats as "invalid".

## Subtitles from the song (Song mode PR3) — 2026-12-18

Song projects get a **Subtitles** section: "Read lyrics from the song" runs the local
faster-whisper model on the song itself (no render needed), and a "Paste lyrics" box re-times the
user's lines to the words heard, or spreads them over the vocal parts when almost nothing was heard
(and says so). The result opens in the existing review screen and saves as captions with the
usual styles. Missing model or extra gives the setup command. No schema bump. Real tracks exposed
two bugs, now fixed: whisper's zero-length words on music failed 7 of 19 tracks outright, and an
unheard first word pulled a line 3.5 s early. Reference sequences, pacing, captions and
transcription reads on fk, fk90, handwritten, printed and third are identical before and after.

## Song cutting styles (Song mode PR2) — 2026-12-18

Cuts in a song project now offer a cutting style: every 1, 2 or 4 beats, strong beats only (the
loudest-kick beat of each 4-beat bar) or match energy (every beat when loud, 2 in the middle, 4
when quiet), plus a shortest shot. Changing either rebuilds the slots after a warning. A song with
no clear beat cuts on a fixed grid labelled "No clear beat: cutting every X s" instead of failing,
a late first beat's intro is split into slot-sized pieces, and replacing a song keeps the old one
until the new one is valid. No schema bump: beat features and the style live in existing JSON.

fk90 song: every beat 25 cuts, every 2 12, every 4 6, strong 6, energy 13, all on detected
beats. The third reference's audio renders on a 1.0 s grid (38/38 cuts at the planned frame).
Reference slots on fk, fk90, handwritten, printed and third are identical before and after. The
e2e run, the click-through and the full suite found five bugs, now fixed: a false intro split,
"every 1 beats" wording, video wording on song upload errors, a picker that could not retry the
same file, and null style keys added to reference slot music (now omitted, so reference sequence
JSON is unchanged).

## Song projects in the app (Song mode PR1) — 2026-12-18

The create screen asks whether to start from a TikTok reference or a song. A song project
takes a song file and clips, then opens Customize, where the first section is **Song** (upload
or replace, find the beats, see the tempo). Color does not appear. Cuts show the spacing used
(every 2, 4 or 8 beats) read-only, Audio offers "Your song", and Export renders the sequence
with the footage's own colors. One-click Generate is hidden for song projects. No clear beat,
and reference-only steps on a song project, are explained in plain words. Reference projects
are validated and shown exactly as before.

A browser click-through (fk90 song, 7 clips) found 91 BPM and 26 beats, made 13 slots on every
2nd beat and rendered a 16.7 s MP4 with the song as audio. It also found two bugs, now fixed and
tested: Export blocked song renders on color matching, and every song render showed as outdated.

## Song projects, backend (Song mode PR1) — 2026-12-17

A project can now start from an uploaded song instead of a TikTok link. Schema 25 adds
`projects.kind` (existing projects become `reference`, unchanged), a `songs` table and a
`song_operations` table. The song's beats (`beats.analyze`, first 120 s) set a cut on every
2nd beat (every 4th or 8th past 60 slots), clips are dealt in turn, and the new `song` audio
mode renders the song from 0 s. Grading, camera motion and reference captions do not apply.
The frontend comes next. [SONG_MODE.md](SONG_MODE.md).

| fk90's audio + 7 IDK clips | Result |
|---|---|
| Beats | 90.67 BPM, clear |
| Slots | 13, every 2 beats, all assigned |
| Planned cuts on detected beats | 12/12 within 1 frame |
| Planned cuts on true kicks | 9/12 within 1 frame (3 off by the detector's intro lag and its -70 ms beat) |
| Cuts in the rendered MP4 | 12/12 at the planned frame, no extras |

Migrating a copy of the real data (schema 22 to 25) kept every row and media file identical.

## Beats through weaker stretches (pacing v5) — 2026-12-17

fk90's beats stopped at 9.9 s: its last two 8 s windows scored 0.47 and 0.46, under the 0.5
clarity cutoff, at the same 90.7 BPM. 0.5 stays the gate for "this song has a beat". Once a
song passes it, a neighbouring window at 0.4 or more keeps its beats when its tempo is within
4% of a kept neighbour and its beats meet onset peaks at least half as well as the clear
windows' beats. Pacing is now `scdet-cut-detector-v5`, so existing projects re-analyze once
and rebuild their slots.

| | Before | After |
|---|---|---|
| fk90 beats | 16, to 9.93 s | 26, to 16.56 s (on the kick within 12 ms, one at −70 ms) |
| fk90 cuts moved at 0.05 / 0.10 s | 11 / 11 | 20 / 20 |
| fk90 within ±1 frame at 0.05 / 0.10 s (of 20) | 10 / 11 | 17 / 20 |
| fk.edits_ | 30 / 28 / 29 of 32 | identical slots |
| handwritten, printed, third | no beat | no beat, identical slots |

No over-snapping. Of 36 corpus references, 4 clear-beat ones gain beats and no unclear one
changes. Details are in [BEAT_SYNC.md](BEAT_SYNC.md).

## Snapping cuts that trail the beat — 2026-12-15

Some editors cut a steady few frames after the beat. fk90 cuts 75 ms after each kick, so most
cuts failed the 2-frame on-beat test and never snapped. Snapping now estimates one lag per
reference: the median cut-to-beat offset, used only when at least 6 cuts sit near beats, more
than half lie within 1 frame of it, and it is over 1 frame and at most a quarter beat. Cuts
within 2 frames of beat + lag then snap with their own phase. Otherwise nothing changes. Pacing
is unchanged (snapping runs when slots are generated).

| | Before | After |
|---|---|---|
| fk90 cuts moved at 0.05 / 0.10 s | 4 / 4 | 11 / 11 |
| fk90 within ±1 frame at 0.10 s (of 20) | 4 | 11 |
| fk90 mean error at 0.05 / 0.10 s | 51.7 / 88.3 ms | 40.0 / 53.3 ms |
| fk.edits_ and three no-clear-beat references | — | identical slots |

No over-snapping. fk90's 9 cuts after 9.9 s still have no beats. Details are in
[BEAT_SYNC.md](BEAT_SYNC.md).

## Tempo ratio check (pacing v4) — 2026-12-15

A 90 BPM phonk reference read as 103.36 BPM, with beats on a 0.5 s grid for its first 4 s.
Its hats repeat every 3 sixteenths, so three of four 8 s windows picked 120 BPM (4:3). Each
window's pick is now rechecked against its 3:4, 4:3, 2:3 and 3:2 relatives with the kick
(onsets below 150 Hz) added. Octaves and clarity are unchanged. Pacing is now
`scdet-cut-detector-v4`, so existing projects re-analyze once and rebuild their slots.

| | Before | After |
|---|---|---|
| fk90 tempo label | 103.36 | 90.67 |
| fk90 beats within ±1 frame of truth | 10 of 25 (8 off the grid) | 11 of 25 (all on the grid) |
| fk.edits_ (120.6 → 126.2 BPM) | 123.05, 61 of 64 | identical |
| Clear-beat references changed, of 36 | — | fk90 only |

Open: fk90's beats stop at 9.9 s (strength 0.46 under the 0.5 threshold) and drift up to
48 ms (whole-frame tempo search). Its cuts sit 75 ms after the kick, so 16 of 20 count as
off-beat and are not snapped. Details are in [BEAT_SYNC.md](BEAT_SYNC.md).

## Beat snapping up to half a beat — 2026-12-15

On-beat cuts now move to the output's music by up to 2 frames or less than half the local beat
period. The cap was 2 frames, so an audio offset of 3+ frames moved nothing. The phase rule,
the 2-frame on-beat test and the 3-frame minimum slot are unchanged. This is the first test on
real music: a phonk car edit cut on the beat, with frame-stepped truth. Results are for the 32
output cuts that are real cuts:

| Audio offset | Within ±1 frame | Within ±50 ms | Mean error |
|---|---|---|---|
| 0 (unchanged) | 27 | 30 | 18.6 ms |
| 0.05 s (unchanged) | 25 | 30 | 28.9 ms |
| 0.10 s, before → after | 0 → 26 | 0 → 29 | 108 → 27.5 ms |

No off-beat cut moved, and no slot is under 4 frames. Open: a 90 BPM reference is labelled
103 BPM, and its beats are wrong for 4 s. Details are in [BEAT_SYNC.md](BEAT_SYNC.md).

## Accurate captions with a local vision model (opt-in) — 2026-12-15

`REFRAME_ACCURATE_CAPTIONS=local` adds a local vision model (Ollama, `qwen2.5vl:3b`, loopback
only, no API key) after the handwriting-model step. It reads only the time main's kept captions
leave free, with the experiment's prompt (exact caption text or NONE; ignore usernames,
watermarks and scene text). Guards:

- a line with no letters is dropped;
- a line read on only one grid frame is kept if OCR or the handwriting model read the same words
  within 3 s, or if one extra read 0.25 s later has the same words (line breaks ignored) or the
  same words plus later ones (a word-by-word reveal);
- a line from a whole-frame read (no discovery line there) is kept only if OCR or the
  handwriting model agree. Scene text such as a "HAPPY BIRTHDAY" sign stays on screen, so it
  passes the two-frame check otherwise.

Readings are cached as `caption_readings` kind `vision` (schema 24). Reads are capped at 120
plus 40 confirmations and 300 s per video. Caption building keeps main's reserve and at least
90 s after the model stage. Without Ollama or the model, or if the model is slow, a notice is
added and main's captions are kept.

Fresh reads, real clock, e2e copy. Scores are correct / wrong / missing / extra word-seconds.
Printed and handwritten are from run 5, before the whole-frame guard; third is from run 6, with
it.

| Reference | Mode off | Mode on | Read time |
|---|---|---|---|
| Printed | 47.10 / 2.43 / 14.80 / 0.43, 14/17, 18/34 boundaries | 52.30 / 2.43 / 9.60 / 1.23, 15/17, 17/34 | 286 → 313 s |
| Handwritten | 189.54 / 0 / 62.54 / 1.50, 8/22 boundaries | 215.40 / 0.50 / 36.18 / 0, 12/22 | 278 → 322 s |
| Third | 29.40 / 1.90 / 57.23 / 4.27, 7/45, 4/90 | 32.23 / 2.27 / 54.03 / 4.27, 9/45, 7/90 | 276 → 508 s |

Every line the model added is real caption text. The wrong word-seconds that rose come from
main's own lines: "66 any o at," (handwritten 26.6 s) and "Think rll/tll take that" (third
15 s), which main also produces with the mode off. Main itself varies between real-clock runs
(third mode off: 26.33 and 29.40 correct in one session), so single-run differences are
approximate.

The whole-frame guard was chosen offline on the experiment's guarded readings: OCR agreement
keeps handwritten 214.96 / third 52.93 correct, against 207.96 / 49.93 when whole frames are
not read at all; wrong is the same. In run 6 the model read at about 3 s per crop under memory
pressure and stopped before its confirmation reads, so third gained less than in run 5 (57.13
correct before the guard).

Run 7, all three references with the whole-frame guard (218cfad) and 7.6 GB of RAM free.
The model read at about 6 s per crop on printed and handwritten (3 s on third) and stopped at its
time limit on all three (about 225 s each, before most confirmation reads), so these gains are
smaller than in run 5:

| Reference | Mode off | Mode on (run 7) | Model reads, time | Lines the model added |
|---|---|---|---|---|
| Printed | 47.10 / 2.43 / 14.80 / 0.43 (+3.64 outside) | 50.50 / 1.70 / 12.13 / 0.43 (+2.23 outside), 15/17, 24/34 | 38, 226 s | "i'm done embarrassing myself" |
| Handwritten | 189.54 / 0 / 62.54 / 1.50 | 191.07 / 0 / 61.01 / 1.73, 10/11, 12/22 | 39, 224 s | "No, I'm serious, Soph."; "Okay. But I'm never gonna / do any of that, anyway." |
| Third | 29.40 / 1.90 / 57.23 / 4.27 | 30.13 / 3.27 / 55.13 / 3.94, 9/45, 7/90 | 76, 229 s | "Think i'll take that"; "but who knows" |

Model-added wrong: printed 0, handwritten 0, third 0.13 ("Think i'll take that" stays 0.13 s
into "to"). Third's other +1.23 wrong is main's own OCR ("ho knows", "b ho knows", "t who
knows", "Always gonna lave"). Read time rose by about 220–230 s on each reference.

Known limits: short captions such as "no," are rarely read in time; the model can repeat a
misread on several frames ("but what" for "but who"), which the two-frame check accepts; the
first read after Ollama starts can take 20 s to 2 minutes; the model needs about 3 GB of free
memory; reads took 3–8 s each on this machine, so the 300 s model budget often ends
before every gap is read.

## Unstable OCR variants of an unchanged caption line — 2026-12-14

OCR can read the same unchanged line differently from frame to frame: "66 any o at,", "do any o!"
and "do any of that, anyway," for one handwritten line; "b ho knows" and "t who knows" for
"but who knows". A garbage variant that passed as reliable kept its own wording even when the
same glyphs were read differently on more frames, so captions flickered into short pieces and
were dropped. Now the wording read on more frames wins (at least two, strictly more than the
variant). A reading with equal or more support keeps its own wording.

Fresh read, real clock, e2e copy. Scores are correct / wrong / missing / extra word-seconds.

| Reference | Before | After |
|---|---|---|
| Printed | 48.50 / 1.53 / 14.30 / 0.27 (+1.97 outside), 14/17, 24/34 boundaries | 49.60 / 1.80 / 12.93 / 0.00 (+0.84 outside), 14/17, 27/34 |
| Handwritten | 178.47 / 0 / 73.61 / 1.73, 8/22 | 184.07 / 0 / 68.01 / 1.73, 10/22 |
| Third | 30.20 / 3.10 / 55.23 / 4.20, 8/90 | 38.13 / 2.76 / 47.64 / 4.20, 12/90 |

Printed's extra 0.27 wrong is "im done" for "i'm done", a misread already in earlier runs.
"66 any o at," still shows at 26.57–27.0 s on the handwritten reference: the line is still
being drawn there, so its glyphs do not match the finished line and the vote does not apply.

Count-based work limits ("fix 2") were tried on top again and set aside. They made results
repeatable, but printed fell to 11/17 and one read took 542 s on a slower pass.

## Fresh handwritten caption coverage — 2026-12-13

A diagnosis of fresh caption reads found that most captions are found but then lost: the
handwriting model reads too few lines, and the cue filters drop what it does read. Reads were
cold (no cached readings) on the real clock, and each lost phase was traced to a stage. The
Phase 1 report, per-phase attribution and raw debug output are kept outside the repository, in
the e2e copy's `evidence/handwritten-coverage/`.

Three fixes:
- **Model inputs go to unsettled lines.** Line groups OCR already read reliably and alike on two
  frames no longer use the handwriting model's 8 groups (16 crops).
- **A line shown for more than 3 s is one model group.** Groups were anchored to their first row,
  so "You know I want you to know" (1.6–7.0 s) took 6 of the 16 crops.
- **Lines are judged separately.** One unreadable line (handwritten "I" read as "1": "1 Just
  want…") no longer drops the readable lines of its caption. The cue is marked for review.

Fresh read, real clock, e2e copy. Scores are correct / wrong / missing / extra word-seconds.

| Reference | main | This change |
|---|---|---|
| Printed | 47.10 / 2.43 / 14.80 / 0.43 (+3.94 outside), 14/17, 18/34 boundaries | 48.50 / 1.53 / 14.30 / 0.27 (+1.97 outside), 14/17, 24/34 |
| Handwritten | 171.20 / 0 / 80.88 / 0, 6/22 boundaries (138–171 between identical runs) | 178.47 / 0 / 73.61 / 1.73, 8/22 |
| Third | 24.17 / 1.70 / 62.67 / 4.20, 2/90 boundaries | 30.20 / 3.10 / 55.23 / 4.20, 8/90 |

Every added wrong or extra word is an OCR misread already present in earlier runs' raw output
("66 any o at," on handwritten; "lave", "yean" on third), now shown because more of its line is
kept.

Still open:
- **Machine speed.** Reads keep their per-stage wall-clock limits, so results vary between
  identical runs. Count-based limits made results repeatable but cost printed three captions;
  that work is set aside until the cause is isolated.
- **Appearance fitting** keeps its own time budget, so caption style can vary with machine speed.
- **Unstable per-line OCR** lets garbage variants through as reliable.
- **Third reference:** the 0.5 s grid misses its word-by-word phases, single words under 4
  letters are dropped, and thin white text reads poorly.

## UI redesign — 2026-11-25

Four PRs rebuilt the interface on one set of design tokens (`globals.css` `@theme static`) and
the `app/ui.tsx` primitives. Layout and visual changes only; no API changes.
1. **Foundation:** tokens, Inter Tight, the primitives and a single `AppHeader`.
2. **Create, Generating and Result:** one create card with three steps, a stage-by-stage
   progress panel, one failure Banner with recovery grouped beneath, and a centred result.
3. **Customize shell:** a section rail (state dots), the stage and a scrolling inspector with a
   per-section sticky footer. Customize has one header with a single "Close Customize" exit.
4. **Section panels:** flat panels split by hairlines, Badge statuses and Banner errors. Save
   actions sit in the inspector footer. Long explanations and revision lines move into a closing
   "Details" disclosure.

PR 4 also fixed the Cuts panel rejecting schema 2 sequences ("Invalid sequence response.").

Two backend problems found during the redesign were fixed in a follow-up PR:
- Colour matches for slots removed by a sequence regeneration or save are now pruned with the
  sequence write, and at startup for older projects. Before, they accumulated past the colour
  panel's 70-entry limit ("Invalid color match response.").
- Overlapping preview and status requests now wait their turn. Before, `main.saved_still`
  returned 409 `reference_busy` whenever another short request held the lock.

## Third reference: generalisation test — 2026-11-24

The pipeline was validated on a third reference: a 38.75 s, 1440×1080 HEVC 60 fps
film-dialogue edit. Its truth was hand-labelled before any app run: 19 cuts, no clear beat
(max clarity 0.25), no confident roll, and 45 word-by-word caption phases.

Isolated e2e, a fresh UI project with the 7 IDK clips:
- **Cuts:** 18/19 → **19/19**, slot precision 0.75 → 0.83. The 4 remaining false slot cuts are
  flash edges.
- **Camera motion:** before, none was copied. Now all 27 shots are saved, with one shot still,
  and applied motion matches intended on all 19 measurable slots.
- **Snapping:** correctly stays off at offset 0 and at +0.25 s.
- **Handwritten and printed:** unchanged — 18/18, 21/21, identical motion and rolls, and the
  caption retry at 251.61 / 0 / 0.47 / 2.55, 17/22.

Three fixes:
- **Cut detector:** burned-in captions no longer drive it (gradient cap plus a ±1 px alignment
  gate; pacing `scdet-cut-detector-v3`).
- **Camera motion:** a shot beyond the motion model's bounds copies no motion, instead of
  failing every shot.
- **Audio:** a new project's slots now sync to the requested audio. Before, they read the
  default `original`, so they could never snap.

Partial:
- flash edges as short slots;
- one false roll (a head tilt);
- 8 mm tracking drift;
- captions at about 30 of 88.5 word-seconds, because OCR keeps only finished lines and misses
  low-contrast text.

[Truth, results, margins and timing](../evidence/third/README.md).

## Cuts on the music — 2026-11-23

Slots now cut at every reference cut.
- **Pacing schema 2:** scdet plus the camera-motion cut detector, which catches the dark and similar-looking cuts scdet missed.
- **One timeline:** output and reference share a timeline, so the export's cuts meet the reference music exactly where the reference's cuts do.
- **Beats:** pacing also measures the reference's rhythm with NumPy. On-beat cuts snap to the output music only when it is offset from the reference and its beat is clear; otherwise slots keep the reference's cut timing.
- **Short pieces:** 1–2-frame pieces merge into the previous slot; 3–5-frame montage shots stay.
- **Old data:** v1 pacing and sequences become stale, and generation rebuilds old slot checkpoints.

Isolated e2e (UI, both references):
- **Exported cuts:** 18/18 and 21/21, every one exact (before: 14/18 and 13/21). Slots went from 15 to 19 and from 14 to 22.
- **Music alignment:** export cuts are now on onsets and beats at the reference's own rates (printed: 52% / 86% of cuts within ±1 / ±2 frames of an onset).
- **Rhythm:** neither reference has a clear beat, so nothing was snapped.
- **Unchanged:** camera motion curves and the handwritten caption retry (251.61 / 0 / 0.47 / 2.55, 17/22).
- **Timing:** pacing re-analysis takes 6–15 s, and generation to the caption-review pause took 468 s and 395 s.

[Design, evidence and limits](BEAT_SYNC.md).

## Camera roll copying — 2026-11-23

Sequence exports now copy the reference's camera roll as well as its zoom and pan. A shot rolls only when two checks pass:
- its smoothed angle reaches 1°;
- in local 10-frame windows, the angle actually aligns the picture.

Investigating every reference shot showed that the larger raw angles are mostly not camera roll: subject motion (a swimmer, a close-up body), noise, or 26° of drift over the printed long take. Angle shake is stored separately. The roll is applied with FFmpeg `rotate` before `zoompan`. The base zoom keeps the turned corners inside the picture, under the same 1.35 cap and scale-down notice. Fit turns only the picture, never its bars. Settings move to schema version 2; earlier saved angles are never applied.

Isolated e2e:
- Only the two real rolls apply: handwritten +2.3° and printed −3.1°. The printed one measures 0.99 of the applied angle in the export. The dark handwritten slot under-reads, but the intended angle fits 11/11 checked frames.
- Zoom/pan results, cut detection (18/18, 21/21) and the handwritten caption retry (251.61 / 0 / 0.47 / 2.55, 17/22) are unchanged.
- The motion step takes 10.5–20.7 s of its 60 s bound.

Limit: footage with black borders baked into the picture that framing keeps now shows the border edge tilting. [Method, evidence and limits](CAMERA_MOTION.md#rotation).

## Shot cuts for camera motion — 2026-11-22

Camera motion no longer runs a curve across a cut that pacing missed. Its own 30 fps decode now runs a cut detector:
- brightness-normalized histogram plus edge-structure change, compared with the motion on both sides;
- a brightness jump for near-black frames;
- flash rejection and dissolve detection.

It splits the saved pacing shots at those cuts. A slot whose reference interval spans a cut continues into the next shot's motion. Pacing (slot timing) still uses scdet, deliberately: changing it would invalidate saved sequences and needs its own change.

Against hand-labelled truth (within 2 frames), recall rises from 0.78 to 1.00 (handwritten, 18 cuts) and from 0.62 to 1.00 (printed, 21 cuts); precision stays 1.00. The printed 28 s "shot" is a real long take. Detection adds about 0.7–2 s to the motion step.

In the e2e runs, fake moves across missed cuts are gone and moves scaled down for the zoom margin drop from 3 to 1 slot in each reference; every measured moving slot has the right direction.

`Start-ReFrame.ps1` now also runs on Windows PowerShell 5.1 with redirected output. [Method, evidence and limits](CAMERA_MOTION.md#shot-cuts).

## Camera motion copying — 2026-11-22

Generation now measures each reference shot's camera motion (zoom, pan, punch-in and shake; rotation is measured only). The measurements are saved as a revisioned, default-on setting (schema 23). Sequence exports apply them per slot with an edge-safe `zoompan`: after the framing crop for Fill, before the bars for Fit. Customize → Export can turn it off.

Isolated e2e: the 7 static handwritten slots are pixel-identical to a motion-off render. 6 of 8 handwritten and 4 of 5 printed moving slots measure 0.91–1.06 of the applied magnitude, in the right direction; handwritten timing is within 3 frames. No requested crop leaves the picture. Detection takes 14–16 s per reference, and generation time is within run-to-run variation. The handwritten caption retry stays at 251.61 / 0 / 0.47 / 2.55, 17/22.

Limits: pacing's shot boundaries decide the curves, moves beyond the 1.35 zoom margin are scaled down, rotation is not applied, and a large moving subject can read as camera motion. [Design, method and evidence](CAMERA_MOTION.md).

## Consistent caption sizes within a lettering group — 2026-11-22

Lines of one handwriting got very different partial-read size estimates (7.73% for the opening, 6.03% for "I've done it all..."), so a group's median depended on which lines were read. Patrick Hand's straight apostrophe sits above its ascenders, so every line containing one rendered 16% taller at size 10 and estimated 16% smaller; the reference lettering keeps apostrophes inside the letter band. Rendered letter height is now measured on the line without apostrophes and quotation marks (`letter_sample`); width and baseline still use the full line. DejaVu Sans and Barlow Condensed apostrophes stay within the letters, so printed sizes are unchanged. The width-sample bound rises from 24 to 48 for the second sample per line.

Isolated e2e (backup copy; real `data/` unchanged), same flows as above:

| Reference | Before | After |
|---|---|---|
| Handwritten retry flow, height at 6 moments | 0.80–0.86 | 0.93–1.05 |
| Handwritten retry score | 251.61 / 0 / 0.47 / 2.55, 17/22 | unchanged |
| Printed fresh read, height at 4 shown moments | 0.95–1.05 | identical (same sizes as main) |

The printed fresh read scored 47.10–48.10 correct, 22–23/34 today; main on the same machine and day scored 47.90, 20/34 with identical sizes, so that drop is fewer OCR reads in the budget (249–293 vs 407), not this change. The 14.7 s printed caption is still not detected.

## Fresh caption coverage on printed references — 2026-11-21

Profiling a printed reference (small yellow bottom captions over bright pink scenes) showed the early captions were read but the wrong region was OCR'd: `retry_crops` keeps one colour mask per frame, and sparse wall speckle or poster lettering outscored the small solid caption; with a coloured region found, full-frame OCR was skipped. Bands starting below 0.94 of the height were also dropped (one caption started at 0.947). The best block is unchanged; the best solid-glyph band outside it (density >= 0.15, >= 5 strokes) is offered as a third crop and its lines join discovery, and bands may start down to 0.96. Stability votes treat apostrophe-only variants ("i'm"/"im") as one wording. The partial-read fallback now picks DejaVu Sans or Barlow Condensed by rendered line proportions (once per read) and anchors so rendered ink bottom lands on the observed ink bottom.

Isolated e2e (backup copy; real `data/` unchanged), fresh read, no retry:

| Reference | Before | After |
|---|---|---|
| Printed (truth.json, 64.33 word-s) | 24.94 / 0.40 / 39.00 / 0.93, 10/34, 6/17 captions | 52.89 / 1.77 / 9.67 / 0.00, 28/34, 14/17 captions (82.2%) |
| Printed text height / vertical | 0.69–0.77; ~13 px low | 0.95–1.05; −1 to −12 px (descender lines sit high) |
| Handwritten fresh detect (warm cache) | 150.18–154.09, 6–10/22 | 163.10, 10/22 |
| Handwritten retry flow | 251.61 / 0 / 0.47 / 2.55, 17/22 | unchanged |

Caption read 279 s printed, 273 s handwritten (budget still used up; refinement takes ~57%). Still missed: "i'm done embarrassing myself" and the two 0.2–0.3 s "no," captions. Handwritten height this run is 0.80–0.86 (PR #6 run: 0.90–1.00): identical per-line estimates on main and this branch (7.73% opening, 6.03% later lines), but the extra lines read shift the same-font median from 6.88 to 6.03.

## Caption size matches the reference; misread re-reads keep saved cues — 2026-11-21

Exports rendered captions at about a third of the reference lettering height. The estimator was right (a fresh read sized the opening at 8.59%); kept verified/corrected cues carried lettering estimated by older code (2.93%). Users verify wording and timing, not lettering, so kept cues now take the overlapping fresh cue's appearance (or the nearest same-ink lettering, keeping their own placement); manual styles stay. Lettering groups prefer a fitted font over the unfitted default and take their size only from that font's calibrated sizes. Re-reads match by character-level fuzzy text, so a coarser retry with one misread word no longer replaces a finer saved cue; restyling also requires that fuzzy match, so a coarse neighboring read cannot lend a missed cue its lettering or position.

Isolated e2e (backup copy; real `data/` unchanged, 34/34 SHA-256 match), Retry caption reading with Replace then Use detected captions:

| Export | Correct | Wrong | Missing | Extra | Boundaries ≤ 0.2 s | Export/reference text height |
|---|---:|---:|---:|---:|---:|---|
| Lettering groups (PR #5) | 251.61 | 0 | 0.47 | 2.55 | 17/22 | 0.34–0.38 |
| This branch | 251.61 | 0 | 0.47 | 2.55 | 17/22 | 0.90–1.00 |

Height is median line ink height on paired frames at 3.5/6.5/16.7/23.2/28.0/35.0 s: 0.96, 0.90, 0.94, 1.00, 0.95, 1.00 (shared Patrick Hand 6.88%). The quick size estimate had assumed ink is 0.67 of the font size for every font (150x glyph height); libass ink per point is about 0.78 for Patrick Hand and 0.82 for DejaVu Sans, so it now calibrates from each cue's own width-sample render (same ffmpeg call). Caption read 274.5 s; retry 377 s; Use detected captions 40 s (render 26.9 s).

## Caption style per lettering group; picture-aware placement — 2026-11-21

Saved automatic caption tracks now share one style per lettering group: assisted cues are grouped by ink color and size (running median, so an early outlier cannot split a group) and get the group's median size/ink, dominant font and median outline; placement stays per cue and manual styles are untouched. The caption review keeps raw readings, so retries still compare against what was read. Reference placement and size map into the active picture of the sequence slot showing each cue (Fit pillar/letterbox; Fill keeps the full canvas), and widths fit inside that picture. A new test pins that fewer, coarser retry cues keep better saved cues.

Isolated e2e (backup copy, this branch merged locally with the caption-retry fix; real `data/` unchanged, 34/34 SHA-256 match), Retry caption reading with Replace then Use detected captions:

| Export | Correct | Wrong | Missing | Extra | Boundaries ≤ 0.2 s | Yellow-cue styles |
|---|---:|---:|---:|---:|---:|---|
| Caption-retry fix | 251.61 | 0 | 0.47 | 2.55 | 17/22 | 2 fonts, sizes 1.81–3.70% |
| This branch | 251.61 | 0 | 0.47 | 2.55 | 17/22 | Patrick Hand, 2.93% |

Caption read 274.1 s (was 272.3 s); export render 23.4 s (was 24.0 s). Placement is unchanged on this project: its pillarboxes are full height and every reference caption is horizontally centered. Open: overall caption size remains about 40% of the reference lettering height; a one-word misreading in a three-word cue falls below the 0.8 word-match ratio, so a coarser retry can replace that saved cue.

## Caption retry keeps the review; boundary refinement budget — 2026-11-21

- **Replace-confirmed retries keep the caption review** unless the reference changed. Previously any saved-edit change discarded it, including verified/corrected cues and the protected manual correction. Verified and corrected cues still survive unless *Replace my verified or corrected cues* is chosen.
- **Boundary refinement** now handles observed changes before probing unchanged intervals and may use the remaining overall 300 s budget. Profiling the real reference showed refinement starting at ~168 s with ~14 s left and one new read, so cues snapped to the 0.5 s discovery grid.
- **Isolated e2e** on a copy of the real project (reference `7670291844579740950`; same retry → *Use detected captions* flow), scored with the half-open word-second evaluator from [CAPTION_BASELINE_PROVENANCE.md](CAPTION_BASELINE_PROVENANCE.md):

| Export | Correct | Wrong | Missing | Extra | Boundaries ≤ 0.2 s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Saved review, accumulated (2026-10-18) | 227.71 | 1.80 | 22.57 | 3.79 | — |
| Before (post framing fix) | 153.85 | 0 | 98.23 | 0 | 6/22 |
| After | **251.61** | 0 | 0.47 | 2.55 | **17/22** |

  The gain comes mainly from keeping reviewed cues. A fresh whole-reference read alone, on the same warm OCR cache, still reads ~154 correct word-seconds: refinement went from 41 s / 19 new reads to 135 s / 79 new reads, moving 13/20 boundaries off the 0.5 s grid and raising boundaries ≤ 0.2 s from 6/22 to 10/22. Reading budget is still exhausted; replies and the middle promise line are still not read fresh. Appearance (font family/size consistency) is unchanged.

## Bounded handwritten-reply decision — 2026-10-18

**NO-GO for unattended completion with the current approach.** One new bounded experiment used 12 complete source-bound crops (four native frames; two preparations per line): **12 fresh TrOCR + 12 fresh Tesseract evaluations, zero experimental cache hits**, no download/cache changes. TrOCR correctly read all three reply lines, including “too”; Tesseract still failed the lower ending. Correct cached model words already exist; explicit cross-reader conflicts and incomplete automatic localization/timing prevent safe saved completion. [Exact lines, outputs and decision](CAPTION_BASELINE_PROVENANCE.md#bounded-reply-decision--2026-10-18).

No production patch manufactured and no saved change: revision **61**, 227.7133 correct / 1.8 wrong / 22.5667 missing / 3.7867 extra word-seconds. All database contents and 19 existing media/output files unchanged; recovered opening, protected manual correction, both projects/all 16 clips and Customize preserved. No full captioned export, whole-reference retry, browser/render repeat or incomplete-caption override. **Handwritten acceptance not passed; image mode 0%.** Minimum next option is optional manual reply correction in the existing editor; no new task started.

## Current caption recovery — 2026-10-18

**Partial recovery, not complete handwritten acceptance.** [Per-cue baseline provenance, interval comparison and final actual-project evidence](CAPTION_BASELINE_PROVENANCE.md). The stronger review is mixed accumulated/retried/restored evidence with one manual correction and some unknown historical timing, not a clean automatic target.

Source-region binding/verified glyph continuity and refinement-conflict propagation corrected. Actual saved score improves **196.9133 / 3.2 / 51.9667 / 3.7867 → 227.7133 / 1.8000 / 22.5667 / 3.7867** (correct / wrong / missing / extra word-seconds, exact manual interval/title excluded). Both opening phases are continuous. Stronger mixed review remains 236.7133 / 0 / 15.3667 / 1.92; final replies remain wrong/missing.

First whole integration failed to publish coarse replacements. A normal targeted actual-project retry saved fine observations; an additional whole retry retained them: revision **61**, **185.24 s**, 19 saved cues, 18 unresolved regions. This is accumulated automatic evidence plus a separately protected manual cue, not a recorded-input replay or restored proposal. No forced handwritten export. Existing video/settings/fonts/analyses and both projects/all 16 clips remain intact.

**Caption repair 63% of the last reported correct-word deficit recovered; complete handwritten acceptance 0% / not passed.** The remaining deficit is 9.0 word-seconds; conflicting final replies, coarse whole-run timing and scenery false blockers remain. Customize stays unchanged and previously verified. Image mode **0%**; overall reassessment remains with the architect. Earlier results below are historical.

## Earlier acceptance follow-up — 2026-10-18

- **Customize implementation 100% / scoped UI verification 100%:** actual 1440px and 390px screenshots delivered, native Choose videos selected two real files and Add footage selected a third; all three persisted after refresh in an isolated project. Scope labels and shot-time formatting corrected. Advanced editors, drafts, saving and existing supported export retained. This is browser viewport evidence, not physical-phone acceptance. [UI audit](CUSTOMIZE_WORKSPACE.md).
- **Caption regression repair 60% / complete handwritten acceptance 0%:** four demonstrated routing/pair/empty-observation/publication faults corrected. Targeted normal publication repaired the first opening phase. One final-code whole extraction in an isolated current-project copy remained partial: 209.28 s, 19 saved cues, 32 unresolved regions. Whole-run saved correct word-seconds **196.9133 → 200.9133**. A later publication-only fix preserved the third line; its separately labelled normal-worker replay scores **212.3133**, below stronger retained **236.7133**. No second full extraction followed that publication edit. Opening/multiline gaps and malformed replies remain; no forced export or restoration. [Comparable metrics, stage trace and grouped durations](CAPTION_TEMPORAL_ACCURACY.md).
- Both real projects, 16 clips, protected correction, analyses/fonts/settings and prior output preserved; actual current review not replaced by the isolated diagnostic. No model download or media retrieval. Image mode **0%**. Overall reassessment remains with the architect.

## Historical follow-up — 2026-10-17

Customize's scoped redesign is implemented and browser-verified (**100%**): stable actual output/sequence, task navigation, contextual slot/cue controls, preserved drafts, explicit saves and responsive 1440/768/390 layouts. Advanced capabilities remain mapped in [the workspace inventory and real export evidence](CUSTOMIZE_WORKSPACE.md).

Caption follow-up **60%**, **not accepted as complete handwritten recreation**. Final v19 received a fresh whole-reference run: 81/81 discovery points, 187.94 seconds through saved failure, 18 retained review cues and 32 unresolved regions. Interval scoring exposes wrong/missing/fragmented phases hidden by best-line presence; fresh continuous coverage regresses. Supported printed/multiline/Arabic pass, scenery false blockers remain. Previous output/manual correction preserved; no forced handwritten export or post-run restoration. [Timed evidence and exact failures](CAPTION_TEMPORAL_ACCURACY.md). Image mode **0%**; overall reassessment remains with the architect.

## Milestone 1: development foundation

The responsive Next.js shell and FastAPI health endpoint remain in place. Frontend and backend foundation checks run in CI.

## Milestone 2: TikTok reference-access feasibility

ReFrame's intended inputs are a TikTok link for the reference and, separately, uploaded user clips. A corrected developer-only probe under `tools/` retrieved one public TikTok documentation sample on 2026-09-29 and verified 12,288 decoded RGB frame bytes plus 16,000 decoded audio samples. The earlier probe observation remains documented, including its exit-code-only decode limitation. Another canonical sample failed at metadata extraction, and tested short-link fixtures resolved to TikTok's home page. See [the evidence and limits](TIKTOK_REFERENCE_FEASIBILITY.md).

The decision is **proceed experimentally**: local technical feasibility is demonstrated for one link. Production-host reliability, rights and platform permission, and a working fresh short link remain unresolved. The architect will choose any production ingestion approach after reviewing this evidence.

## Milestone 3: reference selection

The app accepts full TikTok video URLs, retrieves public title and creator metadata through TikTok oEmbed, and lets the user select or clear a reference. Short links receive guidance to paste the full URL. Selection is in memory and clears on refresh. This milestone does not retrieve, analyze, or reuse media; a metadata result does not establish access or rights.

## Milestone 4: temporary clip inspection

After reference selection, one user-owned MP4 or MOV clip can be uploaded for technical inspection. Limits are 100 MiB for the file, 101 MiB for the multipart request, 120 seconds, and 4096 pixels per dimension; audio is optional. The endpoint accepts only one file field, permits one inspection at a time per process, and has 30-second request and 15-second FFprobe limits. It returns size, duration, dimensions, codec and audio metadata, then deletes the staged clip. Selection and clip details are in memory; refresh clears them and the clip must be uploaded again when needed. FFprobe is required for clip inspection.

On 2026-09-30, a locally generated 74,889-byte MP4 was inspected through the browser with FFprobe 9.0.2. The app reported 2 seconds, 320 × 240 pixels, MPEG-4 video, AAC audio and 24 fps. The dedicated inspection directory was empty after the response. Generated MP4 and MOV integration fixtures and a corrupt file were also checked with the real tools.

## Milestone 5: persistent local projects

Saved projects now retain one fixed TikTok reference snapshot and one validated user clip. Names are trimmed to 1–80 characters; up to 10 projects are allowed. UUID project URLs restore state after refresh. The backend stores metadata in `data/reframe.sqlite3`, stages uploads separately in `data/project-staging/`, and retains generated media names under `data/projects/<UUID>/`. Runtime data remains ignored and outside the public frontend directory. SHA-256 is computed while streaming. The existing limits and temporary-only inspection API remain unchanged.

The persisted staging/validated/ready lifecycle makes interrupted file/database commits detectable. Startup reconciles owned staging and retained media, verifies digests and marks missing/corrupt media unavailable. Matching retained bytes from an interrupted validated commit can recover to ready. Deletion persists a deleting state and stays retryable after cleanup failure. Conflicting upload/deletion is serialized in this single process. Server workers own separate SQLite connections; cancellation joins worker work before ownership is released. The frontend makes saved metadata snapshots and local retention explicit and confirms deletion by project name.

On 2026-09-30, a browser demonstration created a project, retained the generated 74,889-byte MP4, refreshed, restarted the backend as a new normal process, reopened the same UUID URL and recovered the snapshot and metadata: 2 seconds, 320 × 240, MPEG-4/AAC, 24 fps, SHA-256 `9e8d1ae7ad80d0c8a3217dfea71e022aa8a6a443e8c27ef104613e7fcaee0531`. The retained file was still present after restart. Confirmed deletion returned 204; SQLite then had zero demo project/clip records, its project directory was absent and staging was empty.

Live oEmbed reference inspection succeeded, but the server-side reinspection at project creation was rate-limited (503). The persistence demonstration therefore used an explicitly labeled local reference fixture for creation, with the real upload, FFprobe 9.0.2, SQLite/filesystem, refresh, restart and deletion flow. Reopen after restart used the normal backend and no fixture/upstream call. This does not claim successful live reference creation. Automated tests mock TikTok, use isolated databases/directories and include generated real-media persistence checks.

## Limitations

The app is single-user and loopback-only, with one backend process. It has no cloud storage, authentication, clip replacement, multiple clips, blueprint editing, footage matching, edit planning, rendering or image mode. Reference analysis covers color and estimated cuts/pacing. Retained clip digest validation happens at startup; ordinary project reads check file presence/size. Analysis status/start/recovery additionally verify each analyzed source hash. There is no media playback/serving route. Cancellation after a completed clip commit may leave a saved clip; reopen to check before retrying. The developer CLI remains temporary-only. Experimental app retrieval is not a production importer. Health and reference metadata do not require FFprobe. Hard backend termination bypasses graceful join guarantees; unconfirmed process cleanup is quarantined for manual review. A working fresh short-link sample remains unvalidated and short links are not supported in the app.

## Milestone 6: experimental saved reference media

Saved projects can explicitly retrieve their fixed canonical reference into separate local media storage. A single lifecycle-owned task exposes persisted idle/running/ready/failed status with unique operation IDs, UTC timestamps and safe failures. Duplicate starts reuse running operations, another project receives busy, ready media is reused, and failed work needs explicit retry. Shutdown/deletion signal and join owned processing; no network download holds the project lock. Schema version 2 migrates version 1 preserving clips/projects. Startup marks unfinished retrieval interrupted, reconciles retained media and cleans owned staging without automatic downloading. Unconfirmed containment remains quarantined with an explicit cleanup failure.

The shared engine retains reviewed process/resource safeguards and verifies ID, ≤50 MiB file, genuine video, positive finite duration ≤120 seconds, dimensions ≤4096, 12,288 RGB frame bytes and at least one complete PCM sample if audio exists. Audio is optional. The 60 MiB staging watchdog polls every 100 ms and can overshoot; the processing deadline is 150 seconds. Stored metadata includes digest, size, codecs, dimensions, duration, audio presence, decoded counts, retrieval date and versions. The browser polls for at most 3 minutes, supports retry, restores persisted status and leaves server processing running when navigating away. At the Milestone 6 boundary, style analysis was not implemented; Milestone 7 adds color analysis below.

On **2026-09-30 18:22:33 UTC**, one live documentation-sample attempt through the shared engine succeeded on Windows/Python 3.12.14, yt-dlp 2026.8.19 and FFmpeg/FFprobe 9.0.2. The numeric ID matched `6718335390845095173`; 2,004,627 bytes, 10.495011 seconds, 720 × 1280, HEVC/AAC, **12,288 decoded frame bytes and 16,000 audio samples**. SHA-256: `5fa05e7138b9e28ae66b4647e6828287692b91e23d4b3c2afc2ab334d31e5261`. Temporary media was removed. This is live engine evidence, not a claim of a live saved-project/browser workflow; that persistence lifecycle is covered by isolated deterministic tests. Normal project creation still uses real oEmbed without fixture fallback. Earlier Milestone 2/5 observations remain historical evidence.

Local Windows gates passed: **139 backend tests**, Ruff lint/format, **28 frontend tests**, frontend lint/typecheck/production build, and **20 existing spike tests** including both child-containment cases and real timeout handling. New tests cover identity/size/duration/dimensions/cover art/empty decode, optional audio, real generated-media decoding, retention and ready reuse, busy/duplicate/retry, file/database/cleanup compensation, schema-1 migration preserving a clip, interrupted/corrupt-media recovery, deletion/shutdown joins, stale commits, canceled-start ownership, responsive reads and browser polling/navigation/retry. CI retains Ubuntu FFmpeg and all foundation gates; TikTok boundaries are mocked.

## Milestone 7: persisted reference color analysis

The retained reference can be analyzed offline through typed project-scoped POST/GET `/api/projects/{UUID}/style-blueprint`. A validated [JSON blueprint schema version 1](STYLE_BLUEPRINT.schema.json), algorithm `encoded-rgb-midpoints-v1`, persists with source identity/hash, versions, 12 midpoint targets/successful samples, decoded byte count, color metadata, warnings, RGB means, encoded brightness percentiles, contrast, saturation and palette. Pacing/transitions/captions/audio remain explicitly `not_analyzed`. Database version 3 adds color operations while preserving older projects, clips and reference records. Completed results are committed atomically after staging cleanup; hash/algorithm changes, missing media and stale/deleted/canceled workers cannot expose a ready result.

The existing lifecycle owner now coordinates retrieval and analysis globally, reuses duplicate starts/ready results, requires explicit retry, joins deletion/shutdown and marks interrupted restart work failed without automatic restart. Uncertain containment preserves staging and blocks all new media jobs pending manual review. The read-only UI restores status after refresh, bounds polling and displays palette, measurements, coverage, assumptions and interpretation limits. Methods and bounds are documented in [README](../README.md#read-only-reference-color-blueprint) and [architecture](ARCHITECTURE.md#offline-persisted-color-analysis).

### Reproducible evidence, 2026-09-30

Real Windows FFmpeg/FFprobe **9.0.2**, Python **3.12.14** processed generated lossless RGB fixtures: pure red/green/blue, gray, black and white matched expected channel means/encoded brightness/saturation; a three-second red→green→blue clip produced 12 midpoint samples, **331,776 RGB bytes**, equal channel means and three one-third palette bins. A single-frame 0.083-second clip produced 12 repeated samples and the missing-tag warning. A real BT.2020/PQ-tagged fixture was rejected as `unsupported_color`. Fixtures are synthetic, not TikTok downloads. Tests also verify deterministic palette coverage/ties and percentile interpolation.

The browser used two explicitly labeled synthetic reference fixtures in isolated storage, with no TikTok call or production project-creation fallback. Analyze reached ready at **19:36:30 UTC**; the changing-color fixture SHA-256 was `1cc03d0cc7b4fbab61b97652fd28a4c59fb12cd6ae74b8362c23b20eaa535d78`. It displayed blue/green/red **33.3% each**, RGB means **33.3% each**, brightness p05/p50/p95 **7.2% / 21.3% / 71.5%** (stored values **0.0722 / 0.2126 / 0.7152**), contrast **64.3%**, saturation **100%**, coverage **100%**, and targets **0.125 through 2.875 seconds in 0.25-second steps**. Refresh restored the same operation `91901113-f8f7-4630-ae9c-eaa82edfe730` and analyzed timestamp. The HDR fixture exposed a safe failure and explicit retry; retry changed operation `0d1e9e13-dcf0-4ded-a96f-8d61a2679643` to `0b93c937-0a48-41a7-9b74-60f98cd97e45` and again rejected the unchanged unsupported input. A retry is not a promise of compatibility. Both owned test servers were stopped and isolated fixture storage removed after verification.

Real helper subprocesses exercise deadline/cancellation/deletion/shutdown joins through the reviewed containment engine. Mocked boundaries exercise empty/truncated/oversized decoded output, contention, cleanup uncertainty and cleanup failure; they do not establish FFmpeg/network compatibility. Isolated SQLite tests cover migration preserving all three retained record types, restart/reuse, same-size hash invalidation, stale commits and quarantine. No additional live TikTok test was performed; Milestone 2/5/6 retrieval evidence remains historical.

Local gates: **164 backend tests**, Ruff lint/format, **32 frontend tests**, frontend lint/typecheck/production build and **20 spike tests**. A real SQLite trigger failure verifies ready-write rollback with no partial blueprint; missing-source rejection also has regression coverage. The published JSON schema was checked against the validated model. The unchanged Foundation workflow runs the corresponding Ubuntu gates, including generated real FFmpeg tests and POSIX helper containment; CI contacts no TikTok service.

Milestone 7 implementation completion: **100%**, subject to architect acceptance. Overall ReFrame progress: **approximately 25% (estimate)**; editing, other analysis categories, matching, planning and rendering remain substantial work. This pass stops at Milestone 7. Limitations include 12-sample temporal coverage, decoder/resizing differences, ordinary SDR only, inability to reliably identify untagged HDR, one local worker, polling budget overshoot, and forced-stop/process-escape limitations. No physical exposure or camera/LUT/temperature inference is claimed.

## Milestone 8: estimated reference cuts and pacing

Explicit **Analyze pacing** produces a separate persisted [pacing blueprint version 1](PACING_BLUEPRINT.schema.json), algorithm `scdet-consecutive-v1`, from retained media offline. The shared worker/containment, hash checks, atomic commit, explicit retry, recovery/quarantine and client polling are reused. Database version 4 adds pacing records without altering saved color JSON. Color and pacing remain independently usable; pacing failure never erases valid color. Transitions/captions/audio remain `not_analyzed`. Methods and limits are summarized in [README](../README.md#estimated-cuts-and-pacing) and [architecture](ARCHITECTURE.md#independent-estimated-pacing-component).

Real generated fixtures on **2026-10-01**, Windows/Python **3.12.14**, FFmpeg/FFprobe **9.0.2**: constant two-second gray yields **24 consecutive frames, zero cuts, one two-second shot**; seven-second black→white→black yields **84 frames, cuts at 1 and 3 seconds**, shot lengths **1/2/4 seconds**, mean **7/3 seconds**, median **2 seconds**, **120/7 cuts per minute**. Boundaries are checked within one source frame (1/12 second). A 640 × 360 fixture verifies 320 × 180 downscaling. A one-frame white flash inside black produces a false cut at one second and misses the return: evidence of detector limitations, not transition recognition. Threshold is explicitly 10; complete per-frame score metadata is required even when no cuts occur.

One browser check used a clearly labeled synthetic retained reference in isolated storage, with no TikTok request or project-creation fallback. Analyze displayed **2 cuts, 3 shots, 2.333-second mean, 2.000-second median and 17.14 cuts/minute**, plus the contiguous 0–1 / 1–3 / 3–7 second shot table. Refresh restored operation `63ef5e81-2bdc-42e4-a916-f7434333f163` and its **2026-10-01 11:20:03 UTC** analysis time. Synthetic media SHA-256: `0a1a5ca0398271933e28c242bcad4715275f7b23e90aec4f64c11639b5393726`. Both test servers were stopped and isolated fixtures removed afterward.

Focused tests cover missing/truncated/nonfinite detector output, sorted unique interior boundaries, explicit candidate overflow, failure/retry preserving color, schema-3 migration, restart/reuse, changed source hashes, stale/deleted publication rejection, shared-slot contention/deletion and pacing quarantine. These failure/lifecycle boundaries are mocked where appropriate; media detection above uses real FFmpeg. Existing lifecycle tests retain timeout/cancellation/shutdown/process-tree coverage. Full local gates ran once after final implementation: **180 backend tests**, Ruff lint/format, **34 frontend tests**, frontend lint/typecheck/production build and **20 spike tests** passed. Both published JSON schemas match their validated models. CI retains the complete Ubuntu suite with generated media and mocked TikTok boundaries.

Milestone 8 completion: **100%**, subject to architect acceptance. Overall project estimate remains the architect's **38% baseline**; re-estimation is left to the architect. Limits: ordinary SDR policy, threshold/downscale/tool dependence, flash/motion false positives and missed similar-looking cuts, high-frame-rate output-cap failures, one local worker and inherited containment/polling limitations. No additional analysis categories, editing, rendering, music recognition or footage matching were added. This pass stops after Milestone 8.

## Milestone 9: uploaded-footage color and reference comparison

**Milestone 9: 100% implemented and locally verified. Overall progress remains the architect's 43% baseline pending re-estimation.**

**Analyze my footage** independently analyzes the saved clip and persists a separate schema-1 color result with clip identity/hash and `encoded-rgb-midpoints-v1`. Additive database schema 5 preserves earlier projects and reference color/pacing results. The shared worker/containment, 120-second deadline, bounded output/staging, retry/recovery, deletion and stale-worker protection are reused. Footage remains capped at 100 MiB; references remain capped at 50 MiB. Missing/changed footage and algorithm changes invalidate its result without erasing reference results. Existing projects acquire analysis only through explicit action.

When both valid color results are ready, a compact table compares palettes, median encoded brightness, contrast spread, mean HSV saturation and RGB means. Differences are reference minus footage in percentage points, describe sampled pixels/scene content and are not exposure stops, white-balance corrections or a ready grade. Required actions replace the comparison when either result is unavailable. The shared SDR assumptions and warnings remain unchanged; completed displays are snapshots until refresh/reopen.

### Generated-media and browser evidence, 2026-10-01

Windows FFmpeg/FFprobe 9.0.2 and Python 3.12.14: identical generated inputs gave equal measurements (and zero UI arithmetic differences). Red-reference/green-footage fixtures gave RGB differences **+100 / −100 / 0 pp**, median encoded brightness **−50.26 pp**, and zero contrast/saturation differences. A genuine retained MP4 padded above 51 MiB decoded successfully through the footage path while the reference hash helper rejected its size. Focused integration checks cover analysis without reference media, explicit failure/retry preserving reference color, same-size hash mutation/missing-source invalidation, recovery, schema compatibility, stale/deleted commits and algorithm mismatch.

One browser workflow used isolated local fixtures (generated reference metadata/media, real FFmpeg/SQLite, no TikTok): footage analysis completed before reference color analysis, then reference analysis made the comparison appear. Refresh restored both saved results and the same table, displaying **−50.3 pp** brightness, **+100.0 pp** red and **−100.0 pp** green. Each result decoded **331,776 RGB bytes**, 12 midpoints over a one-second clip. Fixture servers/storage were removed after checking. No rendering, automatic grading, audio/caption analysis or multiple-clip work was added.

Final local gates: **185 backend tests**, Ruff lint/format, **37 frontend tests**, frontend lint/typecheck/production build and **20 spike tests** passed. The first backend gate exposed an old schema-4 assertion and minor lint/format issues; these were corrected and the full backend gate then passed. One pre-existing Starlette/httpx deprecation warning remains. Ubuntu CI runs the full foundation gates with generated fixtures and mocked TikTok boundaries.

## Milestone 10: editable saved color recipe

The **Color recipe** panel generates a server-side experimental suggestion from two valid color analyses, provides labeled brightness/contrast/saturation/strength sliders, save/unsaved feedback, local resets, explicit regeneration replacement and saved restoration. A separate versioned recipe retains suggested/selected values, source and analysis provenance, revisions and timestamps. Safe validation and revision conflicts prevent untrusted values or stale saves. Missing/changed sources, analysis identity/version changes and incompatible suggestions persist a stale state while preserving settings for inspection; explicit regeneration is required. Database schema 6 preserves all older project/analysis tables. Ordinary project database operations reuse the existing lock and storage handling; no worker or media decoding was added. Rendering, previews, white-balance inference, pacing edits, captions and music remain outside this milestone.

### Verification and browser evidence, 2026-10-01

Focused backend checks cover identical-measurement neutrality, positive/negative clamping, the strict 0.02 denominator boundary/fallback explanations, strength 0/0.5/1 interpolation, finite/range/type and untrusted-field rejection, revision conflicts, explicit replacement, additive migration, deletion, stale hashes/missing sources/analysis versions and sticky staleness. Generation/saving leaves valid measured blueprint JSON unchanged and is tested with subprocess execution forbidden. Frontend checks cover generate/edit/save/restoration, resets, replacement confirmation, conflicts preserving drafts, stale disabled controls, invalid responses and late navigation responses.

One browser workflow used explicitly labeled **stored synthetic analysis fixtures** (not new decoding evidence), real recipe API/SQLite and the local frontend. Generation saved revision 1 at 50% strength with brightness approximately +0.0692 and neutral contrast/saturation because both footage denominators were below 0.02. Keyboard adjustments selected **brightness −0.15**, contrast/saturation **1.00**, strength **100%**; unsaved feedback appeared, saving advanced to **revision 2**, and refresh restored the same settings and saved state. No TikTok request, decode, fake preview or render was performed. Isolated fixture servers/storage were cleaned afterward.

**Milestone 10: 100% implemented and locally verified; final gates recorded below. Overall progress remains the architect's 48% baseline pending re-estimation.**

Final Windows gates passed: **207 backend tests**, Ruff lint/format, **43 frontend tests**, frontend lint/typecheck/production build and **20 spike tests**. Two unused mock-argument lint warnings found during final verification were removed using a type-only mock signature, followed by focused lint/typecheck and recipe tests. One pre-existing Starlette/httpx deprecation warning remains. The two incremental implementation commits passed the complete Ubuntu foundation CI before the final documentation handoff commit.


## Milestone 11: color-only video render, playback and download

A saved, valid recipe now renders the entire retained user clip to a real H.264/yuv420p faststart MP4, with first-stream AAC when present. Typed server-owned specifications bind the saved revision, exact strength-interpolated settings, source/hash/analysis provenance and encoder settings. The existing shared worker owns processing/retry, process containment, deadlines, resource limits, deletion and recovery. Separate completed-output storage keeps the previous video until replacement succeeds; edits or incompatible renderer versions label outputs outdated. Measured analyses remain immutable. Native playback, seeking, MP4 download, saved status and refresh restoration use generated project/output-ID routes with framework Range support. No pacing edits, captions, reference music or fake preview was added. See [method, schema and limits](ARCHITECTURE.md#color-only-rendering).

### Real encoding and browser evidence, 2026-10-03

Windows FFmpeg/FFprobe **9.0.2**, Python **3.12.14** generated and rendered actual media. Lossless neutral grayscale fixtures preserved decoded RGB within an explicit **6/255 per-channel tolerance** after H.264/4:2:0 encoding. Selected brightness +0.20 at 50% strength produced effective +0.10 and an expected **25–33 encoded RGB-level** increase, ruling out a second strength application. Increased contrast widened decoded range; reduced saturation narrowed channel spread. Real portrait, 90° rotation, silent and two-second video/half-second audio fixtures verified square/even dimensions, orientation, complete 60-frame video and audio-presence/sample checks. Neutral tolerance applies to these synthetic fixtures, not arbitrary camera footage or chroma edges.

One isolated browser workflow used explicitly labeled generated reference metadata/media, real retained upload, real color sampling, SQLite and FFmpeg; **no TikTok request**. Saving brightness **+0.10** at **50%** strength produced recipe **revision 2**, effective brightness **+0.05**, contrast/saturation **1.00**. The eight-second source had only one second of audio. Native playback started with readyState 4, 512 × 320 pixels and no media error; native seeking reached **7.92 seconds**. The initial renderer output was then restored after a backend restart, correctly labeled outdated when v2 made matrix/audio timing policy explicit, and replaced through an explicit Render action in the same workflow. No additional analysis was requested. The final v2 MP4 restored after refresh, downloaded **739,743 bytes**, decoded **240 video frames / 48,000 audio samples**, and matched stored SHA-256 **731344ecc50a406f4c2ccc52bc716376c7af7eda105072af56bdf567debba42b**. The prior v1 observation remains historical evidence; v2 playback/download/refresh also succeeded. Browser tooling took unusually long to return one completed download operation; server rendering itself completed normally. Render staging was empty. Downloaded evidence is retained locally; isolated servers/storage are cleaned after verification.

### Integration and failure evidence

Tests seed typed stored analysis fixtures to isolate rendering from network/analysis work; the encoder and decoded-output checks above are real. Real HTTP tests verify 200 playback, 206 byte-range seeking, 416 unsatisfiable ranges, attachment bytes, output hashes, revision/outdated headers and rejection of replaced/deleted/altered IDs. Mocked encoder/containment/log/staging failures are distinct from real encoding evidence. Additional tests cover explicit retry, renderer-version compatibility, recipe edits while running, stale operation/source rejection, interrupted restart, a reduced output-size bound and replacement-cleanup failure preserving the previous file. The cleanup test found a transient ready-state race during rollback; the failure is now stored inside the restoring transaction before the project lock is released.

Bounds: **300 seconds overall**, output **100 MiB**, aggregate staging **120 MiB** polled every **100 ms**, and bounded capture. Polling is not a strict disk quota; cleanup/termination can exceed processing time. Ordinary SDR only; no HDR tone mapping, physical exposure or matching guarantee. CFR conversion may repeat/drop source frames; even-size rounding and lossy encoding affect appearance. A slow local file response holds the project lock. Forced termination, deliberate POSIX containment escape, external filesystem edits and multi-process deployment retain the inherited limitations.

**Milestone 11: 100% implemented and locally verified. Overall remains the architect's 53% baseline pending re-estimation.**

Final Windows gates passed: **222 backend tests**, Ruff lint/format, **46 frontend tests**, frontend lint/typecheck/production build and **20 spike tests**. One overlong SQL string found by final Ruff was split, followed by successful lint/format checks; the test/build gates were not unnecessarily repeated. The pre-existing Starlette/httpx deprecation warning remains. Both incremental implementation commits passed full Ubuntu foundation CI; exact final-commit CI is checked at handoff.


## Milestone 12: reference-paced cut plan and rendered cuts

Saved timing plans now turn validated reference shot lengths into editable chronological footage ranges, independently of immutable blueprints and color recipes. Generation defaults to the shorter source, trims the final target, floors total duration to 30 fps, rounds cumulative boundaries half up and merges sub-frame intervals explicitly. More than 60 segments fails. Unused source time is distributed between ranges (one range centered). Source starts are editable; ends/target lengths are derived and server-validated. Saved revisions restore, conflicts preserve drafts, reset changes the draft, regeneration explicitly replaces edits and changed sources/pacing mark plans stale without erasing settings. Recipe edits do not invalidate timing. SQLite migration 8 preserves previous data; [method/API/schema](ARCHITECTURE.md#reference-paced-cut-planning-and-rendering) documents the rules.

The existing worker now supports optional cut-plan revision alongside recipe revision. It streams selected 30 fps ranges in source order, normalizes output PTS, applies effective color once, trims/concatenates matching audio samples and pads missing portions with silence. Silent inputs remain silent. Whole-clip rendering remains available. Exact planned frame count and inherited stream/audio/hash verification precede publication. Source/pacing rechecks, stale-worker protection, deadlines, bounded capture/staging, containment, cleanup/quarantine, recovery and replacement rollback reuse the existing renderer. A bounded 16 KiB graph and at most 60 audio branches replace per-segment intermediate files.

### Fixture and browser evidence, 2026-10-04

Windows Python **3.12.14**, FFmpeg/FFprobe **9.0.2** used one identifiable four-second red/green/blue/yellow fixture, with 440/880/1320 Hz tones across the first three seconds and no final-second audio. Saving source ranges **[0,1), [2,3), [3,4)** yielded red/blue/yellow, skipped green, exactly **90 decoded frames / 3 seconds**, aligned 440/1320 Hz audio and near-zero final-section RMS. This is a real encode/decode test; stored timing/color measurements in that focused backend test are synthetic fixtures. Reusing the same fixture without audio also verified a centered one-second/30-frame cut remains silent. Existing renderer tests retain whole-clip and lifecycle coverage; a separate integration check rejects changed pacing before publication and reads older specifications without a plan.

One isolated browser workflow used the same generated footage, a local black/white/black reference with real detected boundaries **1 and 2 seconds**, real retained upload/color sampling and a neutral saved recipe. No TikTok request or product fixture fallback was added. Generate proposed starts **0, 1.5, 3**; adjusting the middle to **2** and saving produced plan **revision 2**. Rendering bound plan **2** and recipe **2**. Native playback started with readyState **4**, no media error and duration **3 seconds**; Download MP4 and refresh restored the same ranges/output. The download was **39,771 bytes**, decoded **90 video frames / 144,000 audio samples**, SHA-256 **e13aaee150979ace9faf319efb05d41fda42e7342e2ccb276734d34b6dc313cd**, matching stored metadata. Render staging was empty. Download/screenshot evidence is retained locally; owned servers and isolated storage are removed after verification.

Local verification: plan/storage checks **19 passed, 1 skipped** (the real-upload check needed FFmpeg on PATH in that early run); existing render checks **15 passed**, plus **4 new plan/cut integration tests passed** after correcting the removed FFmpeg 9 script option. Final frontend lint/typecheck/build and **50 tests passed**; backend Ruff lint/format and **20 spike tests passed**. Final verification found mixed local line endings in the migration and two stale explanatory UI sentences; these were corrected, followed by affected Ruff/format, frontend lint and **9 component tests**. The pre-existing Starlette/httpx deprecation warning remains. Full backend verification is delegated to final exact-commit Ubuntu Foundation CI as permitted; no repeated full local media suite was requested. Incremental backend/renderer/frontend commits passed full CI. Exact final-commit CI is verified at handoff.

Limitations: estimated detector timing and conservative frame rounding, no semantic selection, visible jumps only where source time is skipped, hard audio boundaries may click, lossy AAC/H.264 and CFR conversion, ordinary SDR only and inherited single-process/containment/polling-overshoot limitations. No transitions, captions, reference music, multi-clip workflow or new job framework.

Final CI caught one workspace test still expecting the previous retention sentence. Its expectation was updated to the corrected original-clip/separate-output wording, followed by targeted workspace verification. No upload or rendering behavior changed; the final correction commit's full CI is checked at handoff.

**Milestone 12: 100% implemented and verified, subject to architect acceptance. Overall remains the architect's 61% baseline pending re-estimation. This pass stops after Milestone 12.**

## Milestone 13: saved audio choices and reference-audio rendering

Independent audio schema 1 and SQLite migration 9 preserve projects, immutable analyses, recipes, cut plans and completed outputs. Revisioned original/reference/mix/mute choices restore after refresh. Strict finite volumes (0–100%) and in-video reference offsets are server-validated; reference identity/hash/retrieval operation are server-bound. Required streams must be ready. Source changes retain stale choices for inspection and explicit rebinding; conflicts preserve drafts. Original defaults to 100%; initially choosing Mix suggests 70/30. The Audio panel explains unavailable modes, shows save/unsaved states, and blocks rendering unsaved choices. Reference audio is labeled as a soundtrack potentially including speech/effects, with the existing concise reuse-rights notice.

The existing renderer and shared worker now bind audio choices/revision for both whole clips and cuts. Original follows footage ranges; reference follows the continuous output timeline, normalizes against the reference **video** start, preserves delayed audio, trims to output duration and pads shorter tracks with silence without looping/stretching. Mix explicitly applies gains at 48 kHz stereo, disables amix normalization/ending gain changes and uses a 0.95 limiter with latency compensation and automatic level normalization disabled. Mute omits audio. Older specifications mean original/revision zero; saved edits label the previous output outdated without removing playback. Reference audio is hash/provenance/availability checked before rendering and publication. Inherited deadlines, capture/staging limits, full-file decode validation, containment, deletion/stale-worker protection and rollback remain unchanged. [Schema, API and method](ARCHITECTURE.md#saved-audio-settings-and-rendering) record the policy and official FFmpeg references.

### Real fixture and browser evidence, 2026-10-04

Windows Python **3.12.14**, FFmpeg/FFprobe **9.0.2** used a four-second 440 Hz footage fixture and a three-second reference video starting at PTS 2 seconds, with sequential 880/1320 Hz tones starting 0.25 seconds later on its normalized timeline. Real renders verify replacement, offset, retained delayed start, continuous reference across selected footage ranges **[0,1), [2,3), [3,4)**, silence padding with complete video, 70/30 spectral-amplitude ratio and unchanged original gain after reference ends. A loud full-gain mix activates limiting and decoded **stereo-channel** peaks stay below full scale; a mono downmix can amplify peaks and is not the limiter's output layout. Mute has zero audio samples/no stream. A separate publication test changes audio availability after encoding and rejects publication, preserving stale settings and removing safe staging. Settings tests cover finite/range validation, unavailable streams, offsets, revisions, explicit stale-source rebinding, migration and unchanged analyses. Existing lifecycle/serving tests are reused.

One isolated browser workflow used a real retained upload and local color sampling, with explicitly synthetic reference metadata/media and **no TikTok request**. Selecting Reference audio, offset **0.5 seconds**, and Save produced audio **revision 1**. Rendering used recipe **2** and audio **1**. Native playback reached readyState **4**, currentTime **0.309 seconds**, duration **4 seconds**, paused=false and no media error. Download and refresh restored the same choices/output. The MP4 is **37,164 bytes**, **120 decoded video frames / 192,000 audio samples**, SHA-256 **a43f3d2b70ef47a6667a91c6a66dd401483a1a88efc0fdb27fde8bd0c8aad144**, matching the saved record. Decoded amplitudes at 880/1320 Hz were **0.798 / 0.790**; original 440 Hz leakage was **0.000067**, and the sampled padded tail was exactly zero. Render staging was empty. Download/screenshot evidence remains local; isolated servers/storage are cleaned after verification.

Focused Windows settings/render compatibility checks: **29 passed**, followed by **2 affected audio-render tests passed** after adding publication revalidation and active limiting. Backend Ruff lint/format and **20 spike tests** passed. Frontend targeted audio/recipe/render checks: **14 passed**; lint/typecheck/production build passed. The attempted full frontend run exposed duplicate sibling React keys; CI reproduced workspace/component remount loops. Distinct plan/audio keys fixed it, and **15 affected parent-component tests passed**. The full local test run was stopped; affected checks only were rerun. Ubuntu CI for the checked integration correction passed **239 backend / 54 frontend / 20 spike tests**, all lint/typecheck/build gates. Exact documentation-final commit CI is verified at handoff. The pre-existing Starlette/httpx deprecation warning remains.

Limitations: AAC/48 kHz stereo conversion can alter waveforms, hard original-audio cuts can click, and limiting intentionally reduces loud peaks; this is not loudness mastering or isolated music. No beat analysis, source separation, music identification, audio upload or captions. Inherited single-process, ordinary-SDR, external-file-change, forced-stop/containment-escape and polled-budget overshoot limitations remain. Reuse rights remain unresolved; existing live retrieval evidence is preserved.

**Milestone 13: 100% implemented and verified, subject to architect acceptance. Overall remains the architect's 67% baseline pending re-estimation. This pass stops after Milestone 13.**

## Milestone 14: editable captions and captioned export

Caption schema 1 / SQLite migration 10 preserve all projects and analyses. One disabled-by-default manual/imported track saves cues/style/provenance/revision and server-owned footage/hash/output-timeline binding. Ordered half-open cues are finite, nonempty, bounded to 200 cues / 200 characters / two explicit lines, and revalidated inside output duration. Raw UTF-8 SRT import is capped at 128 KiB, returns a preview without storage, and requires explicit draft replacement followed by Save. Revision conflicts retain drafts. Whole/cuts rebinding requires confirmation; changed plan/source makes the track stale without shifting/truncating cues. Color/audio edits remain independent. The compact editor and saved render controls restore after refresh and block unsaved/mismatched captions.

The existing render worker burns bounded server-generated ASS with bundled licensed DejaVu Sans 2.37 after cuts/scaling/color, preserving saved audio timing. Exact caption revision/style/cues are snapshotted; old specifications default disabled. Literal braces/backslashes/markup are not interpreted as commands, and server paths are escaped through both filter parser layers. Missing libass gives a useful failure; disabled export remains valid. Edits preserve outdated output playback/download. [Method, limits and schema](ARCHITECTURE.md#saved-captions-and-burned-in-export) record frame-level timing and glyph limitations.

### Real fixture and browser evidence, 2026-10-05 (Dubai; 2026-10-04 UTC)

Windows Python **3.12.14**, FFmpeg/FFprobe **9.0.2**: one generated four-second 480×270/30 fps gray/440 Hz fixture renders selected footage ranges **[0,1), [2,3), [3,4)** with a dark brightness grade. English **[0.5,1)**, Arabic **[1.2,1.7)** and literal `{\b1}literal \N <i>` **[2,2.6)** appear at sampled in-interval frames; frames at 0, 1, 1.7 and 2.6 seconds contain no text. Caption pixels remain white after grading. The three-second cut export decodes **90 frames / 144,000 audio samples** on Windows, with unchanged 440 Hz levels across ranges; Ubuntu FFmpeg **6.1.1/libass 0.17.1** leaves **144,384 samples** from normal AAC tail padding, so the assertion permits one codec frame (1,024 samples) while retaining duration/tone checks. Tests also use a staging path containing apostrophe/brackets/comma/semicolon.

One isolated browser workflow used a real retained upload, local reference fixture/color sampling and **no TikTok request**. Add/edit three cues, enable white/large/center, and Save produced caption **revision 1**; whole rendering used recipe **2**, original audio **0** and captions **1**. Native playback reached readyState **4**, paused=false without error, and reached the full **4-second** end. Download and refresh restored the same text/style/revision/output. Actual MP4: **70,065 bytes**, **120 decoded frames / 192,000 audio samples**, SHA-256 **383fa4f13184632c98b2639962cca87e45c4d4a3addf28379faf374f7efdda06**, matching saved metadata. Extracted English, correctly shaped Arabic and literal formatting-like frames were visually inspected, alongside a blank outside-cue frame. Render staging was empty. Local download/frame/browser screenshots remain available; isolated servers/storage are removed after verification.

Focused Windows checks: **11 caption API/parser tests**, **21 render/cut/audio compatibility checks**, then the **2 affected caption render tests** after the cross-version AAC assertion correction; frontend **21 affected checks** initially found one cut-plan callback expectation requiring its new duration field, then **9 affected cut-plan/workspace tests** and **9 caption/render tests** passed. Frontend lint/typecheck/production build and backend Ruff lint/format passed. Integration commit CI passed the full **252 backend / 58 frontend / 20 spike tests** plus all lint/typecheck/build gates. Exact documentation-final commit CI is checked at handoff. The existing Starlette/httpx deprecation warning remains. No repeated full local media suite or live retrieval was used.

Limitations: manual/SRT only, strict comma-millisecond SRT syntax, unsupported glyph fallback, font auto-wrap and 30 fps timing granularity; captions are burned pixels, not a switchable subtitle stream. Very short cues can fall between frames. AAC padding/lossy encoding and inherited single-process, SDR, containment and polled-budget overshoot limits remain. No transcription, OCR, animated highlighting or transition effects. Existing retrieval evidence is unchanged.

**Milestone 14: 100% implemented and verified, subject to architect acceptance. Overall remains the architect's 71% baseline pending re-estimation. This pass stops after Milestone 14.**

## Milestone 15: local automatic captions with review

Optional pinned faster-whisper multilingual base now transcribes a completed render's audio locally (CPU/int8, two threads, VAD, word timestamps; Auto/English/Arabic). Explicit setup downloads the immutable model revision separately into ignored storage. Ordinary inference is local-only. The existing expensive worker, containment, deadline, quarantine/recovery, deletion and stale-worker checks own extraction and inference. SQLite migration 11 stores a separate versioned proposal; saved captions are untouched until reviewed, applied as an unsaved editor draft and explicitly saved. Existing caption style is retained, replacement is confirmed, and edited automatic text keeps its provenance. Footage/plan/audio changes require regeneration; color/style edits and a changed output hash alone do not invalidate the proposal. Setup, API, limits, word splitting and compatibility are documented in [the method](ARCHITECTURE.md#local-automatic-caption-proposals) and README.

### Real local and browser evidence, 2026-10-05

Exactly one real model invocation used a 6.8-second completed H.264/AAC output from a 6.8278-second, 480×270 gray fixture with Windows System.Speech synthetic speech: **“Welcome to ReFrame. Please review these captions before exporting your video.”** Stored color measurements were typed gray fixtures, not a new color-analysis demonstration. No TikTok request occurred. Python **3.12.14**, FFmpeg **9.0.2**, faster-whisper **1.2.1**, CTranslate2 **4.8.2**, ONNX Runtime **1.30.0**, PyAV **19.0.1** and model revision **ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66** were used. Requested English; detected **en**. The processing operation took **12.683 seconds**, including extraction, model loading, inference, validation and publication:

| Interval (seconds) | Actual unedited proposal |
| --- | --- |
| [0, 1.5) | Welcome to Reframe. |
| [1.98, 5.9) | Please review these captions before exporting your video. |

The browser flow generated → reviewed/edited “Reframe” to “ReFrame” → applied an unsaved draft → saved caption revision **1** → rendered → played → refreshed. Native playback reported readyState **4**, paused=false, duration **6.8**, no media error. Refresh restored the edited saved captions and captioned output while the original generated proposal remained separate and **not stale** after the new MP4 hash. The real export is **107,115 bytes**, **204 decoded video frames**, **326,400 decoded audio samples**, SHA-256 **e92ea7d64e639b967685f21d18ad7d7168e2ba9944457739ff0ce2d91a714499**. An extracted 0.75-second frame visibly contains “Welcome to ReFrame.” Local screenshot/JSON/output evidence is retained outside synced sources; owned verification servers and temporary project storage are removed after the check.

The first browser start failed before extraction/inference because the adapter referenced a nonexistent process-control context helper. This exposed a gap in mocked orchestration coverage. It was corrected to the existing thread-local cancellation control, with focused runner-boundary checks for extraction/inference and preserved unsafe-containment failures. The successful retry was the only real inference; no prompt/model tuning or repeated smoke run was used. Final validation also uses the actual completed output duration for model timestamps and retains its FFmpeg version.

Mocked tests separately cover finite/ordered word validation, splitting, empty speech, cue bounds, missing-model/no-download behavior, cancellation/containment propagation, proposals/retry/recovery, revision/replacement protection, changed footage/audio/plan, color-only reuse and editor apply/save/refresh/style preservation. Final affected backend checks: **17 passed**, Ruff lint/format passed. Earlier caption integration checks: **23 passed**; inherited shared-worker checks were exercised. Frontend focused review/editor checks: **8 passed**, lint/typecheck/production build passed. Full backend, frontend and spike suites are delegated to final exact-commit Foundation CI; model downloads and real inference are excluded. The pre-existing Starlette/httpx deprecation warning remains.

Final integration review also found that stale automatic captions needed a disable/save recovery path before rendering new audio or cuts. This now retains original text/timing/provenance without rebinding, permits a new uncaptioned render, and rejects re-enabling until regeneration. Whole/cut recovery checks and existing caption tests: **17 passed**; affected frontend checks: **8 passed** plus typecheck. Ruff lint/format passed after splitting one long error message.

Limits: 120-second input, 300-second processing, 3,840,000-byte mono PCM, 512 KiB inference JSON, 8 MiB staging polled every 100 ms (possible overshoot, not a quota), 200 cues and existing text bounds. Setup requires network access; normal inference does not. Speech/music, accents and silence can yield missed or invented words; VAD is not a correctness guarantee. English real inference was exercised; Arabic/Auto real inference was not rerun. Inherited single-process, externally altered cache/files, forced termination and deliberate POSIX group-escape limitations remain. No OCR, diarization, translation or animated captions.

**Milestone 15: 100% implemented and verified, subject to architect acceptance. Overall remains the architect's 75% baseline pending re-estimation. This pass stops after Milestone 15.**

### Milestone 15 correction: delayed-audio transcription timing, 2026-10-05

Raw PCM extraction previously discarded the rendered audio's initial delay. The focused Windows FFmpeg **9.0.2** AAC fixture reproduced a **0.936-second** intended tone appearing at **0.020 seconds** in old PCM. Timestamp copying, validated video-origin subtraction and timestamp-aware 16 kHz resampling now place onset at **0.930 seconds**, with initial silence RMS below one signed-PCM unit. Regression tolerance is **2 × 1024/48000 + 0.010 = 0.052667 seconds** (two AAC packets plus one 10 ms measurement window); this fixture's encoded audio stream starts at **0.915 seconds**, reflecting AAC priming. The zero-offset fixture remains at **0.000 seconds** with **2.100 seconds** PCM; a video beginning 0.5 seconds after audio trims PCM to **1.600 seconds**. A shifted video origin of 2 seconds retains the same **0.930-second** relative onset. Interior PCM RMS is **0.000** for both **500 ms and 50 ms** timestamp-gap fixtures. Delayed PCM stops at the three-second output cap.

Tests use actual generated MP4 encoding/probing/extraction and mock **only inference**, checking that the typed proposal preserves the modeled output-time cue intervals and bindings. Missing/nonfinite/malformed video origins fail before inference. Existing mono format, PCM size limit, shared deadline, staging/capture limits and containment remain. No model download, Whisper run, browser walkthrough or TikTok request was performed. Previously saved proposals/captions are not silently shifted; explicitly regenerate affected proposals and review/save their captions. Full verification is delegated to final exact-commit CI, with affected tests and Ruff checked locally.

**Timing correction complete, subject to acceptance. Overall remains 75%; no next milestone started.**


## Milestone 16: saved output framing — 2026-10-05

Users can save Original/Portrait/Square/Landscape output, choose Fit or Fill, position a Fill crop on available axes, reset the draft explicitly and export the saved framing. Settings and output restore after refresh. Revision conflicts retain the draft; saved changes mark earlier output outdated without removing playback. SQLite migration 12 preserves previous records and defaults them to Original. Renderer v6 applies framing to whole/cut outputs and adds captions on the final canvas. No color, pacing, audio, plan or caption/transcription timing binding changes from framing alone.

Windows FFmpeg **9.0.2** checks used one generated **640 × 360, 3-second** clip with red/blue side edges, yellow/cyan top/bottom edges and a 440 Hz tone. Real Portrait Fit exported **720 × 1280 / 90 frames**, decoded black bars and preserved both side edges. Square Fill at horizontal 0 and 1 selected opposite edges. The right-edge Fill cut export used ranges **[0, 0.5) and [2, 2.5)**: **720 × 720 / 1 second / 30 frames**, with **48,000 decoded audio samples** and caption pixel changes during [0.2, 0.8), absent before/after. The same fixture with **SAR 2:1 and 90° rotation** was measured as **360 × 1280 display shape** and correctly padded into a square. Rotation metadata creation uses the installed version's supported option; CI exercises its older FFmpeg equivalent.

One production-build browser workflow used isolated project storage and explicitly seeded synthetic color measurements/retained-reference metadata. It changed to **Square Fill**, adjusted horizontal crop to **100%**, saved revision **1**, rendered, played, downloaded and refreshed. Refresh restored the same settings and output. Playback reported **720 × 720**, **3 seconds**, readyState **4**, paused=false and no media error. The downloaded MP4 matched the recorded SHA-256: **d229232efafced5661ef4f098683718c1bdc7e468e5b4baa033dbba83fbf4f02**; **59,709 bytes**, **90 decoded frames**, **144,000 decoded audio samples**. An inspected 0.5-second frame contains English/Arabic captions on the final bottom canvas and the selected blue edge. Screenshot, MP4/frame and JSON evidence are retained outside synced sources. Owned servers and disposable fixture storage are removed after verification. No TikTok request, model download or transcription inference was performed.

Focused checks: **14 framing settings/geometry tests and 4 real-render/integration tests passed**; **19 inherited render/audio/caption checks passed** in the development integration run. The caption pixel assertion was corrected to measure actual decoded differences at reduced resolution, rather than expecting bright white pixels after downsampling. Migration compatibility selection: **3 passed, 1 skipped** before FFmpeg was added to that command's PATH. Frontend framing/render/recipe checks: **16 passed**, lint/typecheck/production build passed. Backend Ruff lint/format passed. Final exact-commit Foundation CI runs the full backend, frontend and spike suites.

Limits: fixed formats can upscale; Fill removes edges; even-pixel geometry approximates aspect slightly. There is no live crop preview, subject tracking, image mode or new codec. Extreme intermediate dimensions above 8192 fail explicitly. Existing SDR, subtitle glyph, single-process, process-group escape and forced-backend-termination limits remain. Browser workflow covered Square Fill/whole output; Portrait Fit, cut/caption framing and rotated/anamorphic input were verified by real generated-media tests, not separate browser walks.

**Milestone 16: 100% implemented and verified, subject to architect acceptance. Overall remains the supplied 79% baseline pending architect reassessment. Stop after Milestone 16.**


## Milestone 17: guided editing workspace — 2026-10-05

Five persistent sections organize Reference, Footage, Style & cuts, Audio & captions and Export. Mounted panels preserve unsaved drafts and existing polling on section switches; project changes reset the workspace. State-based next actions navigate only, and active jobs remain visible with links to their section. Optional cuts/captions/proposals do not block whole-clip output. Export shows saved recipe/strength, audio, captions, mode and framing; shared render blockers link to repairs. Known changed revisions explain outdated output, which remains playable/downloadable. Measurements and reference metadata are expandable; optional pacing/cut statuses and errors stay visible. Recipe and output precede supporting panels. No backend/media/schema change.

Focused frontend checks passed: navigation/draft retention, optional whole-clip eligibility, linked blocker focus and project draft/status reset, plus affected existing component checks (**26 tests** in the integration run; audio/caption/framing/render selection **17 passed** during development; optional-panel integration **12 passed**, followed by **4 comparison tests** including the visible-error regression). Frontend lint, typecheck and production build passed. Final CI runs the full foundation suite; unrelated backend/media tests were not rerun locally.

One isolated production-build browser workflow reused the M16 local MP4 with explicitly seeded synthetic stored analyses. Brightness draft **+0.02** survived Footage/back navigation, saved recipe **revision 3 / strength 100%**, and Export reflected saved Original **720 × 720**, original audio and captions revision 1. Real render: **3 seconds / 90 decoded frames / 144,000 decoded audio samples / 59,622 bytes**, SHA-256 **2e54c16cf926fac66da41906736a03f40abca93554c9cf43b8c530bb08d12813**. Native playback reported readyState 4, paused=false and no media error. Refresh on the final build restored the same settings/output. At a **360 px** viewport, document width **345 px** showed no page overflow. MP4, JSON and desktop/narrow screenshots remain outside synced sources; disposable fixture storage/owned servers are removed. No TikTok request, model download or transcription inference.

Limits: drafts and active-section choice remain in browser memory until saved; refresh returns to Reference. Disclosures and tables provide compact access rather than a timeline editor. Existing local-only, media, rendering and caption limitations remain. The browser exercised whole-clip export; inherited cut-mode behavior is covered by existing frontend and final CI tests.

**Milestone 17: 100% implemented and verified, subject to architect acceptance. Overall remains the supplied 82% baseline pending architect reassessment. Stop after Milestone 17.**

## Milestone 18: before/after frame previews — 2026-10-05

Explicit **Update preview** in Style & cuts shows Original/Edited from one retained footage frame, with source seconds and saved recipe/framing revisions. Export links to the panel. Saved-setting changes mark existing images outdated; replacement/failure retains them, and section switches preserve them without decoding again. Unsaved edits are excluded with links to save. Midpoint/EOF selection, accessible descriptions, narrow-screen stacking and explicit retry are implemented. Preview uses shared renderer geometry/SDR/color helpers and existing worker/process containment; no settings, analysis, output or timeline records change. See the architecture for response and execution bounds.

Windows Python **3.12.14 / FFmpeg 9.0.2** generated-media checks passed: **5 preview tests**, plus **4 inherited real-framing tests** during helper integration. The 640 × 360, 3-second edge-color fixture changes its center at 1.5 seconds; both preview branches select the same moment. Neutral PNG decoded pixels match exactly; source decode differs by at most 3 encoded RGB units. Brightness +0.10 increases mean decoded RGB by more than 15 units. Portrait Fit produces **540 × 960** with black padding and retained edges; Square Fill **720 × 720** selects left/right edges as positioned. EOF selects **2.966667 seconds**, not exact 3.000. Revision/timestamp conflicts, active-worker contention, timeout cleanup, unsafe-containment quarantine and changed-source rejection are covered without altering saved blueprints. Frontend affected checks: **28 tests** across preview/recipe/workspace/render files passed after correcting two ambiguous test selectors; lint/typecheck/production build passed. Full backend/frontend/spike checks run in exact-final-commit Foundation CI.

One isolated production-build browser walkthrough reused an earlier generated 640 × 360 edge-color fixture with explicitly synthetic stored color analyses/reference metadata: source **2.000 seconds** → preview → save brightness **+0.10 / strength 100%**, recipe **revision 3**, Square Fill/right crop **100%**, framing **revision 1** → outdated → update → Footage/back. Actual returned Original is **640 × 360 / 1,816 PNG bytes**, Edited **720 × 720 / 3,799 PNG bytes**; the edited image visibly removes the left red edge and brightens the image. DOM image bytes/descriptions remained identical across section switches. At **360 px** the two images stack and document width is **345 px**, with no page overflow. PNGs, screenshot and JSON evidence are retained outside synced sources; owned servers/disposable storage are removed. No TikTok request, model download or transcription inference.

Limits: transient previews reset on refresh; stills do not review motion, cuts, audio, captions or H.264 encoding artifacts. Large timing/image/staging results fail explicitly. Pixel rounding and existing SDR/containment/single-process limits remain. Browser verification covered saved Square Fill; Portrait Fit, neutral/same-moment/EOF and source-change checks used local real-media tests.

**Milestone 18: 100% implemented and verified, subject to architect acceptance. Overall video-MVP remains the supplied 85% baseline pending architect reassessment. Stop after Milestone 18.**


## Milestone 19: reference-guided caption styling and custom fonts — 2026-10-05

Final local fallback after GitHub queued then cancelled backend/frontend jobs: **317 backend tests passed**, Ruff lint and format checks passed; the frontend full run passed **82 of 83**, then the corrected inherited transcription color/style assertion passed in its **4-test affected file**. Frontend lint/typecheck/build and **20 spike tests** passed. No real inference or network media access occurred. The assertion now checks the RGB color control and additive saved-style defaults; four migration-test line endings were normalized for the Windows format gate. Final-commit CI is still required and reported separately at handoff.

Audio & captions now supports explicit retained-reference frame inspection, one validated project-owned static font, saved appearance controls and a real saved-cue preview beside the reference. Whole/cut MP4s use the same font/style after color and framing. Fonts, caption settings and outputs restore after refresh; atomic replacement preserves usable assets and retained MP4s. Appearance edits preserve manual/automatic text, timing, provenance and audio/cut bindings. Backward-compatible defaults retain the bundled font and earlier style. Matching remains manual; **Reference appearance not automatically verified**. See the architecture and updated caption schema for bounds.

Focused Windows checks (Python **3.12.14**, FFmpeg **9.0.2**, FontTools **4.66.1**): **11 font/style tests**, **2 real custom-font render/preview tests**, **2 inherited real default-caption renders**, **5 inherited M18 preview tests** during helper integration, and **1 affected mocked-transcription provenance test**. Real custom-font PNG/export frames differ by mean RGB less than **3/255**; yellow subtitle pixels are explicitly verified, with English/Arabic/literal formatting-like text. Whole export has **120 frames / 192,000 audio samples**; a cut-plan cue maps output **1.433333s** to source **2.433333s**, displaying the correct blue range, and its custom-font preview agrees with the real cut export. Storage/restart/deletion, invalid replacement, unavailable glyphs, default appearance, stale revisions and retained output are covered. Frontend affected tests: **17 existing integration checks**, **5 caption-editor checks**, **5 font/comparison/integration checks**; lint, typecheck and production build pass. Browser-discovered duplicate sibling keys and cancelled initial reference-status loading were corrected and covered by the integrated component regression. Full suites run in final-commit CI; no repeated full local suite.

One isolated production-build browser workflow used the same four-second generated green/blue fixture with baked reference text, 440 Hz audio and explicitly synthetic stored analyses. Inspected reference **2.500s**, uploaded the licensed bundled **DejaVu Sans Book** as the sole custom static TTF (same original hash as the default, distinct saved UUID and internal selection name), selected large **7%** text, center placement, left alignment and **12%** horizontal anchor; saved caption **revision 2** without changing the **0.2–1.8s** English/Arabic cue. Actual caption preview selected output/source **1.000s**, recipe **2**, framing **0**. Browser-rendered MP4: **480 × 270 / 4.000s / 120 decoded frames / 192,000 decoded audio samples / 71,162 bytes**, SHA-256 `aaa523e2b5ad36363affd52d5f618f790c0fff8d38d16ed2aa551cf581482ab4`. Native playback showed readyState **4**, paused=false and no error. Refresh restored the saved font/style/cue and identical playable/downloadable output. Screenshot, MP4, fixture and JSON evidence are retained outside synced sources; disposable storage and owned servers are removed after verification. No TikTok requests, model downloads or inference.

Limitations: local TTF was exercised; CFF/OTF support is implemented but not exercised with a separate real OTF fixture. Structural/cmap validation does not prove correct glyph appearance, shaping or exact reference matching. Variable/color/collection fonts and automatic identification/animation matching remain unsupported. Static bold/italic synthesis, wrapping and system fallback for the default can vary; review preview/export. Preview stills are transient, bounded and downscaled, not encoded-video quality or motion checks. Browser covered whole export; real generated-media checks covered custom-font cuts.

**Milestone 19: 100% implemented and verified, subject to architect acceptance. Expanded video-scope baseline remains 78%, pending architect reassessment. Image mode: 0%. Stop after Milestone 19.**

## Milestone 20: assisted reference-caption font matching

Users can inspect a retained reference frame, select a rectangle by pointer/keyboard/numeric controls, confirm exact visible text, compare a small local font library, explicitly choose a candidate and Save captions. Region/text/review, selected face/hash and actual export restore after refresh. Styling changes preserve words/times/manual or automatic provenance/audio/cut bindings and keep the previous MP4 until replacement succeeds. No OCR, inference, scanning, animation matching or TikTok requests. Sources/license files: bundled DejaVu Sans Book; pinned Google Fonts Amiri Regular/Bold and Anton Regular under SIL OFL 1.1. See the architecture's method/bounds and asset README.

Focused Windows verification (Python **3.12.14**, FFmpeg **9.0.2**, FontTools **4.66.1**): curated face/hash and Arabic cmap checks; 11 inherited asset checks; three matching tests with real generated media/preview/export, plus the affected mocked-transcription preservation test. Clean known-Anton fixture ranks **80.119**, versus Amiri Bold **42.094**, Amiri Regular **40.653**, DejaVu Sans Book **37.760**. Compressed CRF 28 / outlined sample remains usable: Anton **78.769**, other faces **39.551 / 38.194 / 36.684**. Empty/flat/solid crops fail honestly; failed replacement retains saved selection, stale hashes/tokens/revisions reject review, and comparison leaves the custom font unchanged. Actual selected-font preview agrees with the real export within mean RGB **3/255**. Existing lifecycle/timeline tests are reused. Frontend: **20 affected checks** including three new matching checks, hook lint, typecheck and production build passed; after the conflict-state fix, the three affected matching checks and lint passed again. Full suites run in CI, not repeatedly locally.

One isolated production-build browser workflow on **2026-10-06** used generated known-font video and synthetic stored color analyses: inspect **1.000s**, pointer/keyboard region selection, numeric rectangle **10% / 30% / 80% / 40%**, exact text **REFRAME Caption**, rank, choose Anton Regular, Save caption **revision 2**, actual preview at output/source **0.633333s**, export/play/download/refresh. The unchanged cue is **0.2–1.1s**, manual provenance; recipe **2**, audio **0**, framing **0**. The restored selection is **revision 1** and the same hash-bound face/output remains available. MP4: **640 × 360 / 1.266667s / 38 decoded frames / 4,829 bytes**, SHA-256 `0abd4ccfd28e0b2bed9e49add2e36c3894dcc813c0888090d7aec8b84a09f781`; silent fixture remains silent. Playback readyState **4**, paused=false, no error. Decoded before/during frames show the newly added bottom caption absent before its cue and present during it; the baked reference text remains in the source. Screenshots, MP4, fixture and JSON measurements remain outside synced sources; disposable storage and owned servers are removed after verification.

Intermediate exact-commit CI at `2036573264afb943acf6f5c4b1838c295f8af729` passed frontend, backend and spike. M19's frontend/backend also passed, but its spike job and one isolated retry were cancelled before executing steps; no code/test failure was observed there. Final-commit CI and freshly fetched SHA equality are reported in the handoff.

Limitations: these scores describe glyph-mask similarity, not exact identity or a benchmark over arbitrary references. High-contrast clean and compressed/outlined Latin fixtures were exercised; Arabic coverage is validated by cmap, not a new Arabic matching benchmark. Complex backgrounds, perspective and unavailable fonts remain weak cases. Candidate images are transient, no motion/animation matching; CFF/OTF remains supported but was not newly exercised. Browser covered whole-clip export; inherited cut/render tests cover unchanged timeline plumbing. **Milestone 20: 100% implemented and verified, subject to architect acceptance. Video baseline remains 78%, pending architect reassessment. Image mode: 0%. Stop after Milestone 20.**


## Milestone 21: reference-caption appearance suggestions

Users explicitly estimate static size, full-canvas position, fill and distinguishable outline from the saved M20 selection/reviewed font. Real libass reconstruction uses confirmed reference text beside the full reference on labeled neutral gray. Selective Apply updates only the caption draft; Save persists through existing revision behavior. User words/times/font/manual or automatic provenance/audio/cut bindings remain intact. Outline measured/no outline/unestimated states are distinct; unsupported controls remain manual. Values restore after refresh; images remain transient. No OCR, animation matching, new model/dependency or TikTok request. See the architecture for method, guards and bounds.

Focused Windows checks: Python **3.12.14**, FFmpeg **9.0.2**, FontTools **4.66.1**. Two new real generated-media/API tests plus three inherited M20 checks during mask integration; Ruff lint/format passed. Frontend **16 affected tests**, targeted ESLint, typecheck and production build passed. Real 640 × 360 known Anton fixture: requested size **7%**, recovered **6.674%** (error **0.326 percentage points**, tolerance <0.5); anchors **0.36/0.64**, recovered **0.36016/0.64167** (errors **0.10/0.60 pixels**, tolerance <4). Fill Euclidean RGB distance **10.34** clean and **14.90** CRF 28 compressed (tolerance <20). Outline requested **0.6%**, recovered **0.556%** (error **0.044 points**, tolerance <0.35); outline RGB distance **16.49** clean / **18.0** compressed (tolerance <25). Clean unoutlined is none_detected; variable background retains useful fill/geometry but marks outline not_estimated. Tonal gradient and unusable crop fail honestly; prior results remain. Revision/source/font staleness, partial apply and caption preservation are covered.

One isolated production-build browser workflow **2026-10-06** used generated retained media and synthetic stored color measurements: saved region/font → suggest → real neutral reconstruction → deselect outline color → apply → Save captions **revision 2** → actual cue preview **0.633333s** → export/play/download → refresh. Confirmed reference text remains **REFRAME Caption**; user text remains **My own caption**, **0.2–1.1s**, manual provenance. Saved manual outline color **#000000** survives selective Apply. Suggestion **revision 1** restores; no automatic reconstruction on refresh. Actual MP4 **640 × 360 / 1.266667s / 38 decoded frames / 5,484 bytes**, SHA-256 `b36ec71c31a9eda0756667547d3bad7eb7f0c0e5b8cd42cab7a2e2e48c6ef158`; silent fixture stays silent. Playback readyState 4, paused=false. Decoded before/during frames show the newly authored caption appearing during its interval; this fixture's source also contains baked reference text, so its export is not used as overlap-based matching proof. The separate neutral reconstruction is the appearance comparison. Evidence stays outside synced sources; disposable servers/storage are removed after verification.

Intermediate commits passed all three CI jobs. Final exact-commit CI and fresh SHA equality are reported at handoff. Limitations: ordinary separable static fill and uniform outline rings only; no guarantee for arbitrary backgrounds/effects/fonts. Latin clean/compressed fixtures were exercised, not a new Arabic matching benchmark or separate OTF fixture. Manual nonzero shadow requires adjustment before fitting. Browser covers whole export; inherited cut/timeline/render lifecycle checks cover unchanged plumbing. **Milestone 21: 100% implemented and verified, subject to architect acceptance. Video baseline: 83%, pending architect reassessment. Image mode: 0%. Stop after Milestone 21.**


## Milestone 22: responsive editor and touch usability

The real editor now uses compact native phone navigation with visible current section/status, preserves mounted drafts/polling/results, stacks comparisons, wraps metadata/labels/errors/filenames, and enlarges primary targets. Region drawing gains touch-capable move/resize handles plus keyboard/numeric alternatives, pointer ownership, cancellation rollback, image-resize safeguards and bounded edge coordinates. Decimal inputs, visible focus, automatic caption text direction and relevant form-error associations are retained/improved. Backend, accepted formats, limits and loopback/CORS settings are unchanged.

Focused local frontend gates: **23 affected tests** across five files, full frontend lint, typecheck and production build passed. Three new regressions cover compact navigation retaining a real unsaved recipe with heading focus, touch coordinates/cancellation/secondary pointers/corner bounds, and move/resize/size-change rollback. Existing project-reset and caption/appearance integration checks are reused. No local media-analysis suite, TikTok request, model inference/download, font download or new full-video export. Intermediate commits passed all CI jobs; exact-final-commit CI is reported at handoff.

One production-build browser session on **2026-10-06** used isolated stored fixtures and the existing M21 MP4. Viewports: **360 × 740, 390 × 740, 768 × 900, 1440 × 900**. Page scroll width equaled document client width at each (**345, 375, 753, 1425 px**, excluding the desktop scrollbar): no page-level horizontal overflow. Phone navigation is nonsticky and about **98 px** high; visible primary buttons are at least **44 px** tall. Reference/saved-caption images stack at **320.8 px** on the small phone and use **322.3 px** columns on the tablet. Section heading focus remains below the larger-screen navigation.

Workflow: phone navigate → Arabic/Latin caption draft → switch away/back → inspect existing selection → move with keyboard/pointer, restore through numeric inputs → selectively apply saved suggestions → save → actual caption preview → play/download prior output → refresh. Draft **مرحباً بالعالم — ReFrame caption** survives switches and refresh after Save; **0.2–1.1s** timing remains. Anton reports its unsupported Arabic glyphs explicitly; choosing existing Amiri Regular saves/previews correctly. Saved caption revision **2** makes the old revision-1 MP4 outdated but still playable/downloadable (readyState **4**, paused=false). Saved selection/suggestion values restore; the changed font clearly prevents applying the former Anton-bound suggestion. A **160+ character** selected local font filename wraps without overflow; no font upload/replacement is submitted. Screenshots remain outside synced sources. Disposable servers/storage were removed and the browser viewport override reset.

Input evidence is **browser viewport simulation with pointer, keyboard and numeric interaction**, plus **synthetic touch-pointer regression tests**. The tool exposes no touch-emulation capability. No physical iPhone/Android or real onscreen keyboard test was available; mobile file dialogs, native video controls, keyboard occlusion and touch behavior on hardware remain outstanding. Tiny regions can use numeric controls. The new layout does not claim new format/device support. **Milestone 22: 100% implemented and verified within the available environment, subject to architect acceptance. Video baseline: 87%, pending architect reassessment. Image mode: 0%. Stop after Milestone 22.**

## Milestone 23: local reference-caption OCR with review

Explicit English/Arabic/combined local OCR is available beside the existing selected retained-reference region. Optional pinned Tesseract 5.5.3 and fast assets require one-time setup; missing assets preserve manual entry. Bounded recognition uses the shared frame/worker/containment/cleanup path. Editable plain-text proposals require explicit Apply and current source/time/crop/language/assets bindings. Apply updates only matching-text draft; existing explicit font comparison/selection saves and restores it. User cues/style/timing are untouched. No schema migration, new worker, TikTok call, scan, inference or export. See [setup, method, exact strings and limitations](REFERENCE_CAPTION_OCR.md).

Focused Windows checks: four backend OCR tests, fourteen affected frontend OCR/matching/editor tests, affected ESLint, typecheck and production build passed. Clear generated English `REFRAME Caption` and Arabic `مرحبا بالعالم` recognized exactly; compressed outlined English and an empty region returned explicit unreadable errors. One browser review/application/ranking/selection/appearance workflow and refresh succeeded. Phone/tablet/desktop viewport bounds passed. Full suites run in final-commit CI; its result and fresh local/remote SHA equality are reported at handoff.

**Milestone 23: 100% implemented and verified, subject to architect acceptance. Video baseline: 90%, pending architect reassessment. Image mode: 0%. Stop after Milestone 23.**

## Milestone 24: saved caption animation and real motion previews

Users can save None/Fade/Pop/Slide up with bounded relevant controls, explicitly preview a saved cue using real footage/color/framing/font rendering, and export animated captions. Old tracks remain static by default. Short cues stay static; effects are capped inside the visible cue. Previous successful previews/exports remain available and clearly outdated after edits; late responses are rejected. Saved settings and full exports restore after refresh. Static appearance suggestions preserve animation.

Focused real exports and a crossing-cut preview verify opacity, scale/displacement, final geometry, cue absence, timing/audio, bundled/custom fonts and Square framing. One browser workflow covers save, preview/play, change/outdated/update, full export/play and refresh; phone/tablet viewport checks show no overflow. Affected local tests/lint/types/build passed; exact-final-commit CI is reported at handoff. [Evidence and limitations](CAPTION_ANIMATION.md). No TikTok, OCR/transcription inference or downloads were used.

**Milestone 24: 100% implemented and verified, subject to architect acceptance. Video baseline: 92%, pending architect reassessment. Image mode: 0%. Stop after Milestone 24.**


## Milestone 25: assisted reference-caption motion matching

Users explicitly select up to four seconds and a separate expanded region, inspect the interval, analyze supported static/Fade/Pop/Slide up evidence, compare real phase-preserving subtitle reconstruction, review and Apply animation only, Save and preview their own captions. Suggestions/bindings restore; missing effects remain unestimated and unsupported/combined/tracking-contaminated cases are inconclusive. Valid appearance suggestions are reused. Shared ownership, cleanup, deadlines and saved caption revisions remain in place. [Method, limits, measured fixture errors and browser evidence](REFERENCE_CAPTION_MOTION.md).

Focused generated fixtures distinguish all four clean families, reject combined Fade + Pop, preserve unseen exit as null, and verify stale source/font/interval guards and caption preservation. The production-build browser completed analysis/comparison/apply/save/actual-footage-preview/refresh, including phone/tablet sizing. No new full export was needed because export rendering is unchanged. Full final-commit CI and fresh Git equality are reported at handoff.

**Milestone 25: 100% implemented and verified, subject to architect acceptance. Video baseline: 94%, pending architect reassessment. Image mode: 0%. Stop after Milestone 25.**


## Milestone 26: coordinated analysis and complete video workflow

Explicit sequential preparation reuses required retrieval/color results and optional pacing through existing hooks/worker. Failure/retry/stop-after-current/project changes are guarded; reload requires Continue. Guidance follows real prerequisites and keeps optional failures from blocking basic/manual export. Explicit local capability checks expose caption/transcription/OCR setup, with technical details collapsed. Browser-discovered source-readiness refresh gaps now preserve dirty audio/caption drafts. [Complete fixture boundaries, steps, counts and limits](VIDEO_WORKFLOW.md).

| Capability | Acceptance evidence | Remaining limits |
| --- | --- | --- |
| Basic color export | M26 real 6-second 640 × 360 MP4, original audio, optional features disabled; playback/download | Heuristic SDR color recipe, no exact-grade guarantee |
| Cut-plan export | M26 real 4-second trim, plan revision 2; existing multi-cut render fixtures retained | This session uses one segment; no transitions |
| Audio modes | M26 real 70/30 Mix/offset export; original/reference/mix/mute tone tests and M13 evidence retained | Reference includes speech/effects; reuse rights unresolved |
| Manual / automatic captions | M26 saved manual Anton/Fade cue on final square canvas; M14/M15 and delayed-audio timing evidence retained | Automatic transcription not rerun; review required |
| Assisted font matching | M20/M22 reviewed ranking/selection evidence and existing tests retained | Similarity does not establish exact font identity |
| Static appearance / motion | M21/M25 reviewed fitting evidence retained; M26 manual style/Fade preview/export | Unsupported/combined effects may be inconclusive; no new matching benchmark |
| Refresh restoration | M26 refresh/reopen restored saved revisions and same playable/downloadable output | Unsaved drafts/transient previews/session continuation do not persist |
| Responsive layout | M26 390 × 740 and 1440 × 900, no page-level horizontal overflow; M22 touch-pointer regressions retained | Viewport/pointer/keyboard simulation only |
| Physical phones | Not verified | Native keyboard/file/playback dialogs and hardware touch remain open |
| Experimental TikTok | M2/M6 historical live retrieval evidence retained; M26 labeled local upstream fixture | No new live retrieval; arbitrary-link reliability/rights/deployment unverified |

Focused local verification: coordinator, optional-feature/guidance and draft-preserving integration tests; two backend capability tests/Ruff; affected frontend ESLint/typecheck and production build. Final CI runs full frontend/backend/spike gates; exact-final-commit result is reported at handoff. No new queue, model, schema migration, TikTok request, inference or asset download.

**Milestone 26: 100% implemented and verified within the available environment, subject to architect acceptance. Video baseline: 96%, pending architect reassessment. Image mode: 0%. Stop after Milestone 26.**


## Milestone 27: local video MVP release readiness

Milestone 26 is accepted; incoming video estimate **98%**, image mode **0%**. A simple Windows launcher now checks prerequisites/build/port conflicts, starts the existing loopback servers in their correct directories, and stops only owned trees using existing containment. It never syncs dependencies or downloads optional recognition assets. README setup/start/stop/custom-port/storage/optional-extra instructions match the actual configuration; obsolete schema/no-serving statements were corrected. No UI redesign, matching expansion or new media feature.

One disposable release smoke session verified launcher startup → create/upload → sequential preparation → recipe review/save → basic whole render → native playback/download → phone/desktop refresh/reopen. The downloaded H.264/AAC MP4 is **640 × 360, 6.000 seconds, 739,936 bytes**; saved revision/output restore. One real documented-public-sample oEmbed check returned metadata successfully; media retrieval was a separate labeled local fixture, never presented as live. Accepted M26 combined-export and earlier recognition/matching evidence are reused. No new model inference/download or repeated fixture matrix. Ctrl+C completed API shutdown/owned cleanup and freed both ports. [Short release checklist, exact boundaries and limits](LOCAL_VIDEO_RELEASE.md).

Affected Windows launcher tests/Ruff passed; full exact-final-commit CI and fresh local/origin equality are reported at handoff. Physical phones/public deployment and universal TikTok/font/effect recreation remain unverified or outside scope. Experimental retrieval and approximate matching/color/pacing retain their documented limits.

**Milestone 27: 100% implemented and verified, subject to final CI and architect acceptance. Defined single-user local video MVP: 100% when the recorded release criteria and final CI pass. Image mode: 0%. Stop after Milestone 27.**


## Milestone 28: multiple footage clips and editable reference-shot slots

The clip library retains stable IDs, hashes and validated metadata with explicit rename/removal, 10-clip / 500 MiB project bounds and the existing 100 MiB per-file limit. Additive schema 17 preserves original-clip projects and whole/legacy-cut output. Manual reference-paced slots support assignment/reuse, range/duration edits, add/remove/reorder, revisioned Save/refresh restoration, native source playback/range previews and numeric/touch trimming. Saved assignments protect their sources from deletion.

Multi-clip export uses the existing shared owned worker, normalization/framing, uniform project color recipe, continuous reference audio or ranged original audio with silence for silent clips, final-canvas captions/animation, bounded staging and atomic replacement. Saved timing/source revisions invalidate caption/transcription bindings without deleting text. Previous output stays playable on failure/outdating. No automatic clip selection, models or TikTok requests were added.

Windows focused checks verified migration, streamed/count/concurrent upload bounds, ranges/revisions/hash invalidation, assigned removal, stale publication and a real 320 × 180 / 3.000-second / 90-frame green → blue → red assembly with source reuse. Captions appeared only in their selected interval; audio RMS was approximately 2046 / 0 / 2044 across tone/silent/tone sections. One isolated browser session uploaded two additional fixtures (different dimensions; one silent), created/assigned/trimmed/saved slots, rendered, played, downloaded and refreshed. Phone 390 × 844 stacked the editor without horizontal overflow and retained drafts between slots; desktop 1280 × 900 restored the same sequence/output. No physical-phone claim. [Evidence and remaining limitations](MULTI_CLIP_SEQUENCE.md).

**Milestone 28: 100% implemented and locally verified, subject to exact-final-commit CI and architect acceptance. Expanded video baseline: 80%, pending architect reassessment. AI assembly: 0%; image mode: 0%. Stop after Milestone 28.**


## Milestone 29: automatic selection and editable proposals

Implemented **100%**, subject to final CI and architect acceptance. Users can suggest measured source ranges for saved reference slots, lock assignments, explicitly allow reuse, review/preview, apply to draft, adjust/save and export. Proposals/cache are separate from sequences; cancellation preserves prior results. Sequence caption still/motion previews now reuse export assembly and preserve animation phase across boundaries.

Generated fixtures and one desktop/phone browser session verified selection, adjustment, real export/play/download and refresh. Method, scoring, actual evidence and limits: [Automatic assembly](AUTOMATIC_ASSEMBLY.md). No semantic subject-aware AI matching, model downloads or live TikTok calls. Expanded video baseline remains **88% pending architect reassessment**; image mode **0%**. Automatic measured range selection is complete; subject-aware matching remains pending. Earlier percentages are historical.


## Milestone 30: subject-aware visual matching

**100% implemented and locally verified, subject to exact-final-commit CI and architect acceptance.** Explicitly installed/pinned local CLIP image embeddings extend automatic assembly; measurement mode stays available without a model. Saved reference intervals survive slot reorder/resize. Deterministic scoring, bounded cached samples, weak/ambiguous review images, explicit apply/Save and existing cancellation/stale-source safeguards remain.

One 42-frame real benchmark completed in 10.095 seconds: reframed cat/coffee/rocket candidates ranked correctly; absent astronaut selected rocket at 0.567 and was flagged weak. Same-photo derivatives are limited evidence, not independent-photo generalization. One desktop/phone browser session verified draft retention, adjust/save, actual 6-second / 180-frame export/play/download and refresh. No live TikTok/transcription inference. [Model/setup/licenses, exact scoring/bounds, measured evidence and limits](AUTOMATIC_ASSEMBLY.md#subject-aware-visual-matching--milestone-30).

Expanded video baseline remains **94%, pending architect reassessment**. Image mode **0%**. No universal subject/action recognition or exact TikTok recreation claim. Stop after Milestone 30.


### Milestone 30 final acceptance follow-up — 2026-10-07

**Follow-up 100% complete, pending exact-final-commit CI and architect acceptance.** Independent CC0/public-domain photographs now supplement the clearly separate historical same-photo benchmark. Actual 21-frame local CLIP check: cat **0.764**, coffee **0.899**, rocket **0.744** rank first; absent astronaut selects incorrect rocket **0.629**, flagged weak. Final assembly ranks agree on these independent one-slot checks; scores include other image/motion terms. **4.344 seconds**, i5-12450H CPU, child sampled peak **189.10 MiB**. [Sources/licenses, all rankings/scores, harness boundary and limitations](AUTOMATIC_ASSEMBLY.md#independent-source-acceptance-check--2026-10-07).

Both optional stacks/cache readiness verified together. Combined install in backend: `uv sync --locked --extra visual --extra transcription`. Launcher uses installed Python without syncing; manual runtime now documents `uv run --no-sync`. Installed ordinary `uv run --locked` retains extras; a base-only exact sync would remove 16 optional packages. Subsequent syncs must include both extras. No code/launcher fix required; setup instructions clarified. No model download, speech inference, TikTok, new browser/export check or full local suite. Prior successful workflow/export evidence remains applicable.

Visual similarity is approximate; scores are not probabilities, fixed weak/ambiguity heuristics are uncalibrated, and an absent subject can still yield an unflagged wrong match. This absent case was flagged, not proof of reliable absence detection. Frame embeddings do not establish action/story understanding. Expanded video scope remains **97%, pending architect acceptance**; image mode **0%**. Stop after this follow-up.


### Batch footage upload correction — 2026-10-07

The Footage library accepts multiple MP4/MOV files from one picker action or drag/drop. It uses the existing single-file endpoint sequentially, with per-file pending/uploading/succeeded/failed states, pending removal and failed-only retry. Successful uploads remain retained. Project changes abort the active request and stop later submissions; an interrupted request may already have committed, so the UI advises checking retained clips before retrying. Client checks count retained/pending files against 10 clips / 500 MiB and 100 MiB per file; fresh library reads and unchanged backend enforcement remain authoritative. Single-file original upload stays available. The temporary queue clears on refresh.

Affected checks: 16 uploader/workspace tests, then the five queue regressions after final cleanup adjustment; focused lint and typecheck passed. One 390 × 844 browser check selected four files together, removed one pending item, uploaded two valid 1.5-second 320 × 240 MP4s around a malformed MOV, retried only the failed MOV, and restored both successes after refresh. Document width 375 px: no horizontal overflow. Disposable project removed; user project/server processes untouched. No backend feature change, media inference or broad workflow test. Exact-commit CI is reported at handoff.


### Batch picker acceptance correction — 2026-10-07

The first-footage **Video clip** picker previously remained single-file while only **Add footage** used the batch queue. Both actual inputs now enable multiple selection and enqueue every chosen file into the same project-owned queue. The first-footage panel is hosted with the library so its queue survives the original clip becoming ready. Standalone temporary single-clip inspection remains separate. Workspace/media refresh notification is deferred until batch completion, preventing preview-serving lock contention between sequential uploads; counts/status still update after each success.

Focused uploader/workspace checks passed: six queue, six workspace and five inherited inspector tests; affected lint/type checks passed. Actual browser chooser flows on Windows verified `multiple=true` for both inputs. First **Video clip** selected two valid MP4s together and both succeeded; then **Add footage** selected another valid MP4 plus malformed MOV together, producing one success/one clear failure with the earlier successes retained. The initial UI check exposed a preview-lock rejection; the notification fix was applied and the affected picker checks rerun. Disposable project removed; user projects/servers preserved. Exact-final-commit CI is reported at handoff.


### Shared upload and per-clip reference grading — 2026-10-07

Upload repair **100%**, grading workflow **100%**, advanced per-clip statistical transfer **100% implemented**, pending final CI and architect acceptance. Both actual multiple-file pickers/drop targets feed one sequential project-owned queue with visible buttons, block help/statuses and first-success lifecycle preservation. Original/Basic/Transfer are explicit saved modes; preparing measurements/matches does not silently activate a grade. Each used clip or explicitly assigned reference-shot route has a fixed versioned transform, saved strength/refinements, stale-source checks and shared preview/export processing. Old Basic projects/results remain.

Focused real moving fixtures verified distinct routes, exact strength-zero bypass, increasing effect, whole preview/export MAE **1.349/255** and three actual sequence-route MAEs **1.669 / 1.961 / 2.034**, stable static patch across moving frames, and 3 s / 90-frame multi-clip audio/caption output. One desktop/390 px browser session verified first two-file upload, add third, match/save/preview/render/native playback/download and refresh restoration. Different-content coffee/reference frames demonstrate content-bias limitations. [Full method, compatibility, controls, bounds and evidence](COLOR_TRANSFER.md). No live TikTok, model download, transcription or broad unrelated workflow repeat.

This remains approximate SDR statistical look transfer, not a recovered LUT, white-balance estimate, calibrated perceptual match or universal camera matching. Expanded video scope remains **97% pending architect reassessment**; image mode **0%**. No claim of whole-project 100%.


### Editing interface redesign - 2026-10-09

**UI redesign 100% implemented, pending architect acceptance.** Near-black shared tokens, locally licensed Source Serif 4/Inter Tight, compact entry/project header, five mounted sections, desktop editing/comparison/export workbenches and phone navigation. Preparation stays in Reference; optional caption assistance, setup and advanced measurement details are expandable. Upload pickers/queue, saved modes and revisions, Arabic drafts, media colors and all existing processing remain intact.

Affected frontend checks and production build passed. One isolated browser session checked 1440/768/390 px, both multiple-file picker entry points, two successes around one malformed MOV, failed retry/pending removal, draft navigation, real frame/source playback, saved 99% strength and Arabic captions, sequence render/play/download and refresh. Actual export: 320 x 180, 3.000 seconds, video/audio, 154543 bytes. Final CI is checked for the exact commit at handoff. [Design, verification and limitations](INTERFACE_DESIGN.md).

Expanded video functional baseline remains **97%, pending architect acceptance**; image mode **0%**. No media algorithms, APIs, model/transcription benchmarks or TikTok retrieval changed. Stop after this redesign.


### Automatic reference-video maker — 2026-10-11 UTC / 2026-10-12 Dubai

Task implementation: **simple creation/result UX 100%; automatic sequence/per-shot grading 100%; supported automatic reference-caption extraction/style application 100%; overall this task 100%, pending final CI and architect acceptance**. Image mode **0%**. These percentages cover the delivered bounded/approximate behavior, not universal reference reconstruction.

The default screen accepts link + multiple clips before automatic project creation. Generate saves/upload-sequences, owns the existing shared worker and persists checkpoints/source/revision guards through retrieval, exact reference-associated slots, visual/measurement selection, 70% per-slot transfer, saved audio, real visible-caption OCR/style and atomic export. Retry/cancel/setup blockers and prior-output preservation are explicit. Caption-my-audio transcribes unpublished actual assembled audio. Legacy projects and per-cue caption schemas remain compatible; saved custom changes need replacement confirmation. Expanded licensed faces and combined optional setup are documented.

One fixture browser session verified Generate without internal manual steps, desktop/390 px, cancel/switch/retry, saved draft retention, playback/download and refresh. Final **6.000 s / 180-frame / 640 × 360** export has cuts at **1 / 3 s**, distinct per-slot transforms including two nonoverlapping ranges from the same clip, and three real OCR-derived English/Arabic captions with different rendered appearances. The final downloaded hash, exact cues/fonts/times and focused tests are in [automatic generation](AUTOMATIC_GENERATION.md). Retrieval was explicitly an offline generated fixture, not live TikTok.

Unmet universal capabilities are explicit: complex transition/text effects and shadow reconstruction; arbitrary font identity; reliable dark/low-contrast/ambiguous or discovery-missed text. Supported fonts/styles and cuts remain approximate. No hidden model download, speech inference rerun or whole-project 100% claim. Existing expanded video baseline remains 97% pending architect reassessment. Exact-final-commit CI and fresh local/remote equality are reported at handoff. Stop after this task.


### Adaptive visual-budget correction — 2026-10-12

Fixed-rate visual requests no longer reject valid long/multiple uploads at 512 frames. Reference-shot coverage and every clip receive bounded adaptive samples; remaining capacity refines promising ranges with timestamp/hash cache reuse. The cap, process/staging/cache/deadline limits and scoring remain unchanged. Explicit measurement continuation is available directly from failed generation and retains uploads/checkpoints/old output.

Focused real Windows regression: three 120-second uploads plus the existing 3-second clip/reference, 726 unique old-grid requests → **403 real visual frames**, then **3-second / 90-frame export**, 48.92 seconds. Controlled eligibility regression can choose the tenth clip; full 60-shot / ten-long-clip allocation remains ≤512. Retry/fallback/cache and three UI checks plus relevant lint/type checks passed. Existing user projects/uploads and unrelated next-env change preserved. [Method and evidence](AUTOMATIC_ASSEMBLY.md#adaptive-sampling-correction--2026-10-12). No additional feature milestone or recognition benchmark.


### Actual retained-reference caption recovery — 2026-10-12

The user's 39.64-second retained reference was inspected directly. Genuine yellow handwritten captions coexist with water-texture OCR noise, a creator watermark and background newspaper text; some visible captions have three lines. Literal TSV quotes and crop-padding geometry were also corrected. Bounded native/contrast/crop/language retries recover some genuine words but **full extraction remains unreliable**; no missing words are guessed.

Partial proposals persist with source/method validation and require an explicit checkbox before incomplete export. Retry/Continue without captions are beside the error; Off resumes completed checkpoints and keeps readings for inspection after refresh. The actual button produced a **39.633333-second / 478 × 850** downloadable MP4 with native playback, saved reference audio and captions explicitly disabled. Thirteen longer proposal cues remain for review. All six completed analysis/settings records compared equal to the backup; **2 projects / 16 clips preserved**. [Diagnosis, bounds, evidence and limits](AUTOMATIC_GENERATION.md#retained-reference-caption-recovery--2026-10-12).

Affected parser/crop, coordinator review/retry/confirmation/source checks, real focused caption fixture, six maker tests and relevant Ruff/lint/type checks passed. Final CI is checked at handoff. No repeated retrieval/model downloads or full local-suite rerun.


### Retained-reference handwriting follow-up — 2026-10-13

Extraction **75%**, appearance recreation **60%**, task **85% estimated**, pending acceptance; **not complete caption recreation**. Three-line grouping, temporal glyph tracking/resolved-cache stability, native reading resolution, bounded opt-in local TrOCR-small English recognition, handwritten font approximation and rendered width fitting now recover the opening I and both three-line passages. Missing party/ending intervals, punctuation and a background fragment remain. The actual 39.64 s reference ran in 226.25 s (258 total / 95 handwriting requests; 683.3 MiB sampled aggregate peak RSS). Saved correction/source-frame review restored after refresh; corrected cues survive retries without claiming their timing was verified.

No full automatic WITH-captions export was published. A real 3 s diagnostic visually checked yellow text on the final canvas and revealed approximate letterforms/spacing. Prior caption-disabled output, retained reference, both projects and 16 clips remain. [Method, before/after findings, explicit isolated setup, license ambiguity, tests and limits](AUTOMATIC_GENERATION.md#handwriting-and-multiline-follow-up--evidence-collected-2026-10-12-dubai-handoff-2026-10-13). Final CI is verified for the exact handoff commit. No new retrieval, speech inference or additional model download. Overall video acceptance remains pending; image mode **0%**.


### Failure-focused caption recognition / licensing — 2026-10-13

Evidence status: **extraction remains incomplete with timing/word regressions; appearance approximate; automatic captioned export blocked**, pending acceptance. The unresolved small checkpoint is unused and cannot be downloaded by current setup. Explicitly authorized TrOCR-base has published MIT model-card metadata (training-data rights are not certified); its pinned 1.34 GB assets use the existing isolated CPU environment. Old weights, both projects, all 16 clips and corrections remain.

Connected scenery/color separation and clean line bounds improve parties/ending crops: the fixed crop set moves from 34/40 to 40/40 inspected words ignoring case/punctuation. One full retained-reference run (238.844 s / 149 requests / 16 attempted model requests / 1,733.4 MiB sampled peak) improves parties and yields a continuous 32.00–39.03 s ending proposal, but the model deadline lost the batch and I/promise readings regressed. The whole track remains 12 partial cues / 169 uncertain observations, with the background fragment still unverified. No new WITH-captions export.

A targeted correction now preserves atomic per-line model checkpoints on confirmed timeout, validated by 14 focused tests and a real 20.11 s check retaining three readings. It was not followed by another full-reference run. All relevant saved media/settings tables and previous output compare unchanged. [Exact license evidence, complete before/after set, rejected quantization, timing and remaining blockers](AUTOMATIC_GENERATION.md#failure-focused-recognition-follow-up--2026-10-13). Exact-final-commit CI is checked at handoff. Overall video acceptance remains pending; image mode **0%**.


### Caption-track integration follow-up — 2026-10-13

**Approximately 60% of this follow-up; not complete.** Durable source/model-bound readings, compatible retry reuse, revision-protected publication, paired handwriting readings and observed glyph/gap tracking are implemented. A single normal retained-reference retry took **224.66 s / 149 requests**, retained **11/16 model readings**, and preserved both projects/all 16 clips, saved manual Boys correction, analyses/settings and prior output. It still returned `caption_partial`; all 12 old cue objects remain. Full-track inspection confirms parties gap/noisy prefix, white-title/railing false fragment, three-line I/missing-line regressions, early Okay coverage and a missing additional reply; fade cutoff remains uncertain.

That run revealed exhausted refinement returning false absence; final method v7 preserves completed observations instead and stops unavailable refinement, tested locally. It was not followed by a second full run. **Extraction incomplete; appearance approximate; new full WITH-captions export not produced.** No partial-caption safeguard was bypassed. Browser access to the saved tab was rejected by URL policy, so new playback/download/refresh evidence is unavailable. Existing output remains unchanged. [Methods, exact run evidence, complete findings and remaining limits](AUTOMATIC_GENERATION.md#caption-track-integration--2026-10-13). Whole-project acceptance remains pending; image mode **0%**.


### Saved-caption consumption diagnosis — 2026-10-14

**Incomplete, with actual saved-track improvements.** Correct I/three-line opening and promise, a continuous parties cue and the genuine white title reached the normal persisted proposal. Traces identify post-tracking exact-string rejection, noisy majority voting, binary-first crop scheduling, and a late time gate that skipped even completed cache results. Method v10 consumes compatible completed readings after the deadline without starting new inference. A real check consumes **58/62 selected hashes, including all original eleven, with zero new inference**. Existing deadlines/request/output/staging limits and the **4.25 MiB cache budget** remain.

One full method-v9 pass ran after targeted improvements: **231.44 s, 63 new/71 cached OCR requests, zero handwriting consumed, 53 uncertain observations, 16 saved cues**, partial. It regressed to Tesseract I→1 because of that cache gate. No second full pass was performed; targeted normal generation subsequently restored the correct opening/promise. Second-line reply gaps, `tool` versus `too`, stale promise tail, coarse whole-pass boundaries and final fade uncertainty remain. **Extraction ~75%; appearance ~60%/approximate; new captioned-export verification 0%.** No new WITH-captions export or browser success is claimed. Manual Boys correction, both projects/all 16 clips, analyses/settings and prior output remain protected. [Trace IDs, precise failure boundaries and evidence](AUTOMATIC_GENERATION.md#completed-reading-consumption-diagnosis--2026-10-14). Overall acceptance remains pending; image mode **0%**.

Preservation follow-up: the existing font-match selection was restored exactly through the normal API at revision 3 after automatic fitting overwrote it. Extraction now preserves saved appearance analyses; its fallback styling is explicitly approximate. A focused real-media test covers this boundary. Saved manual captions and previous output remain unchanged.

### Whole-reference caption verification — 2026-10-14

**Incomplete; no new captioned export.** One ordinary complete v12 extraction ran in **189.11 s**, consuming **14/14 selected cached handwriting readings**, completing **8/16 new requests**, and retaining a partial proposal with 24 uncertain observations. Four original opening readings were consumed; seven original promise readings remained available but were not selected within discovery. This is real whole-path evidence for the corrected cache consumer, not an all-eleven consumption claim.

Per-cue source-bound timing brackets and wording quality now reconcile independently; coarse observations preserve finer compatible evidence, and unsupported drops cannot erase a supported multiline phase. Source/timeline changes invalidate incompatible review evidence. Saved/manual font analysis stays untouched. The whole run exposed a legacy missing-metadata timing regression; a final fix restores the authentic pre-run proposal through normal API and verifies the recorded complete detector output through normal coordinator replay (1.31 s), accepting new closing wording while preserving opening/closing timing. No second fresh complete extraction followed that last reconciliation fix.

Final saved proposal: **21 partial cues**. Parties remains **9.233–10.467 s**; correct I/three-line phases and genuine aftersun title survive. Stale promise tail **24.533–25.000 s**, reply gaps/shortened lines, wrong **tool**, repeated uncertain fragments and uncertified fade cutoff remain. An isolated real lower-reply model evaluation produced no results within its 70-second bound; no words were guessed. **Extraction ~75%; appearance ~60%/approximate; new captioned-export verification 0%; image mode 0%.**

Both projects/all 16 clips, protected Boys correction, saved font selection/analyses/settings, disabled saved caption track and previous output are preserved; only generation/cache tables changed. No partial-caption safeguard was bypassed. [Whole-run metrics, exact consumption and saved-cue comparison](AUTOMATIC_GENERATION.md#complete-path-verification-and-remaining-blockers--2026-10-14). Overall acceptance remains pending.


### Cross-reference caption evaluation — 2026-10-15/16

**Incomplete; supported synthetic automatic export now demonstrated.** Source-context crops fix clipped reply glyphs and the saved three-line **29–30 s** block says **too**. Source-region negative visibility removes the stale promise tail after **24.533 s**. Reliable unequal-height/differently anchored lines, observed per-line color, changing appearance and English/Arabic retries are supported by focused checks. Early English votes no longer suppress a readable Arabic line; the mixed fixture retains all four words in order. Optional incomplete motion sampling is disclosed and falls back to static appearance.

Two complete real-reference attempts (184.19 / 183.73 s) remained partial and exposed coarse overlap and legacy-wording publication regressions. Both failed verifications are retained. Authentic prior cues were restored through the normal revision-checked API to protect user work. Final detector strategy received the second whole run; the last publication guard was checked against that actual source-bound whole result through normal coordinator replay (1.83 s), not a third extraction. Final **18-cue partial proposal** retains correct opening I, parties **9.233–10.467 s**, manual Boys, removed stale tail and corrected reply. Early reply gaps, a punctuation-only promise split and uncertain closing fade remain. No new user-reference WITH-captions export was allowed.

Varied evidence is reported separately: clean blue/white **6/6 words but partial**; changing white/red multiline **8/8 and automatic captioned MP4 ready**; corrected mixed Arabic/English **4/4, extraction only**; real sunset holdout and scenery/incidental-tag derivative **zero false caption cues but unresolved/false blocking**. Busy-background and three-cut fixture attempts failed and were not exported. The actual whole fresh observations supplied **42 correct / 1 incorrect / 32 missing** introduced dialogue words; earlier retained facts/restoration supply the better saved wording, not fresh recognition credit.

Supported final export: **3 s, 640×360, 90 fully decoded frames, 144,000 audio samples**, original audio and per-slot transfer preserved; captions appear/disappear at inspected times without manual Apply/Save. Real range/download/restart-restoration API checks pass on the identical supported example. Browser webview attachment failed; no browser playback claim. Multi-cut captioned export is not newly established.

Both projects/all sixteen uploads and hashes, measured analyses, saved font selection/settings, saved caption track and prior user output are unchanged; only generation/cache records changed. No TikTok retrieval, model download or partial acceptance. **General extraction ~70%; appearance ~60%; export verification ~40%; all incomplete/limited estimates, not accuracy scores. Image mode 0%.** Overall re-estimation remains with the architect. [Per-example methods, full-run failures/restoration, limits and export evidence](AUTOMATIC_GENERATION.md#cross-reference-caption-evaluation--2026-10-1516).


## Caption coverage/completion follow-up — 2026-10-16

- Method v14 records distinct caption-region uncertainty and unobserved coverage, replacing raw frame/retry counts. Trusted recovery is deduplicated; cached context readings, early glyph prototypes and timeline-distributed refinement retain existing bounds. Old-region checks and approximate style alone are not unreadable captions. Existing explicit partial-export approval remains.
- Blue/white (6/0/0), multiline (8/0/0) and Arabic/English (4/0/0) complete with observed timing. Real sunset finishes with no invented cues. The incidental-label derivative returns zero cues but still has two false scenery blockers; an intermediate three-label-cue regression is disclosed and fixed. No second independent real captioned source was established; sunset is now reused evaluation data.
- Normal automatic **three-cut** captioned export succeeds: 640×360 / 3 s / 90 frames, original 1 kHz audio continuous across cuts, saved 70% per-shot grading, full decode, API range/download/restart, and actual browser playback/download/refresh. No manual Apply/Save or incomplete acceptance. A separate blue/white automatic export succeeds. Exact appearance remains approximate.
- **Handwritten acceptance remains unmet.** The one whole-reference run freshly decodes but reuses cached recognition; 39 correct / 0 wrong / 36 missing versus earlier 42/1/32. Only 39/81 discovery frames fit; 45 distinct blockers include 29 unobserved intervals. It also overwrote a legacy multiline phase: the publisher now protects that case, with a regression and source-validated recorded-result replay. Authentic cues required restoration, so whole-run verification **failed**. Final publisher code has no subsequent fresh whole extraction; no second full run or forced handwritten captioned export occurred.
- Both projects, all 16 clips, corrections, analyses/settings/fonts and prior output are preserved. Only generation review/reading-cache rows changed. All media/cache/evaluation assets stay uncommitted; next-env.d.ts remains untouched by commits. See AUTOMATIC_GENERATION.md for counts, first-failed-stage mapping, timings, cache consumption and restoration disclosure.
- Evidence-grounded engineering estimates: extraction ~70% incomplete; appearance ~60% approximate; export verification ~70% limited to supported fixtures and browser/API checks. Overall acceptance stays with the architect. Image mode 0%.

### Original lettering overlay feasibility — 2026-10-16

Investigation complete; **product integration not justified**. Repeated glyphs suggest a font/reused assets with moderate visual confidence, but exact identity remains unresolved and Patrick Hand remains approximate. Fifteen bounded developer-only short probes compare actual retained lettering over existing footage and an additional printed style. Shapes/layout are closer than current text rendering on selected intervals, but mattes have broken/mottled strokes, fades lose faint detail, and automatic regions miss two genuine lines plus 10/24 closing-fade frames. Manual evaluation regions/calibration are disclosed separately. [Method, measured results, visual defects, comparison and decision](CAPTION_OVERLAY_FEASIBILITY.md).

No production caption changes or full-reference WITH-captions export. OCR remains partial, font matching approximate, overlay an isolated feasibility result, full-reference recreation incomplete; these are separate statuses. Fifteen focused tests and affected Ruff checks pass locally; exact-final-commit CI covers full existing gates. All database tables, both projects, all 16 clip hashes, saved correction/settings/fonts and previous output compare unchanged. No new retrieval, model download or inference. Image mode **0%**; overall acceptance remains with the architect.

### Staged caption coverage and recognition — 2026-10-16

**Partial improvement; reliable full handwritten recreation remains unaccepted.** Profiling measured repeated decode/segmentation and bytewise comparisons as the dominant cost. Whole-timeline affordable detection now precedes selected-frame OCR/model recognition; existing worker/bounds/publication remain. One real normal v16 run observed **81/81** points in **13.92 s** (previously 39/81), but its 74 correct / 1 wrong best-line words and fragmented timing required restoration of the exact prior review. **Failed whole verification; no new handwritten captioned export.** Later v17 guards conflicting/unsupported wording and reuses cached independent context even after confident OCR; its real short-interval check withholds the disputed reply (10/0/4), without another whole extraction.

Supported printed/multiline/Arabic-English fixtures remain complete, with a fresh automatic three-cut captioned render and matching download bytes. One independent existing uploaded-video interval reads 7/0/0; its remaining timeline is unverified. No-caption scenery still causes false blocking regions (zero false cues). [Profiles, per-example results, exact verification boundary, restoration and estimates](CAPTION_DISCOVERY.md). Both projects/all 16 clips, corrections, analyses/settings/fonts and previous output remain preserved. Image mode **0%**; overall acceptance stays with the architect.

Final v18 correction preserves full-frame OCR fallback when geometry finds no region; unknown checks stay partial. Real black/white and gray/gray fixtures recover all three words, without model inference. No additional whole-reference extraction; handwritten acceptance and restoration disclosure above remain unchanged.


## Consistent framing follow-up — 2026-10-19

Automatic framing **100% implemented**; conservative embedded-bar handling **100% implemented**; verification **90%** (browser access unavailable), pending acceptance; exact-commit CI is reported at handoff. Untouched automatic generations use the retained reference display aspect; existing saved choices remain. Project defaults and selected-slot overrides share the actual preview/export transform, stable range-bound evidence, explicit saving/reset, revision checks and source validation. No subject-aware crop or identical-padding claim.

Mixed generated media exercises both border axes, genuine darkness, Fit fallback, noncentral overrides and preview/export crop-edge agreement. The actual 15-slot manually captioned replacement is **1280 × 720 / 39.633333 s / 1,189 frames**; four padded ranges receive disclosed reviewed corrections. Every caption, cut, grade and audio setting remains unchanged; decoded audio matches the prior output exactly. Prior captioned/captions-off videos are archived, source hashes and other saved data preserved. Full visual sampling, decode, download/range and persistence checks passed; interactive browser playback/refresh was not exercised. [Method, limits and output identifiers](CONSISTENT_FRAMING.md).

No OCR, model download, new TikTok request or caption-recognition change. Automatic handwritten recreation remains unsupported for the earlier reference. Image mode **0%**.

# Song mode

A song project cuts your clips to a song you upload instead of copying a TikTok reference. The
song's beats set the cuts and the song is the output's audio. This is PR1 of Song mode: an
audio-only beat-cut project; PR2 adds cutting styles, a grid for songs without a clear beat, a
split intro and safe song replacement; PR3 adds subtitles read from the song or pasted; PR4 adds
one-click Generate, trimming the song, and splitting long beatless gaps and outros. Smarter clip
choice comes later.

## Flow

In the app: choose **A song** on the create screen (or the Workspace create form), add the song
and clips, then **Generate video** for the whole video in one click (below), or **Create and
customize**. In Customize, the Song section finds the beats, Cuts creates the slots in a cutting
style with a shortest shot (changing either rebuilds the slots and resets their assignments, after
a warning), Audio saves "Your song", and Export renders. Through the API:

1. `POST /api/projects` with `{"name": ..., "kind": "song"}`. No link.
2. `POST /api/projects/{id}/song`: one MP3, WAV, M4A or AAC file, up to 100 MiB and 10 minutes.
   Posting again replaces the song: the new file is validated first, and a failed upload leaves
   the old song as it was. `DELETE` removes it.
3. Upload clips as usual (`POST /api/projects/{id}/clips`).
4. `POST /api/projects/{id}/song/rhythm` finds the beats in the background; poll `GET` on the same
   path.
5. `POST /api/projects/{id}/sequence/generate` makes the slots and assigns clips. Optional
   `style` (`every_1`, `every_2`, `every_4`, `strong`, `energy`) and `min_shot_frames` (3-90);
   omitted, the project's last ones are kept (`every_2` and 3 frames at first).
6. `POST /api/projects/{id}/audio` with `"mode": "song"`.
7. `POST /api/projects/{id}/render` with the sequence and audio revisions, as for any sequence.
   Add the caption revision to burn in subtitles (below).

## One-click Generate

`POST /api/projects/{id}/generate` on a song project (409 `song_required` "Add your song before
generating." without one) runs: **Finding the beats** (the song rhythm operation), **Choosing your
clips** (slots in the project's last cutting style, `every_2` at first; framing saved as 9:16
fill when never saved; audio mode `song`), **Reading lyrics** and **Rendering**. Reading lyrics
is skipped with a plain notice when subtitles are off, the transcription extra or model is
missing (the notice gives the setup command), the model fails, or no words are heard; otherwise
the heard lines are saved as subtitles (provenance `automatic_transcription`) and burned in.

## Trim

A video uses at most 120 s of the song. `POST /api/projects/{id}/song/trim`
(`expected_sha256`, `start_seconds`, `end_seconds`, both `null` to go back to the first 120 s)
keeps a 1-120 s window inside the song (422 `invalid_trim`, 409 `song_changed`). It is stored in
the song's metadata, so no schema bump. The window is part of the song binding (`Identity`
`start_seconds`/`end_seconds`, omitted when untrimmed, so untrimmed bindings are unchanged): beats
are found hearing up to 10 s of song either side of the window (a 10 s excerpt alone often falls
under the detector's clarity) and only those inside it are kept, timed from the trim start; slots cover only the window, lyrics are
read from it with times relative to it, and the render plays the song from the trim start. Changing
the trim therefore makes the beats, slots (assignments reset), audio choice, subtitles proposal
("The song's trim changed. Read the lyrics again."), beats ("The part of the song changed. Find the
beats again.") and outputs stale; subtitles are read again,
not shifted. In Customize > Song, Start and End sliders with **Play this part** pick the window
(`GET .../song/audio` streams the song to the page).

## Subtitles

The Subtitles section (Captions in reference projects) reads lyrics from the song itself, not a
render, so it works before the first render.

1. `POST /api/projects/{id}/transcription` (`language` auto/en/ar) runs the optional local
   faster-whisper model on the part of the song the video uses (audio only, from the trim start) in the background. The
   proposal keeps the heard words with times, the voice-activity regions and the heard cues, and is
   bound to the song's SHA-256. A second `POST` with the same song and language returns it; another
   language needs `replace`. Replacing the song marks it stale ("The song changed…"). Without the
   extra or the model the operation fails with the setup command, never a server error.
2. `POST .../transcription/lyrics` (`operation_id`, `lyrics` up to 5000 characters and 200 lines)
   re-times pasted lyrics. Pasted and heard words are normalised (case, punctuation, NFKC) and
   matched in order (difflib). A matched word takes its heard times; unheard words share the time
   between matched neighbours, but a line's unheard first or last words stay beside its heard words
   (0.4 s each). Each pasted line is one cue (lines over 80 characters split at words). With fewer
   than 20% of pasted words heard (sung vocals), lines are spread over the voice-activity regions
   by length (`alignment: "spread"`), and the UI says so. Empty lyrics restore the heard cues.
3. `POST .../transcription/apply` binds the reviewed cues to the current slots (409
   `sequence_stale` until every slot has a clip); saving uses the caption API as usual, and the
   render burns them in with the caption presets and animations.

Whisper on music often returns zero-length words; these now take no time after the previous word
instead of failing the whole transcription (renders benefit too).

## Method

- **Beats.** `beats.analyze`, the same detector reference projects use
  ([BEAT_SYNC.md](BEAT_SYNC.md)), on the part of the song the video uses, decoded to mono 22,050 Hz.
- **Beat features.** With the beats, each beat's kick accent (the low-band (<150 Hz) onset
  peak within 2 frames) and loudness (RMS in dB over +-2 s) are stored.
- **Cutting styles.** `beats.song_cuts` walks the beats from the first one:
  - *Every 1, 2 or 4 beats*: a cut every Nth beat.
  - *Strong beats only*: the bar's first beats, assuming 4 beats to a bar. The beats are split
    into runs at gaps over 1.5 beat periods; in each run the phase (0-3) whose beats have the
    loudest kicks on average marks the downbeats, and every downbeat is a cut.
  - *Match energy*: each beat's loudness is ranked against the whole song. In the loudest third
    the next cut is 1 beat on, in the middle third 2 beats, in the quietest third 4.
- **Shortest shot.** Applied after the style: a cut closer than `min_shot_frames` (default 3) to
  the previous cut, to the start or to the end is dropped.
- **Widening.** While the cuts would make more than 60 slots, every step doubles (2, 4, 8 ...).
  The factor is reported (`music.widened`, "widened ×N" in Cuts).
- **Intro.** When the first beat comes later than 1.5 typical slots, the beatless intro before
  it is split evenly into slots near the median slot length (`music.intro_slots`), instead of
  one long first slot. A gap between beats, or a beatless outro after the last beat, longer than
  2 typical slots is split the same way (`music.intro_slots` counts only the intro's).
- **No clear beat.** A song without clear beats cuts on a fixed grid: the style's beats (1, 2 or
  4; strong 4, energy 2) at the estimated tempo when its pulse strength is at least 0.3, else
  every 1.0 s. Cuts shows "No clear beat: cutting every X s" (`music.fallback_seconds`), and
  so does the result page. Reference
  projects never get invented beats.
- **Output.** The trimmed part, else the song's first 120 s, or the whole song when shorter. Cuts
  are not snapped: they are already on the song's beats (or its grid) and the song plays from the
  trim start.
- **Clips.** Dealt in turn. Each clip continues from where its last slot stopped and starts again
  from 0 when it runs out. A clip too short for a slot is skipped for that slot, and a slot no
  clip can fill stays unassigned, so the sequence is not ready until you assign it.
- **Audio.** The `song` mode is bound to the song's SHA-256. The render reuses the reference
  audio chain from the trim start (0 s untrimmed) and times the song from its audio stream.
- **Preview.** Customize > Framing shows a still of a chosen slot with the saved framing (9:16),
  without a colour recipe.

## What does not apply

Song projects have no reference, so these are skipped rather than failing: the colour recipe and
grading (renders keep the footage's colours), camera motion copying, reference caption reading
and reference pacing. Their reads return empty states. Starting reference retrieval returns
409 `song_project`.

## Limits

- Strong beats assume 4 beats to a bar; in 3/4 or with a weak kick they are every 4th beat at the
  loudest phase, not true downbeats.
- Match energy ranks loudness within the song; an evenly loud song is all one third.
- Long gaps and outros are split evenly, not on any musical event inside them.
- The trim is picked with sliders and a play button, not a waveform; subtitles are read again
  after a trim change rather than shifted.
- Beats found before cutting styles must be found again (the button says so) for the strong and
  energy styles; every-N styles keep working.
- Clip choice is round-robin, not matched to the music.
- Beat finding needs the optional visual extra (NumPy).
- Reading lyrics needs the optional transcription extra and model. The base model hears few sung
  words and loops on repeated phrases ("I'm not a cop, I'm not a cop…"); review every cue.
- Pasted lines past the last heard word are spread to the end of the last vocal region, so a
  chorus the model missed gets plausible, not heard, times.

## Evidence

fk90's audio (16.7 s, 90.67 BPM) with 7 clips: 13 slots on every 2nd beat. All 12 cuts are within
1 frame of a detected beat, 9 of 12 within 1 frame of a true kick, and all 12 are in the rendered
MP4 at the planned frame. The beats in the output's audio match the song's, so the song plays
from 0 s.

PR2 (fk90 song, 26 beats at 90.67 BPM; `evidence/song-mode/pr2/`): every beat 25 cuts, every 2
12, every 4 6, strong 6, energy 13, every beat with a 1 s shortest shot 11. Every cut is on a
detected beat and the every-N counts match an independent count. The third reference's audio (no
clear beat, pulse 0.25) cuts every 1.0 s: 38 cuts, all 38 at the planned frame in the rendered MP4.

PR3 (`evidence/song-mode/pr3/`): 36 local TikTok tracks all transcribe (7 failed before the
zero-length word fix). Sung track (11 s, "I like to move it"): 10 words, 1 cue; spoken track
(39.6 s dialogue over music): 79 words, 11 cues. Word starts against vocal-band energy onsets:
sung median 0.12 s (10/10 within 0.25 s), spoken median 0.10 s (7/9 within 0.25 s). Four pasted
lines on the sung track: each once, in order, inside the song. Rendered with subtitles: each line
is on screen at its planned time and changes within one frame of the planned boundary.
Slots on the five reference projects (fk, fk90, handwritten, printed, third) at three audio
offsets are identical before and after.

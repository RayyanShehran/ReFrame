# Song mode

A song project cuts your clips to a song you upload instead of copying a TikTok reference. The
song's beats set the cuts and the song is the output's audio. This is PR1 of Song mode: an
audio-only beat-cut project. Cutting styles, subtitles, trimming the song and smarter clip choice
come later.

## Flow

In the app: choose **A song** on the create screen, add the song and clips, then **Create and
customize**. In Customize, the Song section finds the beats, Cuts creates the slots (the
spacing used is shown read-only), Audio saves "Your song", and Export renders. Through the API:

1. `POST /api/projects` with `{"name": ..., "kind": "song"}`. No link.
2. `POST /api/projects/{id}/song`: one MP3, WAV, M4A or AAC file, up to 100 MiB and 10 minutes.
   `DELETE` removes it so another can be uploaded.
3. Upload clips as usual (`POST /api/projects/{id}/clips`).
4. `POST /api/projects/{id}/song/rhythm` finds the beats in the background; poll `GET` on the same
   path.
5. `POST /api/projects/{id}/sequence/generate` makes the slots and assigns clips.
6. `POST /api/projects/{id}/audio` with `"mode": "song"`.
7. `POST /api/projects/{id}/render` with the sequence and audio revisions, as for any sequence.

## Method

- **Beats.** `beats.analyze`, the same detector reference projects use
  ([BEAT_SYNC.md](BEAT_SYNC.md)), on the song's first 120 s, decoded to mono 22,050 Hz.
- **Cuts.** `beats.grid_cuts` puts a cut on every 2nd detected beat, starting at the first beat.
  While that would make more than 60 slots it uses every 4th, then every 8th beat. A cut closer
  than 3 frames to the previous cut or to the end is dropped. The output is the song's first
  120 s, or the whole song when it is shorter. Cuts are not snapped: they are already on the
  song's beats and the song plays from 0 s.
- **Clips.** Dealt in turn. Each clip continues from where its last slot stopped and starts again
  from 0 when it runs out. A clip too short for a slot is skipped for that slot, and a slot no
  clip can fill stays unassigned, so the sequence is not ready until you assign it.
- **Audio.** The `song` mode is bound to the song's SHA-256. The render reuses the reference
  audio chain at offset 0 and times the song from its audio stream.

## What does not apply

Song projects have no reference, so these are skipped rather than failing: the colour recipe and
grading (renders keep the footage's colours), camera motion copying, reference caption reading
and reference pacing. Their reads return empty states. Starting reference retrieval returns
409 `song_project`, and one-click Generate refuses song projects for now; use Customize.

## Limits

- Songs without a clear beat return 409 `song_beats_unclear` at slot generation. There is no
  fallback grid yet.
- A long beatless intro makes a long first slot, which needs a clip at least that long.
- Clip choice is round-robin, not matched to the music.
- Beat finding needs the optional visual extra (NumPy).

## Evidence

fk90's audio (16.7 s, 90.67 BPM) with 7 clips: 13 slots on every 2nd beat. All 12 cuts are within
1 frame of a detected beat, 9 of 12 within 1 frame of a true kick, and all 12 are in the rendered
MP4 at the planned frame. The beats in the output's audio match the song's, so the song plays
from 0 s.

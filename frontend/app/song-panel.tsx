"use client";

import { useEffect, useRef, useState } from "react";
import { apiBase, clipRequest } from "./clip-library";
import { useLeaveWarning, useWorkspaceReport } from "./guided-workspace";
import { useMediaOperation, type MediaOperation } from "./use-media-operation";
import { Badge, Banner, Button } from "./ui";

export type Song = { filename: string; size_bytes: number; duration_seconds: number; audio_codec: string; sha256: string; saved_at: string; trim_start_seconds?: number | null; trim_end_seconds?: number | null };
const WINDOW = 120, SHORTEST = 1;
/** [start, end] seconds of the song a video uses: the trim, or its first 120 s. */
export function songWindow(song: Song): [number, number] {
  return song.trim_start_seconds != null && song.trim_end_seconds != null ? [song.trim_start_seconds, song.trim_end_seconds] : [0, Math.min(song.duration_seconds, WINDOW)];
}
type SongResult = { status: "empty" | "ready" | "unavailable"; song: Song | null };
export type Rhythm = MediaOperation & { blueprint: { analyzed_seconds: number; rhythm: { tempo_bpm: number; clear: boolean; beats: number[] }; features?: { accent: number[]; energy: number[] } | null } | null };
export const songTypes = ".mp3,.wav,.m4a,.aac,audio/mpeg,audio/wav,audio/mp4,audio/aac";

export function readSong(data: unknown): SongResult {
  const value = data as SongResult, song = value?.song;
  if (!value || !["empty", "ready", "unavailable"].includes(value.status) || (value.status === "ready") !== !!song ||
    (song && (typeof song.filename !== "string" || !Number.isFinite(song.duration_seconds) || song.duration_seconds <= 0 || !/^[0-9a-f]{64}$/.test(song.sha256) ||
      (song.trim_start_seconds != null && (!Number.isFinite(song.trim_start_seconds) || !Number.isFinite(song.trim_end_seconds) || song.trim_end_seconds! <= song.trim_start_seconds))))) throw new Error("Invalid song response.");
  return value;
}
export function readRhythm(data: unknown): Rhythm {
  const value = data as Rhythm, rhythm = value?.blueprint?.rhythm;
  if (!value || !["idle", "running", "ready", "failed"].includes(value.status) ||
    (value.blueprint && (!rhythm || !Number.isFinite(rhythm.tempo_bpm) || typeof rhythm.clear !== "boolean" || !Array.isArray(rhythm.beats) || rhythm.beats.length > 1000))) throw new Error("Invalid song beats response.");
  return value;
}

/** A song project's song: upload, replace, and finding its beats. Lives in the Song section. */
export function SongPanel({ projectId, onChange }: { projectId: string; onChange?: () => void }) {
  const [result, setResult] = useState<SongResult | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const beats = useMediaOperation(projectId, "song/rhythm", readRhythm);
  const rhythm = beats.operation?.blueprint?.rhythm;
  // Beats found before cutting styles have no per-beat features; finding them again adds them.
  const outdated = beats.operation?.status === "ready" && !!beats.operation.blueprint && !beats.operation.blueprint.features;
  useWorkspaceReport("song", "reference", busy ? "Working" : error || result?.status === "unavailable" ? "Needs attention" : result?.status === "ready" ? "Ready" : "Needs input", "Saving the song…");
  useEffect(() => {
    const controller = new AbortController();
    void clipRequest(projectId, "/song", undefined, controller.signal).then(value => { if (!controller.signal.aborted) setResult(readSong(value)); })
      .catch(cause => { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "The song could not be loaded."); });
    return () => controller.abort();
  }, [projectId]);
  async function change(file: File | null) {
    if (busy || !file) return;
    setBusy(true); setError("");
    try {
      // The server keeps the current song until the new one is validated, so a failed replace loses nothing.
      const body = new FormData(); body.append("file", file);
      setResult(readSong(await clipRequest(projectId, "/song", body))); beats.refresh(); onChange?.();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "The song could not be saved."); }
    finally { setBusy(false); }
  }
  const song = result?.song;
  return <section className="reference-section" aria-label="Song">
    <h3>Your song</h3>
    <p className="panel-scope">The song is your video’s audio, and its beats set the cuts. A video uses up to 120 seconds of it: the first 120 s, or the part you choose.</p>
    {!result && !error && <Badge state="working" role="status">Loading the song…</Badge>}
    {result?.status === "unavailable" && <Banner tone="danger" role="alert">The saved song is missing or changed. Choose the song again.</Banner>}
    {song && <p>{song.filename} · {song.duration_seconds.toFixed(1)} s · using {songWindow(song).map(t => `${t.toFixed(1)} s`).join("–")}</p>}
    <label>{song ? "Replace the song" : "Choose a song"}<input type="file" accept={songTypes} disabled={busy} onChange={e => { const file = e.target.files?.[0] ?? null; e.target.value = ""; void change(file); }} /></label>
    <p className="hint">MP3, WAV, M4A or AAC, up to 100 MiB and 10 minutes.</p>
    {song && <SongTrim key={`${song.sha256}:${songWindow(song).join("-")}`} projectId={projectId} song={song} hasBeats={beats.operation?.status === "ready"} onSaved={value => { setResult(value); beats.refresh(); onChange?.(); }} />}
    {song && <div className="song-beats">
      <Button variant="primary" disabled={beats.starting || beats.operation?.status === "running" || (beats.operation?.status === "ready" && !outdated)} onClick={() => void beats.start()}>{beats.operation?.failure_code === "trim_changed" ? "Find the beats again" : beats.operation?.status === "failed" ? "Retry finding beats" : outdated ? "Find the beats again" : "Find the beats"}</Button>
      {beats.operation?.status === "running" && <Badge state="working" role="status">Finding the song’s beats…</Badge>}
      {beats.operation?.status === "ready" && rhythm && (rhythm.clear
        ? <Badge state="ready" role="status">{Math.round(rhythm.tempo_bpm)} BPM · {rhythm.beats.length} beats found</Badge>
        : <Banner tone="warning" role="status">No clear beat was found in this song, so the cuts follow a fixed grid. Choose the spacing in Cuts.</Banner>)}
      {outdated && <p className="hint">Find the beats again to use the strong-beat and energy cutting styles.</p>}
      {beats.operation?.status === "failed" && <Banner tone="danger" role="alert">{beats.operation.message || "Finding beats failed."}</Banner>}
    </div>}
    {(error || beats.error) && <Banner tone="danger" role="alert">{error || beats.error}</Banner>}
  </section>;
}

/** Choose the part of the song a video uses, hear it, and save it. Saving finds new beats and new
 * slots, so the warning says what resets before anything changes. */
function SongTrim({ projectId, song, hasBeats, onSaved }: { projectId: string; song: Song; hasBeats: boolean; onSaved: (value: SongResult) => void }) {
  const [saved] = useState(() => songWindow(song)), [draft, setDraft] = useState(saved);
  const [busy, setBusy] = useState(false), [error, setError] = useState(""), [playing, setPlaying] = useState(false);
  const audio = useRef<HTMLAudioElement | null>(null);
  const [start, end] = draft, length = song.duration_seconds;
  const changed = Math.abs(start - saved[0]) > 0.0005 || Math.abs(end - saved[1]) > 0.0005;
  const trimmed = song.trim_start_seconds != null;
  useLeaveWarning(changed);
  // Moving one end keeps the part between 1 s and 120 s long by moving the other.
  function move(which: 0 | 1, value: number) {
    setDraft(([a, b]) => which === 0
      ? [Math.min(value, length - SHORTEST), Math.min(Math.max(b, value + SHORTEST), value + WINDOW, length)]
      : [Math.max(Math.min(a, value - SHORTEST), value - WINDOW, 0), Math.max(value, SHORTEST)]);
  }
  function play() {
    const element = audio.current; if (!element) return;
    if (playing) { element.pause(); return; }
    element.currentTime = start; void element.play().catch(() => setError("The song could not be played here."));
  }
  async function save(body: { start_seconds: number | null; end_seconds: number | null }) {
    setBusy(true); setError("");
    try { if (playing) audio.current?.pause(); onSaved(readSong(await clipRequest(projectId, "/song/trim", { expected_sha256: song.sha256, ...body }))); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "The part could not be saved."); }
    finally { setBusy(false); }
  }
  return <fieldset className="song-trim" disabled={busy}><legend>Part of the song to use</legend>
    <audio ref={audio} preload="metadata" src={`${apiBase}/api/projects/${encodeURIComponent(projectId)}/song/audio`}
      onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onTimeUpdate={e => { if (e.currentTarget.currentTime >= end) e.currentTarget.pause(); }} />
    <label>Start · {start.toFixed(1)} s<input type="range" min={0} max={length} step={0.1} value={start} onChange={e => move(0, Number(e.target.value))} /></label>
    <label>End · {end.toFixed(1)} s<input type="range" min={0} max={length} step={0.1} value={end} onChange={e => move(1, Number(e.target.value))} /></label>
    <p className="hint">{(end - start).toFixed(1)} s of {length.toFixed(1)} s · at most 120 s</p>
    <Button onClick={play}>{playing ? "Stop" : "Play this part"}</Button>
    {changed && <Banner tone="warning" role="note">{hasBeats ? "Using this part finds the beats again and rebuilds the slots: clips you assigned to slots reset, and subtitles must be read again." : "Using this part sets where the video’s audio starts and ends."}</Banner>}
    <Button variant="primary" disabled={!changed} onClick={() => void save({ start_seconds: Math.round(start * 1000) / 1000, end_seconds: Math.round(end * 1000) / 1000 })}>Use this part</Button>
    {trimmed && <Button onClick={() => void save({ start_seconds: null, end_seconds: null })}>Use the first 120 s</Button>}
    {error && <Banner tone="danger" role="alert">{error}</Banner>}
  </fieldset>;
}

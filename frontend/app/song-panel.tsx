"use client";

import { useEffect, useState } from "react";
import { clipRequest } from "./clip-library";
import { useWorkspaceReport } from "./guided-workspace";
import { useMediaOperation, type MediaOperation } from "./use-media-operation";
import { Badge, Banner, Button } from "./ui";

export type Song = { filename: string; size_bytes: number; duration_seconds: number; audio_codec: string; sha256: string; saved_at: string };
type SongResult = { status: "empty" | "ready" | "unavailable"; song: Song | null };
export type Rhythm = MediaOperation & { blueprint: { analyzed_seconds: number; rhythm: { tempo_bpm: number; clear: boolean; beats: number[] }; features?: { accent: number[]; energy: number[] } | null } | null };
export const songTypes = ".mp3,.wav,.m4a,.aac,audio/mpeg,audio/wav,audio/mp4,audio/aac";

export function readSong(data: unknown): SongResult {
  const value = data as SongResult, song = value?.song;
  if (!value || !["empty", "ready", "unavailable"].includes(value.status) || (value.status === "ready") !== !!song ||
    (song && (typeof song.filename !== "string" || !Number.isFinite(song.duration_seconds) || song.duration_seconds <= 0 || !/^[0-9a-f]{64}$/.test(song.sha256)))) throw new Error("Invalid song response.");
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
    <p className="panel-scope">The song is your video’s audio, and its beats set the cuts. Only the first 120 seconds are used.</p>
    {!result && !error && <Badge state="working" role="status">Loading the song…</Badge>}
    {result?.status === "unavailable" && <Banner tone="danger" role="alert">The saved song is missing or changed. Choose the song again.</Banner>}
    {song && <p>{song.filename} · {song.duration_seconds.toFixed(1)} s{song.duration_seconds > 120 ? " · first 120 s used" : ""}</p>}
    <label>{song ? "Replace the song" : "Choose a song"}<input type="file" accept={songTypes} disabled={busy} onChange={e => { const file = e.target.files?.[0] ?? null; e.target.value = ""; void change(file); }} /></label>
    <p className="hint">MP3, WAV, M4A or AAC, up to 100 MiB and 10 minutes.</p>
    {song && <div className="song-beats">
      <Button variant="primary" disabled={beats.starting || beats.operation?.status === "running" || (beats.operation?.status === "ready" && !outdated)} onClick={() => void beats.start()}>{beats.operation?.status === "failed" ? "Retry finding beats" : outdated ? "Find the beats again" : "Find the beats"}</Button>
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

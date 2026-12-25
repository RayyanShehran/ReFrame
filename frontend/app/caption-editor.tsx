"use client";

import { WorkspaceSurface, useWorkspaceNavigation, useWorkspaceReport } from "./guided-workspace";
import { useEffect, useRef, useState } from "react";
import { Application, TranscriptionReview } from "./transcription-review";
import { emptySequence, type SequenceState } from "./sequence-editor";
import { PlanState } from "./edit-plan";
import { defaultStyle, readStyle, validFont, FontPicker, StyleControls, type CaptionStyle, type FontBinding } from "./caption-style-controls";
import { CaptionAppearancePreview, type AppearanceContext } from "./caption-appearance-preview";

import { AnimationControls, defaultAnimation, readAnimation, type Animation } from "./caption-animation";
import { Badge, Banner, Confirm, Details } from "./ui";

type Mode = "whole" | "cuts" | "sequence";
type CueAppearance = { style: CaptionStyle; animation: Animation; font_binding: FontBinding };
type Cue = { start: number; end: number; text: string; appearance?: CueAppearance };
type DraftCue = { start: string; end: string; text: string; appearance?: CueAppearance };
type Style = CaptionStyle;
export type Track = { schema_version: 1 | 2; revision: number; enabled: boolean; cues: Cue[]; style: Style; animation: Animation; provenance: "manual" | "srt_import" | "automatic_transcription" | "automatic_reference" | "generated_output_audio";
  font_binding?: FontBinding; automatic_proposal_id?: string | null; timeline: { mode: Mode; plan_revision: number | null; sequence_revision?: number | null; duration_seconds: number } | null };
type Result = { status: "default" | "ready" | "stale"; track: Track; message: string | null; whole_duration_seconds: number | null; font_available?: boolean; font_warnings?: string[] };
export type CaptionState = { revision: number | null; ready: boolean; dirty: boolean; busy: boolean; enabled: boolean; mode: Mode | null; planRevision: number | null; sequenceRevision?: number | null; content?: string };
/** What a saved track shows, without its revision and slot binding: equal for a track that only followed its slots. */
export const captionContent = (t: Track) => JSON.stringify([t.enabled, t.timeline?.mode ?? null, t.cues, readStyle(t.style), readAnimation(t.animation)]);
const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const defaults: Style = defaultStyle;
const finite = (v: unknown) => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 120;
function validCues(cues: Cue[]) {
  return Array.isArray(cues) && cues.length <= 200 && cues.every((c, i) => finite(c.start) && finite(c.end) && c.start < c.end &&
    typeof c.text === "string" && !!c.text.trim() && Array.from(c.text).length <= 200 && c.text.split("\n").length <= 3 &&
    (!i || c.start >= cues[i - 1].end));
}
function parse(data: unknown): Result {
  const r = data as Result, t = r?.track;
  if (!r || !["default", "ready", "stale"].includes(r.status) || !t || ![1, 2].includes(t.schema_version) ||
    !Number.isSafeInteger(t.revision) || t.revision < 0 || typeof t.enabled !== "boolean" || !validCues(t.cues) ||
    !["manual", "srt_import", "automatic_transcription", "automatic_reference", "generated_output_audio"].includes(t.provenance) || (t.provenance === "automatic_transcription" && typeof t.automatic_proposal_id !== "string") || !t.style || (t.font_binding && !validFont(t.font_binding)) ||
    (t.revision > 0 && (!t.timeline || !["whole", "cuts", "sequence"].includes(t.timeline.mode) || !finite(t.timeline.duration_seconds))) ||
    (r.whole_duration_seconds !== null && !finite(r.whole_duration_seconds))) throw new Error("Invalid caption response.");
  for (const cue of t.cues) if (cue.appearance) {
    readStyle(cue.appearance.style); readAnimation(cue.appearance.animation);
    if (!validFont(cue.appearance.font_binding)) throw new Error("Invalid cue font.");
  }
  return { ...r, track: { ...t, style: readStyle(t.style), animation: readAnimation(t.animation) } };
}
async function request(projectId: string, signal: AbortSignal, body?: unknown, file?: File): Promise<unknown> {
  const controller = new AbortController(), abort = () => controller.abort();
  signal.addEventListener("abort", abort, { once: true });
  if (signal.aborted) controller.abort();
  const timer = setTimeout(abort, 10000);
  try {
    const response = await fetch(`${apiBase}/api/projects/${encodeURIComponent(projectId)}/captions${file ? "/import" : ""}`, {
      method: body || file ? "POST" : "GET", signal: controller.signal,
      ...(file ? { headers: { "Content-Type": "text/plain; charset=utf-8" }, body: file } : body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
    });
    const data = await response.json();
    if (!response.ok) throw Object.assign(new Error(data?.error?.message || "Caption request failed."), { code: data?.error?.code });
    return data;
  } finally { clearTimeout(timer); signal.removeEventListener("abort", abort); }
}
const drafts = (cues: Cue[]): DraftCue[] => cues.map(c => ({ ...c, start: String(c.start), end: String(c.end) }));
export function CaptionEditor({ projectId, planState, sequenceState = emptySequence, onState, appearance, sourceKey = "", song = false }: { projectId: string; planState: PlanState; sequenceState?: SequenceState; onState: (state: CaptionState) => void; appearance?: AppearanceContext; sourceKey?: string; song?: boolean }) {
  const navigation = useWorkspaceNavigation();
  const [selectedCueChoice, setSelectedCue] = useState(0), [issuesOnly, setIssuesOnly] = useState(false);
  const selectedCue = navigation?.selection?.kind === "cue" ? Number(navigation.selection.id) : selectedCueChoice;
  const [result, setResult] = useState<Result | null>(null);
  const [cues, setCues] = useState<DraftCue[]>([]);
  const [enabled, setEnabled] = useState(false);
  const [style, setStyle] = useState(defaults);
  const [animation, setAnimation] = useState(defaultAnimation);
  const [motionBusy, setMotionBusy] = useState(false);
  const [mode, setMode] = useState<Mode>("whole");
  const [provenance, setProvenance] = useState<"manual" | "srt_import" | "automatic_transcription" | "automatic_reference" | "generated_output_audio">("manual");
  const [automaticId, setAutomaticId] = useState<string | null>(null);
  const [proposalBusy, setProposalBusy] = useState(false);
  const [fontBusy, setFontBusy] = useState(false);
  const [matchBusy, setMatchBusy] = useState(false);
  const [preview, setPreview] = useState<Cue[] | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const confirmationTarget = `${mode}:${mode === "sequence" ? sequenceState.revision : mode === "cuts" ? planState.revision : 0}`;
  const confirm = confirmation === confirmationTarget;
  function setConfirm(value: boolean) { setConfirmation(value ? confirmationTarget : null); }
  const [busy, setBusy] = useState(false), [error, setError] = useState("");
  const action = useRef<AbortController | null>(null);
  const track = result?.track;
  const numeric = cues.map(c => ({ ...c, start: Number(c.start), end: Number(c.end) }));
  const dirty = !!track && (enabled !== track.enabled || mode !== (track.timeline?.mode ?? "whole") || provenance !== track.provenance ||
    JSON.stringify(animation) !== JSON.stringify(track.animation) || JSON.stringify(style) !== JSON.stringify(track.style) || JSON.stringify(numeric) !== JSON.stringify(track.cues) || cues.some(c => !c.start.trim() || !c.end.trim()));
  const revision = track?.revision ?? null;
  const draftDirty = useRef(false), savedRevision = useRef(-1);
  useEffect(() => { draftDirty.current = dirty; savedRevision.current = revision ?? -1; }, [dirty, revision]);
  const boundMode = track?.timeline?.mode ?? null, boundPlan = track?.timeline?.plan_revision ?? null;
  const boundSequence = track?.timeline?.sequence_revision ?? null;
  const ready = !!track && (!track.enabled || (result?.status !== "stale" && (boundMode !== "cuts" || (planState.ready && planState.revision === boundPlan)) && (boundMode !== "sequence" || (sequenceState.ready && sequenceState.revision === boundSequence))));
  const savedEnabled = track?.enabled ?? false, content = track && captionContent(track);
  useEffect(() => { onState({ revision, ready, dirty, busy: busy || proposalBusy || fontBusy || matchBusy || motionBusy, enabled: savedEnabled, mode: boundMode, planRevision: boundPlan, sequenceRevision: boundSequence, content }); }, [onState, revision, ready, dirty, busy, proposalBusy, fontBusy, matchBusy, motionBusy, savedEnabled, boundMode, boundPlan, boundSequence, content]);
  const disablingAutomatic = provenance === "automatic_transcription" && !enabled && !!track?.revision;
  const duration = disablingAutomatic ? track?.timeline?.duration_seconds ?? null : mode === "sequence" ? sequenceState.duration ?? null : mode === "cuts" ? planState.duration ?? null : result?.whole_duration_seconds ?? null;
  const needsRebind = !disablingAutomatic && !!track?.revision && ((result?.status === "stale" && result.font_available !== false) || mode !== boundMode || (mode === "cuts" && boundPlan !== planState.revision) || (mode === "sequence" && boundSequence !== sequenceState.revision));
  const invalid = (c: Cue, i: number) => !cues[i].start.trim() || !cues[i].end.trim() || !validCues([c]) ||
    (i > 0 && c.start < numeric[i - 1].end) || (duration !== null && c.end > duration);
  const invalidIndex = numeric.findIndex(invalid);
  // A new cue has only no words yet: that asks for them, it is not a mistake.
  const wordless = invalidIndex >= 0 && !cues[invalidIndex].text.trim() && !invalid({ ...numeric[invalidIndex], text: "words" }, invalidIndex);
  const canSave = !!result && invalidIndex < 0 && (!enabled || cues.length > 0) && duration !== null &&
    (disablingAutomatic || (mode === "sequence" ? sequenceState.ready && !sequenceState.dirty && !sequenceState.busy : mode !== "cuts" || (planState.ready && !planState.dirty && !planState.busy)));
  function restore(value: Result) {
    setResult(value); setCues(drafts(value.track.cues)); setEnabled(value.track.enabled); setStyle(value.track.style); setAnimation(value.track.animation);
    setMode(value.track.timeline?.mode ?? "whole"); setProvenance(value.track.provenance); setAutomaticId(value.track.automatic_proposal_id ?? null); setPreview(null); setConfirmation(null); setError("");
  }
  useEffect(() => {
    const controller = new AbortController();
    void request(projectId, controller.signal).then(data => { if (!controller.signal.aborted && !action.current) { const value = parse(data); if (value.track.revision >= savedRevision.current) { if (draftDirty.current) setResult(value); else restore(value); } } })
      .catch(cause => { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Captions could not be loaded."); });
    return () => { controller.abort(); };
  }, [projectId, sourceKey]);
  useEffect(() => () => action.current?.abort(), [projectId]);
  async function run(kind: "save" | "reload" | "import", file?: File) {
    if (action.current) return;
    if (file && file.size > 128 * 1024) { setError("SRT import is limited to 128 KiB UTF-8."); return; }
    const controller = new AbortController(); action.current = controller; setBusy(true); setError("");
    try {
      const data = await request(projectId, controller.signal, kind === "save" ? {
        expected_revision: revision, mode, expected_plan_revision: mode === "cuts" ? planState.revision : null, expected_sequence_revision: mode === "sequence" ? sequenceState.revision : null,
        confirm_rebind: confirm, enabled, style, animation, provenance, cues: numeric,
        ...(provenance === "automatic_transcription" ? { automatic_proposal_id: automaticId } : {}),
      } : undefined, file);
      if (!controller.signal.aborted) {
        if (kind === "import") { const imported = data as { cues: Cue[] }; if (!validCues(imported.cues) || !imported.cues.length) throw new Error("Invalid SRT preview."); setPreview(imported.cues); }
        else restore(parse(data));
      }
    } catch (cause) {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error && cause.name !== "AbortError" ? cause.message : "Request timed out. Reload explicitly; your draft is retained.");
        if (cause instanceof Error && "code" in cause && cause.code === "caption_rebind_required") setConfirm(true);
      }
    } finally { if (action.current === controller) { action.current = null; if (!controller.signal.aborted) setBusy(false); } }
  }
  function edit(index: number, key: "start" | "end" | "text", value: string) { setCues(all => all.map((c, i) => i === index ? { ...c, [key]: value } : c)); setConfirm(false); }
  useWorkspaceReport("caption-settings", "captions", busy || proposalBusy ? "Working" : error || (!!result && !ready) ? "Needs attention" : ready ? dirty ? "Needs input" : "Ready" : "Needs input", "Saving or loading caption…", dirty);
  return <section className="reference-section" aria-label={song ? "Subtitles" : "Captions"}>
    <h3>{song ? "Subtitles" : "Captions"}</h3>
    <p className="panel-scope">{song ? "Lyrics read from your song or pasted by you, reviewed here, then styled like captions." : "Manual text, imported SRT, or reviewed automatic transcription."}</p>
    {!result && !error && <Badge state="working" role="status">Loading captions…</Badge>}
    {error && <Banner tone="danger" role="alert" id={`caption-save-error-${projectId}`}>{error}</Banner>}
    {result && <>
      <Badge state={!ready ? "needs-attention" : dirty ? "needs-input" : "ready"} role="status">{!ready ? result.font_available === false ? "Selected font unavailable" : "Stale caption timeline" : dirty ? "Unsaved caption changes" : track?.revision ? "Saved" : "Disabled by default"}</Badge>
      {result.message && <Banner tone="danger" role="alert">{result.message}</Banner>}
      {result.font_warnings?.map(w => <Banner tone="info" role="note" key={w}>{w}</Banner>)}
      <details open={song}><summary>{song ? "Lyrics from the song · read, paste and review" : "Recognition & evidence · transcription and review"}</summary><TranscriptionReview song={song} key={projectId} projectId={projectId} revision={revision ?? 0} hasText={!!(cues.length || track?.cues.length || dirty)} draftToken={JSON.stringify(cues)} busy={busy}
        onBusy={setProposalBusy} onApply={(value: Application) => { setCues(drafts(value.cues)); setMode(value.timeline.mode); setProvenance(value.provenance); setAutomaticId(value.automatic_proposal_id); setEnabled(true); setPreview(null); setConfirmation(null); setError(""); }} /></details>
      <fieldset className="recipe-controls" aria-describedby={error ? `caption-save-error-${projectId}` : undefined} disabled={busy || proposalBusy || fontBusy || matchBusy || motionBusy}>
        <legend>Caption track</legend>
        <label><input type="checkbox" checked={enabled} onChange={e => { setEnabled(e.target.checked); setConfirm(false); }} /> Enable captions</label>
        <label>Caption timeline <select value={mode} onChange={e => { setMode(e.target.value as Mode); setConfirm(false); }}><option value="whole">Whole clip</option><option value="cuts" disabled={!planState.ready}>Saved cut plan</option><option value="sequence" disabled={!sequenceState.ready}>Multi-clip sequence</option></select></label>
        <p>{duration !== null ? `Selected output: ${duration.toFixed(3)} seconds${mode === "sequence" ? ` · Sequence revision ${sequenceState.revision}` : mode === "cuts" ? ` · Cut plan revision ${planState.revision}` : ""}.` : "Save footage and, for cuts, a valid cut plan first."} Select the matching render mode when captions are enabled.</p>
        <details><summary>Track appearance · defaults for cues without overrides</summary><FontPicker key={projectId} projectId={projectId} revision={revision ?? 0} value={style.font} dirty={dirty} disabled={busy || proposalBusy} onChange={font => setStyle(v => ({ ...v, font, font_origin: "manual" }))} onUploaded={() => run("reload")} onBusy={setFontBusy} />
        <StyleControls value={style} onChange={setStyle} />
        <AnimationControls value={animation} onChange={setAnimation} /></details>
        <label>Import SRT<input type="file" accept=".srt,text/plain,application/x-subrip" onChange={e => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void run("import", file); }} /></label>
        <p className="hint">UTF-8, at most 128 KiB, 200 cues, 200 characters and three explicit lines per cue. Formatting-looking text is shown literally.</p>
        {preview && <div role="group" aria-label="SRT import preview"><h4>SRT preview: {preview.length} cues</h4><ol>{preview.map((c, i) => <li key={i}>{c.start}–{c.end} seconds <span className="caption-text" dir="auto">{c.text}</span></li>)}</ol><p>Replacing changes only this draft. All cue times are revalidated when saved.</p><button onClick={() => { setCues(drafts(preview)); setProvenance("srt_import"); setAutomaticId(null); setPreview(null); setConfirm(false); }}>Replace draft with imported cues</button><button onClick={() => setPreview(null)}>Cancel import</button></div>}
        <div className="caption-cue-browser"><h4>Text & timing · select one cue</h4>
        <label><input type="checkbox" checked={issuesOnly} onChange={e => setIssuesOnly(e.target.checked)} /> Show cues needing correction</label>
        <ol className="cue-list">{cues.map((c, i) => (!issuesOnly || invalidIndex === i) && <li key={i}><button aria-pressed={selectedCue === i} onClick={() => { setSelectedCue(i); navigation?.select({ kind: "cue", id: String(i), label: `Caption cue ${i + 1}`, time: Number(c.start) || 0 }); }}><span>{c.start}–{c.end} s {invalidIndex === i ? " · Fix timing/text" : ""}</span><span dir="auto">{c.text || "Empty cue"}</span></button></li>)}</ol>
        <p className="hint">This filter shows validation issues in this draft. Recognition uncertainty remains in Recognition & evidence.</p></div>
        {cues.map((c, i) => <fieldset key={i} hidden={i !== Math.min(selectedCue, cues.length - 1)} className="caption-cue"><legend>Cue {i + 1}</legend>
          <label>Start (seconds)<input aria-label={`Cue ${i + 1} start`} type="number" inputMode="decimal" aria-invalid={invalidIndex === i && !wordless} aria-describedby={invalidIndex === i ? `cue-error-${projectId}` : undefined} min="0" max={duration ?? 120} step="any" value={c.start} onChange={e => edit(i, "start", e.target.value)} /></label>
          <label>End (seconds)<input aria-label={`Cue ${i + 1} end`} type="number" inputMode="decimal" aria-invalid={invalidIndex === i && !wordless} aria-describedby={invalidIndex === i ? `cue-error-${projectId}` : undefined} min="0" max={duration ?? 120} step="any" value={c.end} onChange={e => edit(i, "end", e.target.value)} /></label>
          <label>Plain text<textarea aria-label={`Cue ${i + 1} text`} dir="auto" aria-invalid={invalidIndex === i && !wordless} aria-describedby={invalidIndex === i ? `cue-error-${projectId}` : undefined} rows={2} value={c.text} onChange={e => edit(i, "text", e.target.value)} /></label>
          {!c.appearance && track?.font_binding && <button onClick={() => setCues(all => all.map((cue, n) => n === i ? { ...cue, appearance: { style: { ...style }, animation: { ...animation }, font_binding: track.font_binding! } } : cue))}>Customize this cue’s appearance</button>}
          {c.appearance && <details open><summary>Cue appearance · {c.appearance.font_binding.family}</summary>
            <FontPicker projectId={projectId} revision={revision ?? 0} value={c.appearance.style.font} dirty={dirty} disabled={busy || proposalBusy} onChange={font => setCues(all => all.map((cue, n) => n === i ? { ...cue, appearance: { ...cue.appearance!, style: { ...cue.appearance!.style, font, font_origin: "manual" } } } : cue))} onUploaded={() => run("reload")} onBusy={setFontBusy} />
            <StyleControls value={c.appearance.style} onChange={value => setCues(all => all.map((cue, n) => n === i ? { ...cue, appearance: { ...cue.appearance!, style: value } } : cue))} />
            <button onClick={() => setCues(all => all.map((cue, n) => { if (n !== i) return cue; return { start: cue.start, end: cue.end, text: cue.text }; }))}>Use global appearance for this cue</button>
          </details>}
          <span>{Array.from(c.text).length}/200 characters</span><button onClick={() => { setCues(all => all.filter((_, n) => n !== i)); setConfirm(false); }}>Delete cue {i + 1}</button>
        </fieldset>)}
        {wordless && <Banner tone="info" role="status" id={`cue-error-${projectId}`}>Type the words for cue {invalidIndex + 1} before saving.</Banner>}
        {invalidIndex >= 0 && !wordless && <Banner tone="danger" role="alert" id={`cue-error-${projectId}`}>Cue {invalidIndex + 1}: use finite ordered nonoverlapping times inside the output, nonempty text, at most 200 characters and three lines.</Banner>}
        {enabled && !cues.length && <p>Add at least one cue before enabling captions.</p>}
        <button disabled={cues.length >= 200} onClick={() => { const start = cues.length ? Number(cues[cues.length - 1].end) : 0; setSelectedCue(cues.length); setCues(all => [...all, { start: String(Number.isFinite(start) ? start : 0), end: String(Math.min(duration ?? 120, (Number.isFinite(start) ? start : 0) + 1)), text: "" }]); setConfirm(false); }}>Add cue</button>
      </fieldset>
      {appearance && track && <details><summary>Reference evidence & assisted appearance · selected cue</summary><CaptionAppearancePreview sourceKey={sourceKey} key={`appearance-${projectId}`} projectId={projectId} track={track} ready={ready} dirty={dirty} disabled={busy || proposalBusy || fontBusy || matchBusy || motionBusy} onMotionBusy={setMotionBusy} context={appearance} plan={planState} sequence={sequenceState} onFontChoice={font => setStyle(v => ({ ...v, font, font_origin: "assisted" }))} onMatchBusy={setMatchBusy} draftStyle={style} onAppearance={patch => setStyle(v => ({ ...v, ...patch }))} onAnimation={patch => setAnimation(v => readAnimation({ ...v, ...patch }))} /></details>}
    </>}
    <WorkspaceSurface name="footer">{confirm && <Confirm aria-label="Confirm caption timeline rebind" onCancel={() => setConfirm(false)}><p>Rebind to {mode === "sequence" ? `sequence revision ${sequenceState.revision}` : mode === "cuts" ? `cut plan revision ${planState.revision}` : "the whole clip"}? Text and entered times are preserved and every cue is revalidated. No cue shifts or truncation.</p><button disabled={!canSave || busy} onClick={() => void run("save")}>Confirm rebind and save</button><button onClick={() => setConfirm(false)}>Cancel rebind</button></Confirm>}
      <button disabled={busy || proposalBusy || fontBusy || matchBusy || motionBusy} onClick={() => void run("reload")}>{dirty ? "Discard caption changes and reload" : "Reload saved captions"}</button>
      {result && <button className="button-primary" disabled={busy || proposalBusy || fontBusy || matchBusy || motionBusy || !canSave || (!dirty && !needsRebind)} onClick={() => { if (needsRebind) setConfirm(true); else void run("save"); }}>Save captions</button>}</WorkspaceSurface>
    {busy && <Badge state="working" role="status">Saving, importing or loading captions…</Badge>}
    <Details><p className="hint">Optional reference OCR updates only matching text, never your cues. Times use the final output timeline after cuts: start inclusive, end exclusive. Saving does not create a video preview.</p>
      {result && <p>{!ready ? result.font_available === false ? "Selected font unavailable" : "Stale caption timeline" : dirty ? "Unsaved caption changes" : track?.revision ? "Captions saved" : "Captions disabled by default"} · Caption revision {revision} · {provenance === "srt_import" ? "Imported SRT (editable)" : provenance === "automatic_transcription" ? "Automatic transcription (reviewed/editable)" : provenance === "automatic_reference" ? "Reference visible text (OCR, editable)" : provenance === "generated_output_audio" ? "Generated from assembled output audio (editable)" : "Manual text"}</p>}</Details>
  </section>;
}

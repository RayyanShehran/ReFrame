"use client";

import { colorContent, colorModes, type GradingState } from "./grading-controls";
import { MediaOperation, useMediaOperation } from "./use-media-operation";
import { useEffect, useState } from "react";
import { WorkspaceSurface, sections, useWorkspaceNavigation, type Section } from "./guided-workspace";
import { emptySequence, type SequenceState } from "./sequence-editor";
import { PlanState } from "./edit-plan";
import { AudioState, audioModeLabels } from "./audio-choices";
import { CaptionState, captionContent, type Track } from "./caption-editor";
import { FramingState, editable, formatLabels, type Choices } from "./framing-controls";
import { fontLabel, validFont, type FontBinding } from "./caption-style-controls";
import { Badge, Banner, Details } from "./ui";

type Spec = { grading?: { settings: { mode: keyof typeof colorModes; revision: number } & Partial<Parameters<typeof colorContent>[0]> } | null; recipe_revision: number; edit_plan?: { revision: number } | null; sequence?: { revision: number; slots?: { id: string }[] } | null; audio?: { revision: number; mode: keyof typeof audioModeLabels }; captions?: { revision: number; enabled: boolean; font_binding?: FontBinding; style?: { font_origin?: string } }; framing?: { revision: number; format: keyof typeof formatLabels } & Partial<Choices>; camera_motion?: { revision: number; enabled: boolean } | null };
type Output = { output_id: string; spec: Spec; width: number; height: number; duration_seconds: number; size_bytes: number; font_warnings?: string[] };
type Operation = MediaOperation & { output: Output | null; spec: Spec | null; outdated: boolean };
const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
type Motion = { revision: number; enabled: boolean; moving: number; total: number; stale: boolean; outdated: boolean };
const defaultMotion: Motion = { revision: 0, enabled: true, moving: 0, total: 0, stale: false, outdated: false };
function parseMotion(data: unknown): Motion {
  const value = data as { status?: string; outdated?: unknown; settings?: { revision?: unknown; enabled?: unknown; shots?: { moves?: unknown[] }[] } };
  const settings = value?.settings;
  if (!settings || !Number.isSafeInteger(settings.revision) || (settings.revision as number) < 0 || typeof settings.enabled !== "boolean") return defaultMotion;
  const shots = Array.isArray(settings.shots) ? settings.shots : [];
  return { revision: settings.revision as number, enabled: settings.enabled, total: shots.length, moving: shots.filter(s => Array.isArray(s?.moves) && s.moves.length).length, stale: value.status === "stale", outdated: value.outdated === true };
}
function parse(data: unknown): Operation {
  const value = data as Operation;
  if (!value || !["idle", "running", "ready", "failed"].includes(value.status) || typeof value.outdated !== "boolean") throw new Error("Invalid render response.");
  if (value.output) {
    const o = value.output;
    if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(o.output_id) ||
      !Number.isSafeInteger(o.spec?.recipe_revision) || o.spec.recipe_revision < 0 ||
      ![o.width, o.height, o.duration_seconds, o.size_bytes].every(n => Number.isFinite(n) && n > 0)) throw new Error("Invalid rendered video response.");
    if (o.spec.audio && (!Object.hasOwn(audioModeLabels, o.spec.audio.mode) || !Number.isSafeInteger(o.spec.audio.revision) || o.spec.audio.revision < 0)) throw new Error("Invalid rendered audio response.");
    if (o.spec.framing && (!Object.hasOwn(formatLabels, o.spec.framing.format) || !Number.isSafeInteger(o.spec.framing.revision) || o.spec.framing.revision < 0)) throw new Error("Invalid rendered framing response.");
    if (o.spec.captions && (!Number.isSafeInteger(o.spec.captions.revision) || o.spec.captions.revision < 0 || typeof o.spec.captions.enabled !== "boolean")) throw new Error("Invalid rendered captions response.");
    if ((o.spec.captions?.font_binding && !validFont(o.spec.captions.font_binding)) || (o.font_warnings && (!Array.isArray(o.font_warnings) || !o.font_warnings.every(w => typeof w === "string")))) throw new Error("Invalid rendered font response.");
  }
  return value;
}

export function RenderVideo({ grading, savedStrength, savedValues, projectId, revision, recipeReady, dirty, busy, planState, sequenceState = emptySequence, audioState = { revision: 0, ready: true, dirty: false, busy: false }, framingState = { revision: 0, ready: true, dirty: false, busy: false }, captionState = { revision: 0, ready: true, dirty: false, busy: false, enabled: false, mode: null, planRevision: null }, song = false }: { song?: boolean; grading?: GradingState; savedStrength?: number; savedValues?: { brightness: number; contrast: number; saturation: number }; projectId: string; revision: number | null; recipeReady: boolean; dirty: boolean; busy: boolean; planState?: PlanState; sequenceState?: SequenceState; audioState?: AudioState; captionState?: CaptionState; framingState?: FramingState }) {
  const [chosenMode, setMode] = useState<string | null>(null);
  const { operation, error, starting, start, refresh } = useMediaOperation(projectId, "render", parse, 360);
  const [loadedMotion, setLoadedMotion] = useState<{ url: string; value: Motion } | null>(null);
  const [motionBusy, setMotionBusy] = useState(false);
  const [motionError, setMotionError] = useState<string | null>(null);
  const motionUrl = `${apiBase}/api/projects/${encodeURIComponent(projectId)}/camera-motion`;
  const motion = loadedMotion?.url === motionUrl ? loadedMotion.value : null;
  const setMotion = (value: Motion) => setLoadedMotion({ url: motionUrl, value });
  useEffect(() => {
    let live = true;
    fetch(motionUrl, { method: "GET" }).then(r => r.json()).then(d => { if (live) setLoadedMotion({ url: motionUrl, value: parseMotion(d) }); }).catch(() => { if (live) setLoadedMotion({ url: motionUrl, value: defaultMotion }); });
    return () => { live = false; };
  }, [motionUrl]);
  const toggleMotion = async () => {
    if (!motion) return;
    setMotionBusy(true); setMotionError(null);
    try {
      const response = await fetch(motionUrl, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_revision: motion.revision, enabled: !motion.enabled }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data?.detail?.message || data?.message || "Camera motion was not saved. Reload and retry.");
      setMotion(parseMotion(data));
    } catch (failure) { setMotionError(failure instanceof Error ? failure.message : "Camera motion was not saved."); }
    finally { setMotionBusy(false); }
  };
  useEffect(() => { refresh(); }, [grading?.revision, grading?.version, refresh]);
  const output = operation?.output;
  // A song project always renders its sequence: the song's beats are its cuts.
  const mode = song ? "sequence" : chosenMode ?? (output?.spec.sequence ? "sequence" : output?.spec.edit_plan ? "cuts" : "whole");
  const cuts = mode === "cuts", sequence = mode === "sequence";
  const captionMatches = !captionState.enabled || (captionState.mode === mode && (!cuts || captionState.planRevision === planState?.revision) && (!sequence || captionState.sequenceRevision === sequenceState.revision));
  const outdated = !!output && (operation?.outdated || !recipeReady || output.spec.recipe_revision !== revision || (grading && (output.spec.grading?.settings.revision ?? 0) !== grading.revision) ||
    !framingState.ready || (output.spec.framing?.revision ?? 0) !== framingState.revision ||
    !captionState.ready || (output.spec.captions?.revision ?? 0) !== captionState.revision ||
    !audioState.ready || (output.spec.audio?.revision ?? 0) !== audioState.revision ||
    (output.spec.edit_plan && (!planState?.ready || output.spec.edit_plan.revision !== planState.revision)) ||
    (output.spec.sequence && (!sequenceState.ready || output.spec.sequence.revision !== sequenceState.revision)) ||
    (!!output.spec.sequence && !!motion && (output.spec.camera_motion?.revision ?? 0) !== motion.revision));
  const running = operation?.status === "running";
  const current = operation?.status === "ready" && !!output && !outdated && !!output.spec.edit_plan === cuts && !!output.spec.sequence === sequence;
  const navigation = useWorkspaceNavigation();
  const oldMotion = !song && motion?.enabled && motion.outdated && <Banner tone="info" role="note">The camera motion was measured for older cuts. Press Re-analyse in Cuts to measure it again.{navigation && navigation.active !== "cuts" && <> <button onClick={() => navigation.open("cuts")}>Open Cuts</button></>}</Banner>;
  const next = navigation?.next, rendered = navigation?.rendered;
  // The page around the editor shows the newest video too.
  useEffect(() => { if (operation) rendered?.(); }, [rendered, operation?.status, output?.output_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const blockers: { section: Section; message: string }[] = [];
  const block = (condition: unknown, section: Section, message: string) => { if (condition) blockers.push({ section, message }); };
  block(!recipeReady || revision === null, "style", "Save a valid color mode and required matches before rendering.");
  block(sequence && grading && !grading.sequenceReady, "style", grading?.rematch ? `Match the color of slot ${grading.rematch.slots.join(", ")} again before rendering.` : "Match every assigned clip or reference shot before rendering the sequence.");
  block(dirty, "style", "Save your unsaved color changes before rendering.");
  block(busy, "style", "Wait for the color operation to finish.");
  block(cuts && !planState?.ready, "cuts", "Generate or regenerate a valid saved cut plan before rendering cuts.");
  block(cuts && planState?.dirty, "cuts", "Save your unsaved cut changes before rendering.");
  block(cuts && planState?.busy, "cuts", "Wait for the cut plan operation to finish.");
  block(sequence && !sequenceState.ready, "cuts", "Save a valid sequence with a clip assigned to every slot.");
  block(sequence && sequenceState.dirty, "cuts", "Save your unsaved sequence changes before rendering.");
  block(sequence && sequenceState.busy, "cuts", "Wait for the sequence operation to finish.");
  block(!audioState.ready, "audio", "Load and save valid audio choices before rendering.");
  block(audioState.dirty, "audio", "Save your unsaved audio changes before rendering.");
  block(audioState.busy, "audio", "Wait for the audio operation to finish.");
  block(!captionState.ready, "captions", "Load and save valid captions, or disable them, before rendering.");
  block(captionState.dirty, "captions", "Save your unsaved caption changes before rendering.");
  block(captionState.busy, "captions", "Wait for the caption operation to finish.");
  block(!captionMatches, "captions", "Explicitly rebind and save captions for this render mode in the Captions panel.");
  block(!framingState.ready, "framing", "Load valid saved framing before rendering.");
  block(sequence && framingState.refresh, "framing", `Update the framing of slot ${framingState.refresh?.slots.join(", ")} before rendering.`);
  block(framingState.dirty, "framing", "Save your unsaved framing changes before rendering.");
  block(framingState.busy, "framing", "Wait for the framing operation to finish.");
  block(motionBusy, "export", "Wait for the camera motion setting to save.");
  const actionSection = blockers[0]?.section ?? "export";
  const actionLabel = blockers[0]?.message ?? (running || starting ? "View rendering progress" : current ? "Play or download your video" : "Review settings and render");
  useEffect(() => { next?.({ section: actionSection, label: actionLabel }); }, [next, actionSection, actionLabel]);
  // Moved slots give captions, framing and color a new revision too, so those are named only when their content differs.
  const keptSlots = (output?.spec.sequence?.slots ?? []).map(s => s.id).filter(id => sequenceState.slots?.some(s => s.id === id));
  const captionsChanged = () => {
    const track = output?.spec.captions;
    return track && captionState.content ? captionContent(track as Track) !== captionState.content : true;
  };
  const framingChanged = () => {
    if (!output?.spec.framing || !framingState.saved) return true;
    const { slots: before = {}, ...was } = editable(output.spec.framing as Choices), { slots: after = {}, ...now } = editable(framingState.saved);
    return JSON.stringify([was, keptSlots.map(id => before[id])]) !== JSON.stringify([now, keptSlots.map(id => after[id])]);
  };
  const colorChanged = () => {
    const settings = output?.spec.grading?.settings;
    if (!settings?.controls || !settings.shot_slots || !grading?.content) return true;
    return colorContent({ mode: settings.mode, controls: settings.controls, shot_slots: settings.shot_slots }, keptSlots) !== colorContent(JSON.parse(grading.content), keptSlots);
  };
  const changed = output ? [
    output.spec.sequence && sequenceState.revision !== null && output.spec.sequence.revision !== sequenceState.revision && "slots",
    grading && (output.spec.grading?.settings.revision ?? 0) !== grading.revision && colorChanged() && "color",
    output.spec.recipe_revision !== revision && revision !== null && "color recipe",
    (output.spec.audio?.revision ?? 0) !== audioState.revision && audioState.revision !== null && "audio",
    (output.spec.captions?.revision ?? 0) !== captionState.revision && captionState.revision !== null && captionsChanged() && "captions",
    (output.spec.framing?.revision ?? 0) !== framingState.revision && framingState.revision !== null && framingChanged() && "framing",
    output.spec.edit_plan && planState?.revision != null && output.spec.edit_plan.revision !== planState.revision && "cut plan",
    output.spec.sequence && motion && (output.spec.camera_motion?.revision ?? 0) !== motion.revision && "camera motion",
  ].filter(Boolean) : [];
  const url = output ? `${apiBase}/api/projects/${encodeURIComponent(projectId)}/outputs/${output.output_id}` : "";
  return <><WorkspaceSurface name="preview"><div className="output-monitor" aria-label="Output monitor">
    <p className="eyebrow">Last exported video</p>
    {output ? <><video key={output.output_id} className="rendered-video" controls playsInline preload="metadata" src={`${url}/video`} aria-label={`Rendered video, recipe revision ${output.spec.recipe_revision}`} />
    <p role="status">{running ? "Rendering replacement…" : outdated ? "Update required · saved settings changed" : "Saved output"} · {output.width} × {output.height} · Captions {output.spec.captions?.enabled ? "on" : "off"}</p><a className="download-link" target="_blank" rel="noreferrer" href={`${url}/download`}>Download MP4</a></> : <p>{operation ? "No exported video yet. Save your settings and render from Export." : error ? "Your last export could not be loaded. Reopen this project to try again." : "Loading your last export…"}</p>}
    <button onClick={() => navigation?.open("export")}>Review & update output</button>
    <p className="hint">Not a live preview. Unsaved edits do not change this video.</p>
    {/* Export shows it beside its Render button instead. */}
    {navigation && navigation.active !== "export" && oldMotion}
    </div></WorkspaceSurface><section className="reference-section" aria-label="Rendered video">
    <h3>Rendered video</h3>
    <p className="panel-scope">Renders your saved settings into a new MP4.</p>
    {navigation && !song && <button onClick={() => navigation.open("style", `preview-${projectId}`)}>Review before/after frame</button>}
    {!song && <label>Render mode <select value={mode} onChange={e => setMode(e.target.value)} disabled={starting || running}>
      <option value="whole">Whole clip (color + saved audio)</option><option value="cuts">Saved cut plan (cuts + color)</option><option value="sequence">Multi-clip sequence (saved slots)</option></select></label>}
    <div className="export-summary" aria-label="Saved export settings">
      <h4>Saved settings for this export</h4>
      <p>{sequence ? `Multi-clip sequence · Revision ${sequenceState.revision ?? "not saved"}` : cuts ? `Saved cut plan · Revision ${planState?.revision ?? "not saved"}` : "Whole clip · Cuts optional"}</p>
      {song && <p>Color: your footage’s own colors (song projects have no reference to match)</p>}
      {grading && !song && <p>Saved color: {colorModes[grading.mode]} · Color revision {grading.revision}</p>}
      {!song && (!grading || grading.mode === "basic") && <p>Color recipe: {revision ? `revision ${revision}` : "not saved"}{savedStrength !== undefined ? ` · Strength ${Math.round(savedStrength * 100)}%` : ""}</p>}
      {savedValues && <p className="hint">Brightness {savedValues.brightness.toFixed(2)} · Contrast {savedValues.contrast.toFixed(2)} · Saturation {savedValues.saturation.toFixed(2)}</p>}
      <p>Saved audio: {audioState.ready ? audioModeLabels[audioState.mode ?? "original"] : "unavailable"} · Revision {audioState.revision ?? "loading"}</p>
      <p>Saved captions: {captionState.enabled ? "enabled" : "disabled"} · Revision {captionState.revision ?? "loading"}</p>
      <p>Saved format: {framingState.ready ? formatLabels[framingState.format ?? "original"] : "loading"}{framingState.dimensions ? ` · ${framingState.dimensions}` : ""}</p>
      {framingState.format && framingState.format !== "original" && <p>Saved fit: {framingState.fit === "automatic" ? "Automatic (per-slot Fill or Fit)" : framingState.fit === "fill" ? "Fill (crop edges)" : "Fit (whole image)"}</p>}
      {!song && <><label><input type="checkbox" checked={motion?.enabled ?? true} disabled={!motion || motionBusy || running} onChange={() => void toggleMotion()} /> Copy camera motion from the reference</label>
      <p className="hint">Zooms, pans and shake per reference shot, applied to multi-clip sequence renders. {motion?.total ? `Measured: ${motion.moving} of ${motion.total} reference shots move.` : "Measured when you generate a video."}{motion?.stale ? " The reference changed since it was measured." : ""}</p></>}
      {motionError && <Banner tone="danger" role="alert">{motionError}</Banner>}
      {(dirty || audioState.dirty || captionState.dirty || framingState.dirty || (cuts && planState?.dirty) || (sequence && sequenceState.dirty)) && <Banner tone="warning" role="status">Unsaved drafts are not included. Save the changes below before rendering.</Banner>}
    </div>
    {blockers.map(({ section, message }) => <Banner tone="warning" key={message} role="status">{message}{navigation && <> <button onClick={() => navigation.open(section)}>Open {sections[section]}</button></>}</Banner>)}
    {(!navigation || navigation.active === "export") && oldMotion}
    <WorkspaceSurface name="footer"><button className="button-primary" disabled={!!blockers.length || starting || running || current}
      onClick={() => void start({ ...(grading ? { expected_grading_revision: grading.revision } : {}), expected_revision: revision, expected_audio_revision: audioState.revision, expected_caption_revision: captionState.revision, expected_framing_revision: framingState.revision, ...(motion?.revision ? { expected_motion_revision: motion.revision } : {}), ...(cuts ? { expected_plan_revision: planState?.revision } : sequence ? { expected_sequence_revision: sequenceState.revision } : {}) })}>{operation?.status === "failed" ? "Retry render" : "Render video"}</button></WorkspaceSurface>
    {running && <Badge state="working" role="status">Rendering saved color settings{operation.spec?.edit_plan ? ` and cut plan revision ${operation.spec.edit_plan.revision}` : ""}… This can take up to five minutes.</Badge>}
    {error && <Banner tone="danger" role="alert">{error}</Banner>}
    {operation?.status === "failed" && <Banner tone="danger" role="alert">{operation.message || "Rendering failed. Retry explicitly."}</Banner>}
    {output && <>
      <Badge state={outdated ? "needs-attention" : "ready"} role="status">{outdated ? "Outdated output" : "Rendered output"}</Badge>
      {output.font_warnings?.map(w => <Banner tone="info" role="note" key={w}>{w}</Banner>)}
      {outdated && <Banner tone="warning">{changed.length ? `Saved ${changed.join(", ")} changed since this output.` : "The saved settings or source no longer match this output."} This output stays playable and downloadable until replacement succeeds.</Banner>}

    </>}
    {!operation && !error && <Badge state="working" role="status">Loading render status…</Badge>}
    <Details><p className="hint">Uses the saved color mode, framing, audio choices and optional captions, with optional saved cuts. No transitions. Use the saved framing preview to inspect a slot; render to check the full video.</p>
      {output && <><p>{output.spec.grading ? `Color revision ${output.spec.grading.settings.revision}` : `Recipe revision ${output.spec.recipe_revision}`} · {output.width} × {output.height} · {output.duration_seconds.toFixed(2)} seconds</p>
      {output.spec.grading && <p>{colorModes[output.spec.grading.settings.mode]} · Color revision {output.spec.grading.settings.revision}</p>}
      <p>{output.spec.sequence ? `Multi-clip sequence revision ${output.spec.sequence.revision} · Saved color mode applied per source` : output.spec.edit_plan ? `Cut plan revision ${output.spec.edit_plan.revision}` : "Whole clip"}</p>
      <p>{audioModeLabels[output.spec.audio?.mode ?? "original"]} · Audio revision {output.spec.audio?.revision ?? 0}</p>
      <p>{formatLabels[output.spec.framing?.format ?? "original"]} · Framing revision {output.spec.framing?.revision ?? 0}</p>
      <p>Captions {output.spec.captions?.enabled ? "enabled" : "disabled"} · Caption revision {output.spec.captions?.revision ?? 0}</p>
      {output.spec.captions?.enabled && <p>{fontLabel(output.spec.captions.font_binding, output.spec.captions.style?.font_origin)} · Reference appearance not automatically verified</p>}</>}</Details>
  </section></>;
}

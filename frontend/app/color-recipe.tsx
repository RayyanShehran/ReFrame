"use client";

import { useEffect, useRef, useState } from "react";
import { WorkspaceSection, useWorkspaceReport, useWorkspaceNavigation } from "./guided-workspace";
import { GradingControls, initialGrading, type GradingState } from "./grading-controls";
import { FramePreview } from "./frame-preview";
import { RenderVideo } from "./render-video";
import { SequenceEditor, emptySequence, type SequenceState } from "./sequence-editor";
import { EditPlan, PlanState } from "./edit-plan";
import { AudioChoices, AudioState } from "./audio-choices";
import { CaptionEditor, CaptionState } from "./caption-editor";
import { FramingControls, FramingState } from "./framing-controls";
import { SlotNotice } from "./slot-notice";
import { Badge, Banner, Details } from "./ui";

type Values = { brightness: number; contrast: number; saturation: number };
type Recipe = { schema_version: 1; suggestion_algorithm_version: string; suggested: Values;
  selected: Values; strength: number; revision: number; updated_at: string; explanations: string[] };
type Result = { status: "empty" | "ready" | "stale"; recipe: Recipe | null; message: string | null; effective: Values | null };
const neutral: Values = { brightness: 0, contrast: 1, saturation: 1 };
const fields = [
  { name: "brightness", label: "Brightness offset", min: -.2, max: .2, step: .01 },
  { name: "contrast", label: "Contrast multiplier", min: .5, max: 1.5, step: .01 },
  { name: "saturation", label: "Saturation multiplier", min: .5, max: 1.5, step: .01 },
] as const;
const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const validNumber = (n: unknown, min: number, max: number) => typeof n === "number" && Number.isFinite(n) && n >= min && n <= max;
function validValues(v: Values | null) { return !!v && fields.every(f => validNumber(v[f.name], f.min, f.max)); }
function parse(data: unknown): Result {
  const result = data as Result;
  if (!result || !["empty", "ready", "stale"].includes(result.status)) throw new Error("Invalid recipe response.");
  if (result.status !== "empty") {
    const r = result.recipe;
    if (!r || r.schema_version !== 1 || typeof r.suggestion_algorithm_version !== "string" ||
      !validValues(r.selected) || !validValues(r.suggested) || !validNumber(r.strength, 0, 1) ||
      !Number.isSafeInteger(r.revision) || r.revision < 1 || typeof r.updated_at !== "string" ||
      !Array.isArray(r.explanations) || !r.explanations.every(x => typeof x === "string") ||
      (result.status === "ready" && !validValues(result.effective))) throw new Error("Invalid recipe response.");
  }
  return result;
}
async function request(projectId: string, signal: AbortSignal, body?: unknown, generate = false): Promise<Result> {
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal.addEventListener("abort", abort, { once: true });
  if (signal.aborted) controller.abort();
  const timer = setTimeout(abort, 10000);
  try {
    const response = await fetch(`${apiBase}/api/projects/${encodeURIComponent(projectId)}/color-recipe${generate ? "/generate" : ""}`, {
      method: body ? "POST" : "GET", signal: controller.signal,
      ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
    });
    const data = await response.json();
    if (!response.ok) throw Object.assign(new Error(data?.error?.message || "Recipe request failed."), { code: data?.error?.code });
    return parse(data);
  } finally { clearTimeout(timer); signal.removeEventListener("abort", abort); }
}

export function ColorRecipe({ projectId, analysesReady, footageDuration = null, sourceKey = "", song = false }: { projectId: string; analysesReady: boolean; footageDuration?: number | null; sourceKey?: string; song?: boolean }) {
  const navigation = useWorkspaceNavigation();
  const [result, setResult] = useState<Result | null>(null);
  const [draft, setDraft] = useState({ selected: neutral, strength: .5 });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmRegenerate, setConfirmRegenerate] = useState(false);
  const [grading, setGrading] = useState<GradingState>(initialGrading);
  const [sequenceState, setSequenceState] = useState<SequenceState>(emptySequence);
  const [planState, setPlanState] = useState<PlanState>({ revision: null, ready: false, dirty: false, busy: false });
  const [audioState, setAudioState] = useState<AudioState>({ revision: null, ready: false, dirty: false, busy: false });
  const [captionState, setCaptionState] = useState<CaptionState>({ revision: null, ready: false, dirty: false, busy: false, enabled: false, mode: null, planRevision: null });
  const [framingState, setFramingState] = useState<FramingState>({ revision: null, ready: false, dirty: false, busy: false });
  const action = useRef<AbortController | null>(null);
  const recipe = result?.recipe;
  const dirty = !!recipe && (fields.some(f => draft.selected[f.name] !== recipe.selected[f.name]) || draft.strength !== recipe.strength);
  useWorkspaceReport("recipe", "style", grading.rematch ? "Needs attention" : grading.mode !== "basic" ? "Ready" : busy ? "Working" : error || result?.status === "stale" ? "Needs attention" : result?.status === "ready" && !dirty ? "Ready" : "Needs input", grading.mode === "basic" && busy ? "Saving or loading recipe…" : undefined, dirty);
  function restore(value: Result) {
    setResult(value); setError(""); setConfirmRegenerate(false);
    if (value.recipe) setDraft({ selected: value.recipe.selected, strength: value.recipe.strength });
  }
  useEffect(() => {
    const controller = new AbortController();
    void request(projectId, controller.signal).then(value => {
      if (!controller.signal.aborted) {
        setResult(value);
        if (value.recipe) setDraft({ selected: value.recipe.selected, strength: value.recipe.strength });
      }
    }).catch(cause => { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Recipe could not be loaded."); });
    return () => { controller.abort(); action.current?.abort(); };
  }, [projectId]);

  async function run(kind: "generate" | "save" | "reload") {
    if (action.current) return;
    const controller = new AbortController(); action.current = controller;
    setBusy(true); setError("");
    const revision = recipe?.revision || 0;
    const body = kind === "generate" ? { expected_revision: revision, replace: !!recipe }
      : kind === "save" ? { expected_revision: revision, ...draft } : undefined;
    try {
      const value = await request(projectId, controller.signal, body, kind === "generate");
      if (!controller.signal.aborted) restore(value);
    } catch (cause) {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error && cause.name !== "AbortError" ? cause.message : "Request timed out. Reload the saved recipe before retrying.");
        if (cause instanceof Error && "code" in cause && cause.code === "recipe_stale") {
          try { const value = await request(projectId, controller.signal); if (!controller.signal.aborted) setResult(value); } catch { /* Keep the saved draft and original safe error. */ }
        }
      }
    } finally { if (action.current === controller) { action.current = null; if (!controller.signal.aborted) setBusy(false); } }
  }

  // Song projects keep their footage colors: no recipe or grading applies, so color is always ready.
  const activeRevision = song ? 0 : grading.mode === "basic" ? recipe?.revision ?? null : 0;
  const activeReady = song || (grading.mode === "basic" ? result?.status === "ready" : grading.ready);
  const activeDirty = grading.dirty || (grading.mode === "basic" && dirty);
  const activeBusy = grading.busy || (grading.mode === "basic" && busy);
  const slotNotice = <SlotNotice color={song ? undefined : grading.rematch} framing={framingState.refresh} busy={grading.busy || framingState.busy} />;
  return <>{!song && <WorkspaceSection section="style">{slotNotice}
    <div className="color-workbench">
    <GradingControls projectId={projectId} sourceKey={sourceKey} analysesReady={analysesReady} sequence={sequenceState} onState={setGrading} />
    <FramePreview key={`preview-${projectId}`} projectId={projectId} duration={footageDuration} grading={grading} revision={activeRevision} recipeReady={activeReady} recipeDirty={activeDirty} recipeBusy={activeBusy} framing={framingState} />
    </div>
    <details open={grading.mode === "basic"}><summary>Basic adjustment recipe</summary><section className="reference-section" aria-label="Color recipe">
    <h3>Color recipe</h3>
    <p className="panel-scope">Brightness, contrast and saturation for Basic mode.</p>
    {!result && !error && <Badge state="working" role="status">Loading recipe…</Badge>}
    {!analysesReady && <p>Prepare valid reference and footage colors before generating or regenerating a suggestion. <button onClick={() => navigation?.open("reference", "prepare-workflow")}>Open preparation</button></p>}
    {error && <Banner tone="danger" role="alert">{error}</Banner>}
    {result?.status === "empty" && <button disabled={busy || !analysesReady} onClick={() => void run("generate")}>Generate suggestion</button>}
    {result?.status === "stale" && <Banner tone="danger" role="alert">{result.message || "Recipe is stale."} Saved settings remain available for inspection; explicit regeneration is required before future rendering.</Banner>}
    {recipe && <>
      <fieldset className="recipe-controls" disabled={busy || result?.status !== "ready"}>
        <legend>Selected settings</legend>
        {fields.map(f => <label key={f.name} htmlFor={`recipe-${projectId}-${f.name}`}>{f.label}: <output>{draft.selected[f.name].toFixed(2)}</output>
          <input id={`recipe-${projectId}-${f.name}`} type="range" min={f.min} max={f.max} step={f.step} value={draft.selected[f.name]}
            onChange={event => setDraft(previous => ({ ...previous, selected: { ...previous.selected, [f.name]: Number(event.target.value) } }))} />
        </label>)}
        <label htmlFor={`recipe-${projectId}-strength`}>Strength: <output>{Math.round(draft.strength * 100)}%</output>
          <input id={`recipe-${projectId}-strength`} type="range" min="0" max="100" step="1" value={Math.round(draft.strength * 100)} onChange={event => setDraft(previous => ({ ...previous, strength: Number(event.target.value) / 100 }))} />
        </label>
        <button className="button-primary" disabled={!dirty} onClick={() => void run("save")}>Save recipe</button>
        <button onClick={() => setDraft({ selected: recipe.suggested, strength: .5 })}>Reset to suggestion</button>
        <button onClick={() => setDraft({ selected: neutral, strength: 0 })}>Reset to neutral</button>
      </fieldset>
      {recipe.explanations.map(note => <Banner tone="info" role="note" key={note}>{note}</Banner>)}
      <button disabled={busy || !analysesReady} onClick={() => setConfirmRegenerate(true)}>Regenerate suggestion</button>
      {confirmRegenerate && <div role="group" aria-label="Confirm recipe replacement"><p>Regeneration replaces the saved recipe and your edits with a new suggestion at 50% strength.</p>
        <button disabled={busy} onClick={() => void run("generate")}>Replace saved recipe</button><button disabled={busy} onClick={() => setConfirmRegenerate(false)}>Cancel regeneration</button>
      </div>}
    </>}
    <button disabled={busy} onClick={() => void run("reload")}>{dirty ? "Discard changes and reload" : "Reload saved recipe"}</button>
    {busy && <Badge state="working" role="status">Saving or loading recipe…</Badge>}
    <Details><p className="hint">Experimental creative settings, not exposure stops, recovered LUTs or a guarantee of matching appearance. White balance is not inferred. Changing these controls does not produce a live video preview. Save, then render to see the result.</p>
      {recipe && <><p role="status">{result?.status === "ready" ? dirty ? "Unsaved changes" : "Recipe saved" : "Stale saved recipe"} · Revision {recipe.revision}</p>
      <p className="hint">Saved {recipe.updated_at} · {recipe.suggestion_algorithm_version}</p></>}</Details>
    </section></details>

    </WorkspaceSection>}<WorkspaceSection section="cuts">{slotNotice}{!song && <details><summary>Single-clip cut plan</summary><EditPlan key={`plan-${projectId}`} projectId={projectId} recipeReady={activeReady && !activeDirty && !activeBusy} onState={setPlanState} /></details>}<SequenceEditor projectId={projectId} onState={setSequenceState} song={song} /></WorkspaceSection>
    <WorkspaceSection section="audio">
    <AudioChoices sourceKey={sourceKey} key={`audio-${projectId}`} projectId={projectId} onState={setAudioState} song={song} /></WorkspaceSection><WorkspaceSection section="captions">
    <CaptionEditor song={song} sourceKey={sourceKey} key={`captions-${projectId}`} projectId={projectId} planState={planState} sequenceState={sequenceState} onState={setCaptionState} appearance={{ gradingRevision: grading.revision, recipeRevision: activeRevision, recipeReady: activeReady, recipeDirty: activeDirty, recipeBusy: activeBusy, framing: framingState }} />
    </WorkspaceSection><WorkspaceSection section="export">
    <div className="export-workbench">{slotNotice}<RenderVideo grading={song ? undefined : grading} savedStrength={grading.mode === "basic" ? recipe?.strength : undefined} savedValues={grading.mode === "basic" ? recipe?.selected : undefined} framingState={framingState} projectId={projectId} revision={activeRevision} recipeReady={activeReady} dirty={activeDirty} busy={activeBusy} planState={planState} sequenceState={sequenceState} audioState={audioState} captionState={captionState} song={song} />
    </div></WorkspaceSection><WorkspaceSection section="framing">{slotNotice}<FramingControls sequence={sequenceState} key={`framing-${projectId}`} projectId={projectId} grading={grading} onState={setFramingState} />
    {song && <FramePreview song key={`preview-${projectId}`} projectId={projectId} duration={footageDuration} grading={{ ...initialGrading, ready: true, choices: sequenceState.choices ?? [], sequenceRevision: sequenceState.revision }} revision={0} recipeReady recipeDirty={false} recipeBusy={false} framing={framingState} />}
  </WorkspaceSection></>;
}

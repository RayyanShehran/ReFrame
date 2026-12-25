"use client";

import { useEffect, useState } from "react";
import { useWorkspaceNavigation } from "./guided-workspace";
import { Badge, Banner, Button } from "./ui";
import { useMediaOperation, type MediaOperation } from "./use-media-operation";

type Summary = { changed: boolean; flashes: number; blurs: number; kept_slots: number; changed_slots: number; needs_footage: number[]; notes: string[] };
type Operation = MediaOperation & { operation_id: string | null; stage?: string | null; summary: Summary | null };
const count = (n: unknown): n is number => Number.isSafeInteger(n) && Number(n) >= 0;
function parse(data: unknown): Operation {
  const o = data as Operation, s = o?.summary;
  if (!o || !["idle", "running", "ready", "failed"].includes(o.status) || (o.status === "ready" && (!s || typeof s.changed !== "boolean" ||
    ![s.flashes, s.blurs, s.kept_slots, s.changed_slots].every(count) || !Array.isArray(s.notes) || !s.notes.every(n => typeof n === "string")))) throw new Error("Invalid re-analysis response.");
  return o;
}
const plural = (n: number, word: string, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;

/** Analyse a finished reference again. `onDone` reloads the editors, which hold the old slots. */
export function ReanalysePacing({ projectId, onDone }: { projectId: string; onDone: () => void }) {
  const { operation, error, starting, start } = useMediaOperation(projectId, "pacing/reanalysis", parse, 240);
  const unsaved = useWorkspaceNavigation()?.unsaved ?? [], dirty = unsaved.length > 0;
  const [confirm, setConfirm] = useState(false);
  // The run seen working here, until its result is in the editors.
  const [watched, setWatched] = useState<string | null>(null);
  const running = operation?.status === "running", summary = operation?.status === "ready" ? operation.summary : null;
  if (running && watched !== operation.operation_id) setWatched(operation.operation_id);
  const pending = !!summary?.changed && watched === operation?.operation_id;
  function load() { setWatched(null); onDone(); }
  useEffect(() => {
    if (!pending || dirty) return;
    // Never over an unsaved draft: then the user loads the new slots with the button below.
    const timer = setTimeout(() => { setWatched(null); onDone(); });
    return () => clearTimeout(timer);
  }, [pending, dirty, onDone]);
  return <div role="group" aria-label="Re-analyse the reference">
    {!confirm && !running && <Button disabled={starting || !operation || pending} onClick={() => setConfirm(true)}>Re-analyse</Button>}
    {!confirm && !running && !summary && <p className="hint">Looks for cuts, flashes and blurs again in the saved reference video, and measures its camera motion again if this project has it. Nothing is downloaded.</p>}
    {confirm && <div role="group" aria-label="Confirm re-analysis">
      <p>Analyse the saved reference video again?</p>
      <ul className="list-disc space-y-1 pl-4">
        <li>Kept: your clips, audio, caption text, camera motion on/off choice and finished renders, and every slot whose cuts did not move.</li>
        <li>May reset: where cuts merged or moved, a slot takes the footage and framing of the shot that covers most of it. It can lose its own length and color match, or need footage again.</li>
        <li>Your last render is marked outdated if the slots or the camera motion change, and caption suggestions you have not applied need reading again.</li>
      </ul>
      {dirty && <Banner tone="warning" role="status">Save or discard your unsaved edits in {unsaved.join(", ")} first.</Banner>}
      <div className="flex flex-wrap gap-2"><Button variant="primary" disabled={dirty || starting} onClick={() => { setConfirm(false); void start(); }}>Confirm re-analysis</Button>
      <Button onClick={() => setConfirm(false)}>Cancel</Button></div>
    </div>}
    {running && <Badge state="working" role="status">Re-analysing the reference…{operation.stage && ` ${operation.stage}.`} Your current slots stay in use until it finishes.</Badge>}
    {operation?.status === "failed" && <Banner tone="danger" role="alert">Re-analysis failed: {operation.message || "it could not finish."} Your project was not changed. ({operation.failure_code})</Banner>}
    {error && <Banner tone="danger" role="alert">{error}</Banner>}
    {summary && <div role="status">
      <p>{plural(summary.flashes, "flash", "flashes")} and {plural(summary.blurs, "blur")} found. {!summary.changed ? "The analysis was already up to date, so nothing changed."
        : summary.kept_slots + summary.changed_slots > 0 ? `${plural(summary.kept_slots, "slot")} kept, ${summary.changed_slots} rebuilt.` : ""}</p>
      {summary.notes.length > 0 && <ul className="list-disc pl-4">{summary.notes.map(note => <li key={note}>{note}</li>)}</ul>}
    </div>}
    {pending && dirty && <Banner tone="warning" role="alert">The new slots are saved, but the editors still show the old ones because you have unsaved edits in {unsaved.join(", ")}. Slot and caption edits made on the old slots cannot be saved.
      <Button onClick={load}>Discard unsaved edits and load the new slots</Button></Banner>}
  </div>;
}

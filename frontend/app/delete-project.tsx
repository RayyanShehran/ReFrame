"use client";

import { useId } from "react";
import { Banner, Confirm } from "./ui";

/** The creator in a TikTok link (`@name`), also when TikTok names none. */
export const linkCreator = (url: string) => url.match(/@[^/?#]+/)?.[0];
type Deletable = { name: string; created_at?: string; reference: { canonical_url: string } | null };
/** Tells apart projects that share a name: the reference's creator and the day it was saved. */
export function projectDetail(project: Deletable) {
  const saved = project.created_at ? new Date(project.created_at) : null;
  return [project.reference ? linkCreator(project.reference.canonical_url) ?? "TikTok reference" : "Song",
    saved && !Number.isNaN(saved.getTime()) && `saved ${saved.toLocaleDateString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}`].filter(Boolean).join(" · ");
}
/** The one deletion confirmation, shown under the project's own row. */
export function DeleteProject({ project, busy, error, onConfirm, onCancel }: { project: Deletable; busy: boolean; error: string; onConfirm: () => void; onCancel: () => void }) {
  const title = useId();
  return <Confirm role="dialog" aria-modal="false" aria-labelledby={title} onCancel={() => { if (!busy) onCancel(); }}>
    <h3 id={title}>Delete “{project.name}”?</h3>
    <p className="hint">{projectDetail(project)}</p>
    <p>This removes the saved project, its reference or song, uploaded clips and finished videos from this computer. It cannot be undone.</p>
    <button disabled={busy} onClick={onConfirm}>{busy ? "Deleting…" : "Confirm delete"}</button>
    <button disabled={busy} onClick={onCancel}>Cancel deletion</button>
    {error && <Banner tone="danger" role="alert">{error}</Banner>}
  </Confirm>;
}

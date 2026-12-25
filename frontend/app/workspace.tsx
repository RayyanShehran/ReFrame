"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { AppHeader } from "./app-header";
import { ClipLibrary } from "./clip-library";
import { parseClipDetails, type ClipDetails } from "./clip-upload";
import { ReferenceSelection } from "./reference-selection";
import { GuidedWorkspace, WorkspaceSection, useWorkspaceReport, type Section } from "./guided-workspace";
import { ProjectColors } from "./project-colors";
import { DeleteProject, linkCreator } from "./delete-project";
import { Details } from "./ui";

type Project = {
  id: string; name: string; created_at: string; updated_at: string;
  // Song projects have no reference; every other project keeps its reference snapshot.
  kind: "reference" | "song";
  reference: { canonical_url: string; title: string | null; author_name: string | null } | null;
  reference_inspected_at: string; status: "active" | "deleting";
  clip_status: "empty" | "staging" | "validated" | "ready" | "unavailable";
  clip: ClipDetails | null;
};
const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

async function request(path: string, signal: AbortSignal, options: RequestInit = {}): Promise<unknown> {
  const controller = new AbortController();
  const abort = () => { controller.abort(); clearTimeout(timer); };
  const timer = setTimeout(abort, 20000);
  signal.addEventListener("abort", abort, { once: true });
  if (signal.aborted) controller.abort();
  try {
    const response = await fetch(`${apiBase}/api/projects${path}`, { ...options, signal: controller.signal });
    if (response.status === 204) return null;
    const data = await response.json();
    if (!response.ok) throw new Error(data?.error?.message || "Project request failed. Please retry.");
    return data;
  } catch (cause) {
    if (controller.signal.aborted && !signal.aborted) throw new Error("Project request took too long. Please retry.");
    throw cause;
  } finally { clearTimeout(timer); signal.removeEventListener("abort", abort); }
}

function project(data: unknown): Project {
  const song = typeof data === "object" && data !== null && "kind" in data && data.kind === "song";
  if (song && "reference" in data && data.reference === null && "id" in data && typeof data.id === "string" &&
      "name" in data && typeof data.name === "string" && "clip_status" in data && ["empty", "staging", "validated", "ready", "unavailable"].includes(String(data.clip_status)) &&
      "status" in data && ["active", "deleting"].includes(String(data.status)) && "clip" in data && "updated_at" in data && typeof data.updated_at === "string")
    return { ...data, kind: "song", clip: data.clip_status === "ready" ? parseClipDetails(data.clip, true) : null } as Project;
  if (typeof data !== "object" || data === null || !("id" in data) || typeof data.id !== "string" || ("kind" in data && data.kind !== "reference") ||
      !("name" in data) || typeof data.name !== "string" || !("reference" in data) || !data.reference ||
      !("clip_status" in data) || !["empty", "staging", "validated", "ready", "unavailable"].includes(String(data.clip_status)) ||
      !("status" in data) || !["active", "deleting"].includes(String(data.status)) ||
      typeof data.reference !== "object" || !("canonical_url" in data.reference) || typeof data.reference.canonical_url !== "string" ||
      !("title" in data.reference) || (data.reference.title !== null && typeof data.reference.title !== "string") ||
      !("author_name" in data.reference) || (data.reference.author_name !== null && typeof data.reference.author_name !== "string") ||
      !("clip" in data) || !("reference_inspected_at" in data) || typeof data.reference_inspected_at !== "string") throw new Error("Invalid saved project response.");
  return { ...data, kind: "reference", clip: data.clip_status === "ready" ? parseClipDetails(data.clip, true) : null } as Project;
}

function ProposalDraftStatus({ dirty, issues }: { dirty: boolean; issues: number }) {
  useWorkspaceReport("caption-proposal", "captions", dirty ? "Needs input" : issues ? "Needs attention" : "Ready", undefined, dirty);
  return null;
}

export function Workspace({ onProjectChange, onDeleted, onCaptionReviewTarget, headerMenuTarget = null, headerActionTarget = null, captionReviewDirty = false, captionReviewIssues = 0, onSection, onRendered, generated }: { generated?: number; onRendered?: () => void; onSection?: (section: Section) => void; onProjectChange?: (id: string | null) => void; onDeleted?: (id: string) => void; onCaptionReviewTarget?: (node: HTMLDivElement | null) => void; headerMenuTarget?: HTMLElement | null; headerActionTarget?: HTMLElement | null; captionReviewDirty?: boolean; captionReviewIssues?: number } = {}) {
  const [projectId, setProjectId] = useState<string | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [current, setCurrent] = useState<Project | null>(null);
  const [referenceUrl, setReferenceUrl] = useState<string | null>(null);
  const [name, setName] = useState("");
  // The same start choice as the main create screen: a TikTok reference, or a song added in the Song section.
  const [kind, setKind] = useState<"reference" | "song">("reference");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const [newVersion, setNewVersion] = useState(0);
  const [deleting, setDeleting] = useState<Project | null>(null);
  const mutation = useRef<AbortController | null>(null);
  const generation = useRef(0);

  // Inside the automatic maker, Back and Forward are its job: this editor is remounted for another
  // project, and must keep its drafts when Back only closes Customize.
  const embedded = !!onProjectChange;
  useEffect(() => {
    const restore = () => {
      generation.current++; mutation.current?.abort(); mutation.current = null;
      setBusy(false); setCurrent(null); setDeleting(null); setError("");
      setRevision((value) => value + 1);
      setProjectId(new URLSearchParams(window.location.search).get("project"));
    };
    restore();
    if (!embedded) window.addEventListener("popstate", restore);
    const generationRef = generation;
    return () => { window.removeEventListener("popstate", restore); mutation.current?.abort(); generationRef.current++; };
  }, [embedded]);

  useEffect(() => {
    const controller = new AbortController();
    const version = generation.current;
    let live = true;
    (async () => {
      try {
        const data = await request("", controller.signal);
        if (!Array.isArray(data)) throw new Error("Invalid project list response.");
        if (live && generation.current === version) setProjects(data.map(project));
        if (projectId) {
          const saved = project(await request(`/${encodeURIComponent(projectId)}`, controller.signal));
          if (live && generation.current === version) setCurrent(saved);
        }
      } catch (cause) { if (live && generation.current === version) setError(cause instanceof Error ? cause.message : "Could not open projects."); }
      finally { if (live) setLoading(false); }
    })();
    return () => { live = false; controller.abort(); };
  }, [projectId, revision]);

  // Projects deleted outside this editor while it was closed leave its menu when it opens again.
  useEffect(() => {
    if (!headerMenuTarget) return;
    const controller = new AbortController();
    void request("", controller.signal).then(data => { if (!controller.signal.aborted && Array.isArray(data)) setProjects(data.map(project)); }).catch(() => {});
    return () => controller.abort();
  }, [headerMenuTarget]);

  function open(id: string | null) {
    if (onProjectChange) { onProjectChange(id); return; }
    generation.current++; mutation.current?.abort(); mutation.current = null;
    setCurrent(null); setError(""); setBusy(false); setDeleting(null); setReferenceUrl(null);
    setLoading(true); setRevision((value) => value + 1);
    if (!id) setNewVersion((value) => value + 1);
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("project", id); else url.searchParams.delete("project");
    window.history.pushState(null, "", url);
    setProjectId(id);
  }

  async function mutate(path: string, options: RequestInit, after: (data: unknown) => void) {
    if (mutation.current) return;
    const controller = new AbortController();
    mutation.current = controller;
    const version = generation.current;
    setBusy(true); setError("");
    try {
      const data = await request(path, controller.signal, options);
      if (generation.current === version) { after(data); setRevision((value) => value + 1); }
    } catch (cause) {
      if (generation.current === version) { setError(cause instanceof Error ? cause.message : "Project request failed."); setRevision((value) => value + 1); }
    } finally {
      if (mutation.current === controller) mutation.current = null;
      if (generation.current === version) setBusy(false);
    }
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (kind === "reference" && !referenceUrl) return;
    const body = kind === "song" ? { name, kind: "song" } : { name, reference_url: referenceUrl };
    void mutate("", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, (data) => open(project(data).id));
  }

  const switcher = <details className="project-switcher" open={!projectId}>
    <summary><span>Saved projects</span><span className="project-count">{projects.length} / 10</span></summary>
    <section className="reference-section" aria-labelledby="projects-title">
      <h2 id="projects-title">Saved projects</h2>
      <p className="hint">Single-user local storage · Up to 10 projects · One reference and up to 10 footage clips each</p>
      <button className="clear-clip button-primary" onClick={() => open(null)}>New project</button>
      <ul className="project-list">{projects.map((saved) => <li key={saved.id}>
        <span>{saved.name}{saved.status === "deleting" ? " — deletion incomplete" : ""}</span>
        <button onClick={() => open(saved.id)}>Open {saved.name}</button>
        <button disabled={busy} onClick={() => { setError(""); setDeleting(saved); }}>Delete {saved.name}</button>
        {deleting?.id === saved.id && <DeleteProject project={saved} busy={busy} error={error} onCancel={() => setDeleting(null)}
          onConfirm={() => void mutate(`/${saved.id}`, { method: "DELETE" }, () => { setDeleting(null); if (onDeleted) onDeleted(saved.id); else if (projectId === saved.id) open(null); })} />}
      </li>)}</ul>
      {loading && <p role="status">Loading projects…</p>}
      {error && !deleting && <p role="alert" className="error">{error}</p>}
    </section></details>;

  return <>
    {/* Inside the automatic maker its header shows this menu; on its own, the workspace has its own header. */}
    {onProjectChange ? headerMenuTarget ? createPortal(switcher, headerMenuTarget) : switcher
      : <AppHeader project={current?.name ?? (projectId ? "Opening project…" : "Local video workspace")} menu={switcher} />}
    {!projectId && <section className="hero" aria-labelledby="hero-title">
      <p className="eyebrow">Your reference. Your footage.</p>
      <h1 id="hero-title">Make the edit <em>your own.</em></h1>
      <p className="intro">Bring a reference look to your footage. Shape the colors, cuts and captions, then export your video.</p>
    </section>}
    {!projectId && <>
      <fieldset className="create-kind" disabled={busy}><legend>Start from</legend>
        <label><input type="radio" name="workspace-kind" checked={kind === "reference"} onChange={() => setKind("reference")} /> A TikTok reference</label>
        <label><input type="radio" name="workspace-kind" checked={kind === "song"} onChange={() => setKind("song")} /> A song</label>
      </fieldset>
      {kind === "song" && <p className="hint">A song project: add the song and your clips in its Song and Media sections. Its beats set the cuts.</p>}
      {kind === "reference" && <ReferenceSelection key={newVersion} onSelectedChange={(id, url) => {
        if (mutation.current) { generation.current++; mutation.current.abort(); mutation.current = null; setBusy(false); }
        setReferenceUrl(id && url ? url : null);
      }} />}
      {(kind === "song" || referenceUrl) && <form className="reference-section" onSubmit={create}>
        <label htmlFor="project-name">Project name</label>
        <div className="reference-form-row"><input id="project-name" value={name} onChange={(event) => setName(event.target.value)} minLength={1} maxLength={80} required />
          <button className="button-primary" disabled={busy || !name.trim()} type="submit">{busy ? "Creating…" : "Create project"}</button></div>
      </form>}
    </>}
    {current && <section className="footage-section" aria-label="Saved project workspace">
      <div className="project-heading"><p className="eyebrow">Editing workspace</p><h1>{current.name}</h1></div>
      <GuidedWorkspace key={current.id} song={current.kind === "song"} hasFootage={current.clip_status === "ready"} footageUnavailable={!["empty", "ready"].includes(current.clip_status)} headerStatusTarget={headerMenuTarget} headerActionTarget={headerActionTarget} onSection={onSection} onRendered={onRendered}>
      <ProposalDraftStatus dirty={captionReviewDirty} issues={captionReviewIssues} />
      {current.reference && <WorkspaceSection section="reference"><div className="reference-card"><h3>{current.reference.title || "TikTok reference"}</h3>
        <p className="panel-scope">Creator: {current.reference.author_name || linkCreator(current.reference.canonical_url) || "Unavailable"}</p>
        <a href={current.reference.canonical_url} target="_blank" rel="noreferrer">Open reference on TikTok</a>
        <Details><p className="hint">Saved metadata snapshot from {current.reference_inspected_at}. The reference is fixed for this project.</p></Details>
      </div></WorkspaceSection>}
      {current.status === "active" && <ProjectColors key={current.id} projectId={current.id} hasFootage={current.clip_status === "ready"} footageDuration={current.clip?.duration_seconds ?? null} libraryKey={current.updated_at} song={current.kind === "song"} generated={generated} />}
      <WorkspaceSection section="captions"><div ref={onCaptionReviewTarget} /></WorkspaceSection>
      <WorkspaceSection section="footage">{current.status === "deleting" ? <p role="alert">Deletion is incomplete. Retry deletion from the project list.</p> :
        current.clip_status === "empty" || current.clip_status === "ready" ?
          null :
          <p role="alert">{current.clip_status === "unavailable" ? "Saved media is unavailable or corrupt. Delete this project and create a new one." : "A clip save is incomplete. Reopen after the operation finishes; restart the backend if it was interrupted."}</p>}<ClipLibrary projectId={current.id} sourceKey={current.updated_at} initialDetails={current.clip} showOriginal={["empty", "ready"].includes(current.clip_status)} onSaved={() => setRevision(v => v + 1)} /></WorkspaceSection>
      </GuidedWorkspace>
    </section>}
  </>;
}

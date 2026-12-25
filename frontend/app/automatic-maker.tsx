"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiBase, ClipColorWarning, clipRequest, footageRejection, readLibrary, type Library } from "./clip-library";
import { FootagePicker } from "./clip-upload";
import { useMediaOperation, type MediaOperation } from "./use-media-operation";
import { AutomaticCaptionReview, type CaptionReview } from "./automatic-caption-review";
import { Workspace } from "./workspace";
import { AppHeader } from "./app-header";
import { addressSection, type Section } from "./guided-workspace";
import { DeleteProject, linkCreator, projectDetail } from "./delete-project";
import { Badge, Banner, Button, ProgressSteps } from "./ui";
import { fetchReference } from "./reference-selection";
import { songTypes } from "./song-panel";

const MiB = 1024 * 1024;
// The stage strings generation reports, in order (backend generation.STAGES and SONG_STAGES).
const STAGES = ["Reading reference", "Choosing your clips", "Matching the look", "Recreating captions", "Rendering"] as const;
const SONG_STAGES = ["Finding the beats", "Choosing your clips", "Reading lyrics", "Rendering"] as const;

type Options = { audio: "reference" | "original" | "mix" | "mute"; captions: "reference" | "output_audio" | "off"; allow_reused_ranges: boolean; matching_mode?: "subject_aware" | "measurements" };
type Generation = MediaOperation & { project_id: string; revision: number; operation_id: string | null; stage: string | null; output_id: string | null; notices: string[]; options: Options | null; caption_review?: CaptionReview | null };
type Item = { id: string; file: File; url: string; status: "pending" | "uploading" | "failed"; progress: number; error: string };
type SavedProject = { id: string; name: string; kind?: "reference" | "song"; reference: { canonical_url: string } | null; status?: "active" | "deleting"; created_at?: string };
function parse(value: unknown): Generation {
  const g = value as Generation;
  if (!g || typeof g.project_id !== "string" || !Number.isSafeInteger(g.revision) || g.revision < 0 || !["idle", "running", "ready", "failed"].includes(g.status) || !Array.isArray(g.notices) || g.notices.length > 30 || g.notices.some(n => typeof n !== "string" || n.length > 2000)) throw new Error("Generation status could not be read.");
  if (g.caption_review && (!Array.isArray(g.caption_review.cues) || g.caption_review.cues.length > 200 || g.caption_review.cues.some(c => !Number.isFinite(c.start) || !Number.isFinite(c.end) || c.start < 0 || c.end <= c.start || typeof c.text !== "string" || c.text.length > 200))) throw new Error("Detected caption review could not be read.");
  return g;
}
type Rendered = MediaOperation & { output: { output_id: string; spec?: { sequence?: { music?: { fallback_seconds?: number | null } | null } | null } } | null };
function parseRender(value: unknown): Rendered {
  const r = value as Rendered | null, status = r?.status && ["running", "ready", "failed"].includes(r.status) ? r.status : "idle";
  return { status, message: r?.message ?? null, failure_code: r?.failure_code ?? null, output: r?.output?.output_id ? r.output : null };
}
/** Reads the project's newest video, and follows a running render to its end. Generate's record
 * cannot tell: it keeps naming the video it made, whose file a render in Customize replaces. */
function NewestVideo({ projectId, onVideo }: { projectId: string; onVideo: (output: Rendered["output"]) => void }) {
  const { operation } = useMediaOperation(projectId, "render", parseRender, 360);
  useEffect(() => { if (operation) onVideo(operation.output); }, [operation, onVideo]);
  return null;
}
async function request(path: string, signal: AbortSignal, body?: unknown, method = body ? "POST" : "GET") {
  const response = await fetch(`${apiBase}/api/projects${path}`, { signal, method, ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}) });
  if (response.status === 204) return null;
  const value = await response.json();
  if (!response.ok) throw Object.assign(new Error(value?.error?.message || "Request failed. Retry explicitly."), { code: value?.error?.code });
  return value;
}
function upload(projectId: string, file: File, signal: AbortSignal, progress: (value: number) => void): Promise<Library> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest(), body = new FormData(); body.append("file", file);
    const abort = () => xhr.abort(); signal.addEventListener("abort", abort, { once: true });
    const finish = () => signal.removeEventListener("abort", abort);
    xhr.open("POST", `${apiBase}/api/projects/${encodeURIComponent(projectId)}/clips`); xhr.timeout = 35000;
    xhr.upload.onprogress = e => { if (e.lengthComputable) progress(Math.round(e.loaded / e.total * 100)); };
    xhr.onload = () => { finish(); try { const data = JSON.parse(xhr.responseText); if (xhr.status < 200 || xhr.status >= 300) throw new Error(data?.error?.message || "Upload failed."); resolve(readLibrary(data)); } catch (error) { reject(error); } };
    xhr.onerror = xhr.ontimeout = () => { finish(); reject(new Error("Upload interrupted. Check saved clips before retrying.")); };
    xhr.onabort = () => { finish(); reject(new DOMException("Upload stopped", "AbortError")); };
    if (signal.aborted) { finish(); reject(new DOMException("Upload stopped", "AbortError")); return; }
    xhr.send(body);
  });
}
/** Put Customize's open section in the address, or take it out when Customize is closed. */
function setAddress(section: Section | null, method: "pushState" | "replaceState") {
  const url = new URL(window.location.href);
  if (section) url.searchParams.set("edit", section); else url.searchParams.delete("edit");
  window.history[method](null, "", url);
}
export function AutomaticMaker() {
  const [projectId, setProjectId] = useState<string | null>(null), [projects, setProjects] = useState<SavedProject[]>([]);
  const [link, setLink] = useState(""), [audio, setAudio] = useState<Options["audio"]>("reference"), [captionMode, setCaptionMode] = useState<Options["captions"]>("reference");
  const [library, setLibrary] = useState<Library | null>(null), [queue, setQueue] = useState<Item[]>([]);
  // Local pictures of the clips uploaded on this page, by saved clip id.
  const [thumbnails, setThumbnails] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false), [error, setError] = useState(""), [customize, setCustomize] = useState(false);
  const [allowReuse, setAllowReuse] = useState(false), [replace, setReplace] = useState(false), [needsReplace, setNeedsReplace] = useState(false);
  const [customizeMounted, setCustomizeMounted] = useState(false), [acceptPartial, setAcceptPartial] = useState(false);
  const [reviewTarget, setReviewTarget] = useState<HTMLDivElement | null>(null), [menuTarget, setMenuTarget] = useState<HTMLDivElement | null>(null), [actionTarget, setActionTarget] = useState<HTMLDivElement | null>(null);
  const [reviewDirty, setReviewDirty] = useState(false), [replaceVerified, setReplaceVerified] = useState(false);
  const [video, setVideo] = useState<Rendered["output"]>(null), outputId = video?.output_id ?? null;
  // Counts what can have changed the newest video, to read it again.
  const [renders, setRenders] = useState(0);
  // Counts the Generate runs that ended while this page was open; an open editor loads their result.
  const [generated, setGenerated] = useState(0), generating = useRef(false);
  const onRendered = useCallback(() => setRenders(value => value + 1), []);
  // Seconds between cuts of the shown song video when its song had no clear beat.
  const grid = video?.spec?.sequence?.music?.fallback_seconds;
  // Song projects (kind "song") cut to an uploaded song instead of a reference.
  const [kind, setKind] = useState<"reference" | "song">("reference"), [songFile, setSongFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<{ url: string; state: "checking" | "ready" | "failed"; title?: string | null; author?: string | null } | null>(null);
  // `error` belongs to the Generate button and shows beside it; `pageError` is about opening a project.
  const [pageError, setPageError] = useState(""), [atLimit, setAtLimit] = useState(false);
  const [deleting, setDeleting] = useState<SavedProject | null>(null), [removing, setRemoving] = useState(false), [deleteError, setDeleteError] = useState("");
  const menu = useRef<HTMLDetailsElement>(null), errorNode = useRef<HTMLDivElement>(null);
  // What to bring into view next after Generate: the progress, then its result or failure. Each once.
  const follow = useRef<"progress" | "outcome" | null>(null), progressNode = useRef<HTMLElement>(null), resultNode = useRef<HTMLElement>(null), statusNode = useRef<HTMLElement>(null);
  const items = useRef<Item[]>([]), action = useRef<AbortController | null>(null), currentId = useRef<string | null>(null);
  const urls = useRef(new Set<string>());
  const generation = useMediaOperation(projectId ?? "", "generation", parse, 1200);
  const operation = generation.operation?.project_id === projectId ? generation.operation : null;
  const running = busy || operation?.status === "running";
  // The section the editor shows, also while Customize is closed; null until the editor has loaded.
  const section = useRef<Section | null>(null);
  const onSection = useCallback((value: Section) => { section.current = value; if (addressSection()) setAddress(value, "replaceState"); }, []);
  function showCustomize(value: boolean) {
    if (value) setCustomizeMounted(true);
    setCustomize(value); setAddress(value ? section.current ?? "cuts" : null, "pushState");
  }
  function update(value: Item[]) { items.current = value; setQueue(value); }
  function mark(id: string, values: Partial<Item>) { update(items.current.map(item => item.id === id ? { ...item, ...values } : item)); }
  function files(selected: File[]) {
    if (running) return;
    let count = library?.clips.length ?? 0, bytes = library?.total_bytes ?? 0;
    for (const item of items.current) if (item.status === "pending") { count++; bytes += item.file.size; }
    update([...items.current, ...selected.slice(0, 30).map(file => {
      const rejected = footageRejection(file, count, bytes), url = rejected ? "" : URL.createObjectURL(file);
      if (!rejected) { count++; bytes += file.size; urls.current.add(url); }
      return { id: crypto.randomUUID(), file, url, status: rejected ? "failed" as const : "pending" as const, progress: 0, error: rejected };
    })]);
    if (selected.length > 30) setError("Select at most 30 files at a time; only 10 clips can be saved.");
  }
  /** `gone`: the open project no longer exists, so there is nothing to cancel or to go back to. */
  async function open(id: string | null, changeHistory = true, gone = false) {
    action.current?.abort(); action.current = null;
    const old = currentId.current;
    if (old && old !== id && !gone) {
      try { await request(`/${encodeURIComponent(old)}/generation/cancel`, AbortSignal.timeout(10000), {}); }
      catch { setPageError("Could not confirm cancellation. Retry before switching projects."); return; }
    }
    follow.current = null; generating.current = false; section.current = null; currentId.current = id; setProjectId(id); setLibrary(null); setVideo(null); onRendered(); setCustomize(false); setCustomizeMounted(false); setBusy(false); setError(""); setPageError(""); setAtLimit(false); setReplace(false); setNeedsReplace(false); setAcceptPartial(false); setReviewDirty(false); setReplaceVerified(false);
    for (const url of urls.current) URL.revokeObjectURL(url); urls.current.clear(); update([]); setThumbnails({});
    if (changeHistory) { const url = new URL(window.location.href); if (id) url.searchParams.set("project", id); else url.searchParams.delete("project"); url.searchParams.delete("edit"); window.history[gone ? "replaceState" : "pushState"](null, "", url); }
    if (!id) { setLink(""); setAudio("reference"); setCaptionMode("reference"); setKind("reference"); setSongFile(null); return; }
    try {
      const [saved, retained] = await Promise.all([request(`/${id}`, AbortSignal.timeout(10000)), clipRequest(id, "/clips")]);
      if (currentId.current !== id) return;
      setKind(saved.kind === "song" ? "song" : "reference"); setLink(saved.reference?.canonical_url ?? ""); setLibrary(readLibrary(retained));
      if (addressSection()) { setCustomizeMounted(true); setCustomize(true); }
    } catch (cause) {
      if (currentId.current !== id) return;
      if (cause instanceof Error && "code" in cause && cause.code === "project_not_found") void open(null, true, true);
      setPageError(cause instanceof Error ? cause.message : "Project could not be opened.");
    }
  }
  /** A project was deleted here or in Customize: only the open one clears the screen. */
  function forget(id: string) {
    setProjects(all => all.filter(p => p.id !== id));
    if (currentId.current === id) void open(null, true, true);
  }
  async function remove(project: SavedProject) {
    setRemoving(true); setDeleteError("");
    try {
      await request(`/${project.id}`, AbortSignal.timeout(60000), undefined, "DELETE");
      setDeleting(null); forget(project.id);
    } catch (cause) {
      setDeleteError(cause instanceof Error && cause.name !== "TimeoutError" ? cause.message : "Deletion is taking too long. Reload the page to check before retrying.");
      void request("", AbortSignal.timeout(10000)).then(setProjects).catch(() => {});
    } finally { setRemoving(false); }
  }
  useEffect(() => {
    const controller = new AbortController();
    void request("", controller.signal).then(value => { if (!controller.signal.aborted) setProjects(value); }).catch(() => {});
    const id = new URLSearchParams(window.location.search).get("project");
    void Promise.resolve().then(() => { if (!controller.signal.aborted) return open(id, false); });
    const restore = () => {
      const id = new URLSearchParams(window.location.search).get("project"), shown = addressSection();
      if (!id || id !== currentId.current) { void open(id, false); return; }
      // The same project: Back or Forward only closed or opened Customize, which keeps its drafts.
      if (shown) { setCustomizeMounted(true); setAddress(section.current ?? shown, "replaceState"); }
      setCustomize(!!shown);
    };
    window.addEventListener("popstate", restore);
    const ownedUrls = urls.current;
    return () => { controller.abort(); action.current?.abort(); window.removeEventListener("popstate", restore); for (const url of ownedUrls) URL.revokeObjectURL(url); };
    // Opening a project is an explicit action; this effect only initializes browser history.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!operation) return;
    // Hydrate local drafts from persisted server status on restore or a completed operation.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (operation.options) { setAudio(operation.options.audio); setCaptionMode(operation.options.captions); setAllowReuse(operation.options.allow_reused_ranges); }
    // Generate finished on this page: its video is the newest until the project is read again below.
    if (operation.output_id && follow.current) setVideo({ output_id: operation.output_id });
    if (generating.current && operation.status !== "running") setGenerated(value => value + 1);
    generating.current = operation.status === "running";
  }, [operation?.revision, operation?.status, operation?.output_id]); // eslint-disable-line react-hooks/exhaustive-deps
  // Optional title/creator preview for a new project's link: debounced, aborted on any change and
  // shown only for the link it was fetched for. A failure is a hint; it never blocks Generate.
  const previewUrl = !projectId && !running && kind === "reference" && /^https:\/\/([a-z0-9-]+\.)*tiktok\.com\//i.test(link.trim()) ? link.trim() : "";
  useEffect(() => {
    if (!previewUrl) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setPreview({ url: previewUrl, state: "checking" });
      fetchReference(previewUrl, controller.signal)
        .then(details => setPreview({ url: previewUrl, state: "ready", title: details.title, author: details.author_name || linkCreator(details.canonical_url) }))
        .catch(() => { if (!controller.signal.aborted) setPreview({ url: previewUrl, state: "failed" }); });
    }, 500);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [previewUrl]);
  useEffect(() => {
    if (!follow.current) return;
    const running = operation?.status === "running";
    if (running && follow.current === "outcome") return;
    const node = running ? progressNode.current : operation?.status === "failed" ? statusNode.current : operation?.output_id === outputId ? resultNode.current : null;
    if (!node) return;
    follow.current = running ? "outcome" : null;
    node.scrollIntoView?.({ block: "start", behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [operation?.revision, operation?.status, operation?.output_id, outputId]);
  // Beside the button that was pressed; only scrolls when a recovery button elsewhere was used.
  useEffect(() => { if (error) errorNode.current?.scrollIntoView?.({ block: "nearest" }); }, [error]);
  const shownPreview = preview && preview.url === previewUrl ? preview : null;
  async function generate(matchingMode: "subject_aware" | "measurements" = operation?.options?.matching_mode ?? "subject_aware", captions = captionMode, partial = false, audioMode = audio) {
    if (action.current || running || reviewDirty || (!projectId && (song ? !songFile : !link.trim()))) return;
    const controller = new AbortController(); action.current = controller; setBusy(true); setError(""); setAtLimit(false);
    try {
      let id = projectId;
      if (!id) id = song ? await newSongProject(controller) : await newProject(controller);
      if (!id) return;
      // A song's subtitles are read from the song itself ("output_audio"), or off.
      if (song) captions = captions === "off" ? "off" : "output_audio";
      if (!await saveClips(id!, controller)) return;
      await request(`/${id}/generation`, controller.signal, { expected_revision: operation?.revision ?? 0, audio: audioMode, captions, allow_reused_ranges: allowReuse, replace_customized: replace, matching_mode: matchingMode, accept_partial_captions: partial, replace_verified_captions: replaceVerified });
      follow.current = "progress";
      generation.refresh(); setNeedsReplace(false); setReplace(false); setAcceptPartial(false); setReviewDirty(false); setReplaceVerified(false);
    } catch (cause) { if (!controller.signal.aborted) { setError(cause instanceof Error ? cause.message : "Generation failed."); if (cause instanceof Error && "code" in cause && cause.code === "generation_replace_required") setNeedsReplace(true); } }
    finally { if (action.current === controller) { action.current = null; setBusy(false); } }
  }
  /** Upload the waiting clips in order. False when stopped; throws when a clip failed or none are saved. */
  async function saveClips(id: string, controller: AbortController) {
    let retained = readLibrary(await clipRequest(id, "/clips", undefined, controller.signal)); setLibrary(retained);
    while (!controller.signal.aborted) {
      const item = items.current.find(item => item.status === "pending"); if (!item) break;
      const rejected = footageRejection(item.file, retained.clips.length, retained.total_bytes);
      if (rejected) { mark(item.id, { status: "failed", error: rejected }); continue; }
      mark(item.id, { status: "uploading", progress: 0 });
      const known = new Set(retained.clips.map(c => c.id));
      try { retained = await upload(id, item.file, controller.signal, value => mark(item.id, { progress: value })); if (controller.signal.aborted) return false; 
        // The saved clip replaces its queue entry and keeps its picture.
        const clip = retained.clips.find(c => !known.has(c.id)); if (clip) setThumbnails(all => ({ ...all, [clip.id]: item.url }));
        update(items.current.filter(value => value.id !== item.id)); setLibrary(retained); }
      catch (cause) { if (controller.signal.aborted) return false; mark(item.id, { status: "failed", error: cause instanceof Error ? cause.message : "Upload failed." }); }
    }
    if (controller.signal.aborted || currentId.current !== id) return false;
    if (items.current.some(item => item.status === "failed")) throw new Error("Some files could not be uploaded. Retry/remove them; successful clips remain saved.");
    if (!retained.clips.length) throw new Error("Choose at least one MP4 or MOV clip.");
    return true;
  }
  /** Create the project and point the address at it; null when stopped. */
  async function newProject(controller: AbortController, body: unknown = { name: "My ReFrame video", reference_url: link.trim() }): Promise<string | null> {
    const saved = await request("", controller.signal, body).catch(cause => { setAtLimit(cause.code === "project_limit"); throw cause; });
    if (controller.signal.aborted) return null;
    currentId.current = saved.id; setProjectId(saved.id); setProjects(all => [saved, ...all]);
    const url = new URL(window.location.href); url.searchParams.set("project", saved.id); window.history.replaceState(null, "", url);
    return saved.id;
  }
  /** A new song project with its song saved; null when stopped. */
  async function newSongProject(controller: AbortController) {
    const id = await newProject(controller, { name: "My song video", kind: "song" });
    if (!id) return null;
    const body = new FormData(); body.append("file", songFile!);
    await clipRequest(id, "/song", body, controller.signal);
    return controller.signal.aborted ? null : id;
  }
  /** A song project: create it, save the song and clips, then open Customize to trim, cut and render by hand. */
  async function createSong() {
    if (action.current || running || (!projectId && !songFile)) return;
    const controller = new AbortController(); action.current = controller; setBusy(true); setError("");
    try {
      const id = projectId ?? await newSongProject(controller);
      if (!id) return;
      if (!await saveClips(id, controller)) return;
      showCustomize(true);
    } catch (cause) { if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "The song project could not be saved."); }
    finally { if (action.current === controller) { action.current = null; setBusy(false); } }
  }
  const song = kind === "song";
  const projectName = projects.find(p => p.id === projectId)?.name || "Your project";
  // Usage counts saved clips plus files still waiting to upload, as footageRejection does.
  const waiting = queue.filter(item => item.status === "pending" || item.status === "uploading");
  const usage = `${(library?.clips.length ?? 0) + waiting.length} of ${library?.max_clips ?? 10} · ${(((library?.total_bytes ?? 0) + waiting.reduce((sum, item) => sum + item.file.size, 0)) / MiB).toFixed(1)} of ${Math.round((library?.max_bytes ?? 500 * MiB) / MiB)} MiB`;
  // One Generate button: at the card's foot before a result exists, in the result's action row after.
  const showResult = !!outputId && !!projectId;
  const confirmations = <>
    {(operation?.failure_code === "footage_shortage" || allowReuse) && <label><input type="checkbox" checked={allowReuse} disabled={!!running} onChange={e => setAllowReuse(e.target.checked)} /> Allow reused footage ranges</label>}
    {needsReplace && <label><input type="checkbox" checked={replace} onChange={e => setReplace(e.target.checked)} /> Replace my saved sequence, color, audio and caption choices for this generation</label>}
  </>;
  const generateLabel = operation?.status === "failed" ? "Retry generation" : outputId ? "Generate again" : "Generate video";
  const generateError = error && <div ref={errorNode}><Banner tone="danger" role="alert">{error}{atLimit && !!projects.length && <> <button onClick={() => { menu.current!.open = true; menu.current!.querySelector("summary")?.focus(); }}>Open Saved videos</button></>}</Banner></div>;
  const generateButton = <>
    <Button variant="primary" size="lg" className="generate-button" disabled={!!running || (!projectId && ((song ? !songFile : !link.trim()) || !queue.some(item => item.status === "pending"))) || (needsReplace && !replace)} onClick={() => void generate()}>{busy ? song ? "Saving your song and clips…" : "Saving your clips…" : generateLabel}</Button>
    {song && <Button disabled={!!running || (!projectId && (!songFile || !queue.some(item => item.status === "pending")))} onClick={() => void createSong()}>{projectId ? "Save clips and customize" : "Create and customize"}</Button>}
  </>;
  const failureMessage = pageError || (projectId && generation.error) || operation?.message;
  const visualRecovery = operation?.status === "failed" && ["sample_limit", "inference_failed", "cache_limit", "analysis_limit", "processing_timeout", "timeout", "deadline", "model_unavailable", "visual_setup", "dimension_limit"].includes(operation.failure_code ?? "") && (operation.stage === "Choosing your clips" || operation.failure_code === "visual_setup") && <><p>Visual matching could not finish within its limits. Your clips and completed work are saved.</p><button disabled={!!running} onClick={() => void generate("measurements", operation?.options?.captions ?? captionMode, false, operation?.options?.audio ?? audio)}>Continue using motion and scenes</button></>;
  const captionRecovery = ((operation?.status === "ready" && !!operation.caption_review?.unreadable_samples) || operation?.status === "failed" && (["caption_setup", "caption_unreadable", "caption_partial", "caption_review_required", "caption_cue_limit", "ocr_unavailable", "caption_work_limit", "caption_region_limit", "caption_style_limit", "caption_appearance_limit", "no_useful_font_match", "appearance_unusable", "ocr_failed", "ocr_output_invalid", "handwriting_unavailable"].includes(operation.failure_code ?? "") || (operation.failure_code === "generation_failed" && operation.stage === "Recreating captions"))) && <div className="caption-recovery"><button disabled={!!running || reviewDirty} onClick={() => void generate(undefined, "reference", false, operation?.options?.audio ?? audio)}>Retry caption reading</button><button disabled={!!running || reviewDirty} onClick={() => void generate(undefined, "off", false, operation?.options?.audio ?? audio)}>Continue without captions</button>{!!operation.caption_review?.cues.length && <><details><summary>{operation.caption_review.cues.length} detected cues — incomplete</summary><ul>{operation.caption_review.cues.map((cue, i) => <li key={i}>{cue.start.toFixed(2)}–{cue.end.toFixed(2)}: {cue.text}</li>)}</ul></details><label><input type="checkbox" checked={acceptPartial} onChange={e => setAcceptPartial(e.target.checked)} /> I want to export these incomplete captions; some words may be missing or misread.</label><button disabled={!!running || reviewDirty || !acceptPartial} onClick={() => void generate(undefined, "reference", true, operation?.options?.audio ?? audio)}>Use detected captions</button></>}</div>;
  const setupDetails = (operation?.failure_code?.includes("setup") || operation?.failure_code === "handwriting_unavailable") && <details><summary>Setup details</summary><p>Install both local feature sets in backend: <code>uv sync --locked --extra visual --extra transcription</code>. Follow the local visual, OCR and transcription setup guides in the repository’s docs. No assets download during Generate.</p><p>Optional English handwriting reader: from the project folder run backend\.venv\Scripts\python.exe backend\handwriting_ocr.py setup --download. This explicitly installs the MIT-labelled TrOCR-base checkpoint (1.34 GB) in the isolated CPU environment. It can still misread text and is limited to 16 requests per generation. The earlier small checkpoint stays unused; installed assets and saved readings are preserved.</p></details>;
  return <div className={customize ? "customize-open" : undefined}>
    {/* Customize puts the editor's "Saved projects" menu in the header slot (a portal from Workspace). */}
    <AppHeader project={customize ? `${projectName} · Customize` : projectId ? projectName : "Reference in. Your video out."}
      menu={customize ? <div ref={setMenuTarget} /> : !!projects.length && <details ref={menu} className="project-switcher"><summary>Saved videos</summary><ul>{projects.map(project => <li key={project.id}>
        <div className="saved-row"><button onClick={() => void open(project.id)}>{project.name}</button><small className="hint">{projectDetail(project)}{project.id === projectId && " · open now"}</small>
          <button aria-label={`Delete ${project.name}`} disabled={removing} onClick={() => { setDeleteError(""); setDeleting(project); }}>Delete</button></div>
        {deleting?.id === project.id && <DeleteProject project={project} busy={removing} error={deleteError} onConfirm={() => void remove(project)} onCancel={() => setDeleting(null)} />}
      </li>)}</ul></details>}
      actions={customize ? <><Button variant="ghost" onClick={() => showCustomize(false)}>Close Customize</Button><div className="header-action-slot" ref={setActionTarget} /></> : <button onClick={() => void open(null)}>New video</button>} />
    <div className="page-title"><h1>{projectId ? projectName : "New video"}</h1><p>{song ? "Your song’s beats set the cuts and the song is the audio. Generate makes the video; Customize trims the song and changes the cuts or subtitles." : projectId ? "Change your clips or choices, then generate again." : "Paste a TikTok reference, add your clips, then generate."}</p></div>
    {projectId && <NewestVideo key={`${projectId}:${renders}:${operation?.output_id}`} projectId={projectId} onVideo={setVideo} />}
    {showResult && <section ref={resultNode} className="automatic-result" aria-label="Your video"><h2>Your video</h2>
      {operation?.status !== "ready" && <p className="hint">Your previous video stays available until a replacement succeeds.</p>}
      <video controls playsInline preload="metadata" src={`${apiBase}/api/projects/${projectId}/outputs/${outputId}/video`} aria-label="Generated video" />
      {song && !!grid && <Banner tone="info" role="note">No clear beat was found in this song, so the cuts follow a fixed grid: one every {Number(grid.toFixed(2))} s.</Banner>}
      <div className="generate-controls">{confirmations}</div>
      <div className="result-actions"><a className="button-link" target="_blank" rel="noreferrer" href={`${apiBase}/api/projects/${projectId}/outputs/${outputId}/download`}>Download video</a>{!customize && <button onClick={() => showCustomize(true)}>Customize</button>}{generateButton}</div>
      {generateError}
      {!!operation?.notices.length && <details className="result-notices"><summary>About this result</summary><ul>{Array.from(new Set(operation.notices)).map(note => <li key={note}>{note}</li>)}</ul></details>}
    </section>}
    {operation?.status === "running" && <section ref={progressNode} className="progress-panel" role="status" aria-label="Generation progress">
      <h2>Generating your video</h2>
      {((song ? SONG_STAGES : STAGES) as readonly string[]).includes(operation.stage ?? "") ? <ProgressSteps aria-label="Generation stages" steps={song ? SONG_STAGES : STAGES} current={operation.stage!} /> : <p>{operation.stage}</p>}
      <Button onClick={() => void generation.start({}, "/cancel")}>Cancel</Button>
    </section>}
    {/* One danger banner, with every recovery path for the failure grouped beneath it. */}
    {(failureMessage || visualRecovery || captionRecovery || setupDetails) && <section ref={statusNode} className="status-panel">
      {failureMessage && <Banner tone="danger" role="alert">{failureMessage}</Banner>}
      {(visualRecovery || captionRecovery || setupDetails) && <div className="recovery" role="group" aria-label="Recovery options">{visualRecovery}{captionRecovery}{setupDetails}</div>}
    </section>}
    <section className="create-card" aria-label="Create video">
      {!projectId && <fieldset className="create-kind" disabled={!!running}><legend>Start from</legend>
        <label><input type="radio" name="project-kind" checked={!song} onChange={() => setKind("reference")} /> A TikTok reference</label>
        <label><input type="radio" name="project-kind" checked={song} onChange={() => setKind("song")} /> A song</label>
      </fieldset>}
      <ol className="create-steps" aria-label="Create steps">
        {song ? <li><h2>Song</h2>
          {projectId ? <p className="hint">Change the song in Customize.</p> : <>
          <label>Your song<input aria-label="Your song" type="file" accept={songTypes} disabled={running} onChange={e => setSongFile(e.target.files?.[0] ?? null)} /></label>
          <p className="hint">MP3, WAV, M4A or AAC, up to 100 MiB and 10 minutes. Its beats set the cuts; the first 120 s are used, or trim it in Customize.</p></>}
        </li> : <li><h2>Reference link</h2>
          <label>TikTok reference link<input aria-label="TikTok reference link" type="url" placeholder="https://www.tiktok.com/…" value={link} disabled={running || !!projectId} onChange={e => setLink(e.target.value)} /></label>
          <div aria-live="polite">{shownPreview?.state === "checking" ? <p className="hint">Checking reference…</p>
            : shownPreview?.state === "ready" ? <p className="reference-preview">{shownPreview.title || "TikTok video"} · {shownPreview.author || "Unknown creator"}</p>
            : shownPreview?.state === "failed" ? <p className="hint">Reference details could not be loaded. You can still generate.</p> : null}</div>
        </li>}
        <li><h2>Clips</h2>
          <p className="clip-usage">{usage}</p>
          <ClipColorWarning clips={library?.clips ?? []} />
          <ul className="automatic-clips">{queue.map(item => <li key={item.id}>
            {item.url && <video src={item.url} preload="metadata" muted aria-label={`Thumbnail: ${item.file.name}`} />}
            <span>{item.file.name}<small>{item.status}{item.status === "uploading" ? ` · ${item.progress}% uploaded` : ""}</small></span>
            {item.error && <p role="alert">{item.error}</p>}
            {item.status === "failed" && <button disabled={!!running} onClick={() => mark(item.id, { status: "pending", error: "" })}>Retry {item.file.name}</button>}
            <button disabled={!!running} onClick={() => { if (item.url) { URL.revokeObjectURL(item.url); urls.current.delete(item.url); } update(items.current.filter(value => value.id !== item.id)); }}>Remove {item.file.name}</button>
          </li>)}
          {library?.clips.map(clip => <li key={clip.id} className="saved-clip">{thumbnails[clip.id] && <video src={thumbnails[clip.id]} preload="metadata" muted aria-label={`Thumbnail: ${clip.name}`} />}<span>{clip.name}<small>{clip.available ? "saved" : "unavailable"}</small></span></li>)}
          <li className="clip-add"><span className="clip-add-title">Add clips</span><FootagePicker actionLabel={generateLabel} label="Choose your clips" disabled={!!running} onFilesSelected={files} /></li></ul>
          <p className="hint">MP4 or MOV, up to 100 MiB each.{song ? "" : " You can add clips before the link."}</p>
        </li>
        {song && <li><h2>Subtitles</h2>
          <div className="automatic-options"><label>Subtitles<select value={captionMode === "off" ? "off" : "output_audio"} disabled={!!running} onChange={e => setCaptionMode(e.target.value as Options["captions"])}><option value="output_audio">Read the lyrics from the song</option><option value="off">Off</option></select></label></div>
          <p className="hint">{captionMode === "off" ? "No subtitles." : "Reads the words in the song on this computer when the local lyrics reader is set up; otherwise the video is made without them. Check or paste the lyrics in Customize."}</p>
        </li>}
        {!song && <li><h2>Audio and captions</h2>
          <div className="automatic-options"><label>Audio<select value={audio} disabled={!!running} onChange={e => setAudio(e.target.value as Options["audio"])}><option value="reference">Reference audio</option><option value="original">My footage</option><option value="mix">Mix</option><option value="mute">Mute</option></select></label>
          <label>Captions<select value={captionMode} disabled={!!running} onChange={e => setCaptionMode(e.target.value as Options["captions"])}><option value="reference">Recreate reference captions</option><option value="output_audio">Caption my audio in reference style</option><option value="off">Off</option></select></label></div>
          <p className="hint">{captionMode === "reference" ? "Reads the reference’s on-screen words (text recognition, not speech)." : captionMode === "output_audio" ? "Transcribes your chosen audio in the reference’s caption style." : "No captions."}{audio !== "original" && audio !== "mute" && " Only reuse reference audio you have permission to use."}</p>
        </li>}
      </ol>
      {!showResult && <div className="generate-controls">{confirmations}{generateButton}{generateError}</div>}
    </section>
    {!projectId && !!projects.length && <section className="recent-projects" aria-labelledby="recent-projects-title"><h2 id="recent-projects-title">Recent projects</h2>
      <ul>{projects.map(project => <li key={project.id}>
        <span className="recent-name">{project.name}</span>
        <small>{project.kind === "song" ? "Song" : linkCreator(project.reference?.canonical_url ?? "") ?? "TikTok reference"}</small>
        {project.status === "deleting" && <Badge state="needs-attention">Deletion incomplete</Badge>}
        <button onClick={() => void open(project.id)}>Open {project.name}</button>
      </li>)}</ul></section>}
    {operation?.status === "ready" && !!operation.caption_review?.unreadable_samples && !!operation.caption_review?.cues.length && <details><summary>Saved caption reading — incomplete</summary><p>These detected words were retained for review. Check the saved caption mode for this video.</p><ul>{operation.caption_review.cues.map((cue, i) => <li key={i}>{cue.start.toFixed(2)}–{cue.end.toFixed(2)}: {cue.text}</li>)}</ul></details>}
    {projectId && operation?.caption_review && <AutomaticCaptionReview portalTarget={customize ? reviewTarget : null} key={`${projectId}:${operation.revision}:${operation.status}`} projectId={projectId} revision={operation.revision} review={operation.caption_review} disabled={!!running} onSaved={generation.refresh} onDirty={setReviewDirty}>{(!!operation.caption_review.verified_cues?.length || !!operation.caption_review.corrected_cues?.length) && <label><input type="checkbox" checked={replaceVerified} disabled={!!running || reviewDirty} onChange={e => setReplaceVerified(e.target.checked)} /> Replace my verified or corrected cues on the next retry</label>}{customize && <div className="caption-recovery"><button disabled={!!running || reviewDirty} onClick={() => void generate(undefined, "reference", false, operation?.options?.audio ?? audio)}>Retry caption reading</button><button disabled={!!running || reviewDirty} onClick={() => void generate(undefined, "off", false, operation?.options?.audio ?? audio)}>Continue without captions</button></div>}</AutomaticCaptionReview>}
    {!outputId && projectId && !customize && <button onClick={() => showCustomize(true)}>Customize</button>}
    {customizeMounted && <div hidden={!customize}><Workspace key={projectId} onCaptionReviewTarget={setReviewTarget} headerMenuTarget={customize ? menuTarget : null} headerActionTarget={customize ? actionTarget : null} captionReviewDirty={reviewDirty} captionReviewIssues={operation?.caption_review?.unreadable_samples ?? 0} onProjectChange={id => void open(id)} onDeleted={forget} onSection={onSection} onRendered={onRendered} generated={generated} /></div>}
  </div>;
}

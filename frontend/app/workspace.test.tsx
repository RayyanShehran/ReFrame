import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Workspace } from "./workspace";

vi.mock("./connectivity", () => ({ Connectivity: () => null }));
vi.mock("./sequence-editor", () => ({ SequenceEditor: () => null, emptySequence: { revision: null, ready: false, dirty: false, busy: false } }));

const reference = { provider: "tiktok", video_id: "123", canonical_url: "https://www.tiktok.com/@a/video/123", title: "Reference", author_name: "A", metadata_status: "available", analysis_status: "not_started" };
const clip = { filename: "saved.mp4", size_bytes: 10, duration_seconds: 1, width: 32, height: 24, video_codec: "mpeg4", has_audio: false, audio_codec: null, frame_rate: 10, validation_status: "accepted", storage_status: "retained" };
const first = { id: "11111111-1111-4111-8111-111111111111", name: "First", created_at: "2026-09-30T00:00:00+00:00", updated_at: "2026-09-30T00:00:00+00:00", reference, reference_inspected_at: "2026-09-30T00:00:00+00:00", status: "active", clip_status: "empty", clip: null };
const second = { ...first, id: "22222222-2222-4222-8222-222222222222", name: "Second", reference: { ...reference, title: "Second reference" } };
const ok = (data: unknown, status = 200) => ({ ok: true, status, json: async () => data } as Response);

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); window.history.replaceState(null, "", "/"); });

it("creates, uploads, restores on refresh, and confirms deletion by name", async () => {
  let saved: typeof first | null = null;
  const fetchMock = vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/api/references/inspect")) return ok(reference);
    if (url.endsWith("/api/projects") && options.method === "POST") { saved = first; return ok(saved, 201); }
    if (url.endsWith("/clips")) {
      if (options.method === "POST") saved = { ...first, clip_status: "ready", clip } as unknown as typeof first;
      return ok({ clips: saved?.clip_status === "ready" ? [{ id: first.id, name: "saved.mp4", primary: true, available: true, sha256: "a".repeat(64), metadata: { ...clip, storage_status: "not_retained" } }] : [], total_bytes: saved?.clip_status === "ready" ? 10 : 0 });
    }
    if (options.method === "DELETE") { saved = null; return ok(null, 204); }
    return ok(url.endsWith("/api/projects") ? saved ? [saved] : [] : saved);
  });
  vi.stubGlobal("fetch", fetchMock);
  const view = render(<Workspace />);
  expect(screen.getByRole("heading", { name: "Make the edit your own." })).toBeVisible();
  fireEvent.change(screen.getByLabelText("TikTok video URL"), { target: { value: reference.canonical_url } });
  fireEvent.click(screen.getByRole("button", { name: "Check reference" }));
  await screen.findByText("Reference", { selector: "h3" });
  fireEvent.click(screen.getByRole("button", { name: "Use this reference" }));
  fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "First" } });
  const form = screen.getByRole("button", { name: "Create project" }).closest("form")!;
  fireEvent.submit(form); fireEvent.submit(form);
  await screen.findByLabelText("Video clip");
  expect(screen.queryByRole("heading", { name: "Make the edit your own." })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "First" })).toBeVisible();
  expect(fetchMock.mock.calls.filter(([, options]) => options?.method === "POST" && !(options.body instanceof FormData))).toHaveLength(2); // reference + creation
  expect(window.location.search).toContain(first.id);
  await waitFor(() => expect(screen.getByLabelText("Video clip")).toBeEnabled());
  fireEvent.change(screen.getByLabelText("Video clip"), { target: { files: [new File(["video"], "saved.mp4", { type: "video/mp4" })] } });
  fireEvent.click(screen.getByRole("button", { name: "Media" }));
  fireEvent.click(screen.getByRole("button", { name: "Upload queued files" }));
  await screen.findByLabelText("Accepted clip details");
  expect(screen.getByText(/Your original clip is saved locally; rendering creates a separate output/)).toBeInTheDocument();
  expect(screen.queryByLabelText("Video clip")).not.toBeInTheDocument();
  view.unmount();
  render(<Workspace />);
  await screen.findByLabelText("Accepted clip details");
  expect(screen.getByText(/Saved metadata snapshot/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Delete First" }));
  expect(screen.getByRole("dialog")).toHaveTextContent("Delete “First”?");
  expect(screen.getByRole("dialog")).toHaveTextContent("uploaded clip");
  expect(fetchMock.mock.calls.some(([, options]) => options?.method === "DELETE")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Cancel deletion" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Delete First" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Open First" })).not.toBeInTheDocument());
  expect(window.location.search).toBe("");
});

it("aborts uploads and ignores late project responses across navigation", async () => {
  let lateRead!: (value: Response) => void;
  let lateUpload!: (value: Response) => void;
  let reads = 0;
  let uploadSignal!: AbortSignal;
  vi.stubGlobal("fetch", vi.fn((url: string, options: RequestInit = {}) => {
    if (url.endsWith("/api/projects")) return Promise.resolve(ok([first, second]));
    if (url.endsWith("/clips") && options.method !== "POST") return Promise.resolve(ok({ clips: [], total_bytes: 0 }));
    if (url.endsWith("/clips")) { uploadSignal = options.signal as AbortSignal; return new Promise<Response>((done) => { lateUpload = done; }); }
    if (url.endsWith(first.id)) {
      reads++;
      if (reads === 1) return new Promise<Response>((done) => { lateRead = done; });
      return Promise.resolve(ok(first));
    }
    return Promise.resolve(ok(second));
  }));
  render(<Workspace />);
  fireEvent.click(await screen.findByRole("button", { name: "Open First" }));
  await waitFor(() => expect(reads).toBe(1));
  fireEvent.click(screen.getByRole("button", { name: "Open Second" }));
  await screen.findByText("Second reference");
  await act(async () => lateRead(ok(first)));
  expect(screen.queryByText("Reference", { selector: "h3" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Open First" }));
  await screen.findByText("Reference", { selector: "h3" });
  await waitFor(() => expect(screen.getByLabelText("Video clip")).toBeEnabled());
  fireEvent.change(screen.getByLabelText("Video clip"), { target: { files: [new File(["video"], "saved.mp4", { type: "video/mp4" })] } });
  fireEvent.click(screen.getByRole("button", { name: "Media" }));
  fireEvent.click(screen.getByRole("button", { name: "Upload queued files" }));
  await waitFor(() => expect(uploadSignal).toBeDefined());
  fireEvent.click(screen.getByRole("button", { name: "Open Second" }));
  expect(uploadSignal.aborted).toBe(true);
  await screen.findByText("Second reference");
  await act(async () => lateUpload(ok({ clips: [], total_bytes: 0 })));
  expect(screen.queryByLabelText("Accepted clip details")).not.toBeInTheDocument();
  expect(screen.getByText("Second reference")).toBeInTheDocument();
});

it("shows unavailable media, missing project and retryable deletion errors", async () => {
  window.history.replaceState(null, "", `/?project=${first.id}`);
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (options.method === "DELETE") return { ok: false, status: 500, json: async () => ({ error: { message: "Files could not be removed. Retry deletion." } }) } as Response;
    return ok(url.endsWith("/api/projects") ? [first] : { ...first, clip_status: "unavailable" });
  }));
  const view = render(<Workspace />);
  await screen.findByText(/Saved media is unavailable or corrupt/);
  fireEvent.click(screen.getByRole("button", { name: "Delete First" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
  await screen.findByText("Files could not be removed. Retry deletion.");
  expect(screen.getByRole("button", { name: "Confirm delete" })).toBeEnabled();
  view.unmount();
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/api/projects") ? ok([]) : { ok: false, status: 404, json: async () => ({ error: { message: "This project no longer exists." } }) } as Response));
  render(<Workspace />);
  await screen.findByText("This project no longer exists.");
});

it("bounds project requests and removes timers on unmount", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn((_url: string, options: RequestInit) => new Promise<Response>((_done, reject) => options.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError"))))));
  const view = render(<Workspace />);
  await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
  expect(screen.getByRole("alert")).toHaveTextContent("Project request took too long.");
  view.unmount();
  expect(vi.getTimerCount()).toBe(0);
});

it("reopens the same project and restores repeated history entries", async () => {
  window.history.replaceState(null, "", `/?project=${first.id}`);
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ok(url.endsWith("/api/projects") ? [first] : first)));
  render(<Workspace />);
  await screen.findByText("Reference", { selector: "h3" });
  fireEvent.click(screen.getByRole("button", { name: "Open First" }));
  await screen.findByText("Reference", { selector: "h3" });
  await act(async () => window.dispatchEvent(new PopStateEvent("popstate")));
  await screen.findByText("Reference", { selector: "h3" });
  expect(screen.getByLabelText("Video clip")).toBeInTheDocument();
});

it("clears project request timers when a stalled fetch ignores abort", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
  const view = render(<Workspace />);
  // Flush the native details toggle event; only project-owned deadlines remain.
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(vi.getTimerCount()).toBeGreaterThan(0);
  view.unmount();
  expect(vi.getTimerCount()).toBe(0);
});

it("puts its Saved projects menu in the host header slot instead of rendering its own header", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ok(url.endsWith("/api/projects") ? [first] : first)));
  const slot = document.createElement("div");
  document.body.append(slot);
  const opened: (string | null)[] = [];
  const { container } = render(<Workspace onProjectChange={id => opened.push(id)} headerMenuTarget={slot} />);
  fireEvent.click(await screen.findByRole("button", { name: "Open First" }));
  expect(opened).toEqual([first.id]);
  expect(slot).toContainElement(screen.getByRole("button", { name: "Open First" }));
  expect(slot).toHaveTextContent("Saved projects");
  expect(container.querySelector("header")).toBeNull();
  slot.remove();
});

it("opens a song project, which has no reference, while a reference project still needs one", async () => {
  const song = { ...first, id: "33333333-3333-4333-8333-333333333333", name: "Song", kind: "song", reference: null };
  window.history.replaceState(null, "", `/?project=${song.id}`);
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/api/projects")) return ok([{ ...first, kind: "reference" }, song]);
    if (url.endsWith(`/api/projects/${song.id}`)) return ok(song);
    return ok({ status: "empty", song: null });
  }));
  const view = render(<Workspace />);
  expect(await screen.findByRole("button", { name: "Song" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Color" })).not.toBeInTheDocument();
  expect(screen.queryByText("Invalid saved project response.")).not.toBeInTheDocument();
  view.unmount();
  vi.stubGlobal("fetch", vi.fn(async () => ok([{ ...first, reference: null }])));
  render(<Workspace />);
  expect(await screen.findByText("Invalid saved project response.")).toBeInTheDocument();
});

it("creates a song project from the same Start from choice as the main create screen", async () => {
  const song = { ...first, id: "44444444-4444-4444-8444-444444444444", name: "My song", kind: "song", reference: null };
  let created = false;
  const fetchMock = vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/api/projects") && options.method === "POST") { created = true; return ok(song, 201); }
    if (url.endsWith("/api/projects")) return ok(created ? [song] : []);
    if (url.endsWith(`/api/projects/${song.id}`)) return ok(song);
    return ok({ status: "empty", song: null });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<Workspace />);
  expect(screen.getByRole("group", { name: "Start from" })).toBeVisible();
  expect(screen.getByLabelText("TikTok video URL")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("radio", { name: "A song" }));
  expect(screen.queryByLabelText("TikTok video URL")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "My song" } });
  fireEvent.submit(screen.getByRole("button", { name: "Create project" }).closest("form")!);
  expect(await screen.findByRole("button", { name: "Song" })).toBeInTheDocument();
  const post = fetchMock.mock.calls.find(([url, options]) => url.endsWith("/api/projects") && options?.method === "POST")!;
  expect(JSON.parse(String(post[1]!.body))).toEqual({ name: "My song", kind: "song" });
  expect(window.location.search).toContain(song.id);
});

it("reports a deletion to its host by keyboard-ready dialog and keeps the open project when another goes", async () => {
  window.history.replaceState(null, "", `/?project=${first.id}`);
  let saved = [first, second];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (options.method === "DELETE") { saved = saved.filter(p => !url.endsWith(p.id)); return ok(null, 204); }
    return ok(url.endsWith("/api/projects") ? saved : first);
  }));
  const deleted: string[] = [], opened: (string | null)[] = [];
  render(<Workspace onProjectChange={id => opened.push(id)} onDeleted={id => deleted.push(id)} />);
  await screen.findByRole("heading", { name: "First" });
  fireEvent.click(await screen.findByRole("button", { name: "Delete Second" }));
  expect(screen.getByRole("dialog")).toHaveFocus();
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(saved).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", { name: "Delete Second" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Open Second" })).not.toBeInTheDocument());
  expect(deleted).toEqual([second.id]);
  expect(opened).toEqual([]);
  expect(screen.getByRole("heading", { name: "First" })).toBeInTheDocument();
});

it("keeps the open editor and its section on Back inside the automatic maker", async () => {
  window.history.replaceState(null, "", `/?project=${first.id}`);
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ok(url.endsWith("/api/projects") ? [first] : first)));
  render(<Workspace onProjectChange={vi.fn()} />);
  await screen.findByText("Reference", { selector: "h3" });
  fireEvent.click(screen.getByRole("button", { name: "Media" }));
  await act(async () => window.dispatchEvent(new PopStateEvent("popstate")));
  await screen.findByText("Reference", { selector: "h3" });
  expect(screen.getByRole("heading", { name: "Media" })).toBeInTheDocument();
});

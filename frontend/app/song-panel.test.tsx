import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SongPanel } from "./song-panel";
import { SequenceEditor } from "./sequence-editor";
import { GuidedWorkspace, WorkspaceSection } from "./guided-workspace";
import { AutomaticMaker } from "./automatic-maker";

vi.mock("./assembly-review", () => ({ AssemblyReview: () => <p>Automatic selection</p> }));
vi.mock("./workspace", () => ({ Workspace: () => <div>Advanced editor</div> }));
const pid = "11111111-1111-4111-8111-111111111111";
const ok = (data: unknown, status = 200) => ({ ok: status < 400, status, json: async () => data } as Response);
const song = { filename: "song.m4a", size_bytes: 1000, duration_seconds: 16.7, audio_codec: "aac", sha256: "a".repeat(64), saved_at: "today" };
const rhythm = (clear: boolean) => ({ status: "ready", message: null, failure_code: null, blueprint: { analyzed_seconds: 16.7, rhythm: { tempo_bpm: 90.67, strength: .5, clear, beats: clear ? [0.6, 1.3] : [] } } });
afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState(null, "", "/"); });

it("uploads a song, finds its beats and says when a song has no clear beat", async () => {
  let saved: unknown = { status: "empty", song: null }, beats: unknown = { status: "idle", message: null, failure_code: null, blueprint: null };
  const posts: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (options.method === "POST") posts.push(url.split(pid)[1]);
    if (url.endsWith("/song") && options.method === "POST") { saved = { status: "ready", song }; return ok(saved); }
    if (url.endsWith("/song")) return ok(saved);
    if (url.endsWith("/song/rhythm") && options.method === "POST") { beats = rhythm(true); return ok(beats); }
    return ok(beats);
  }));
  const view = render(<SongPanel projectId={pid} />);
  fireEvent.change(await screen.findByLabelText("Choose a song"), { target: { files: [new File(["x"], "song.m4a")] } });
  expect(await screen.findByText(/song\.m4a · 16\.7 s/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Find the beats" }));
  expect(await screen.findByText("91 BPM · 2 beats found")).toBeInTheDocument();
  expect(posts).toEqual(["/song", "/song/rhythm"]);
  view.unmount();
  beats = rhythm(false);
  render(<SongPanel projectId={pid} />);
  expect(await screen.findByText(/No clear beat was found in this song/)).toBeInTheDocument();
});

it("shows a song's cut spacing read-only and explains a song without a clear beat", async () => {
  const slot = { id: "00000000-0000-4000-8000-000000000000", clip_id: null, duration_frames: 30, source_start_frame: 0, source_end_frame: 30, output_start_frame: 0, output_end_frame: 30, reference_start_frame: null, reference_end_frame: null, source_hash: null };
  let result: unknown = { status: "empty", sequence: null, message: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/clips")) return ok({ clips: [], total_bytes: 0, max_clips: 10, max_bytes: 1 });
    if (options.method === "POST") return ok({ error: { code: "song_beats_unclear", message: "raw" } }, 409);
    return ok(result);
  }));
  const view = render(<SequenceEditor projectId={pid} onState={() => {}} song />);
  fireEvent.click(await screen.findByRole("button", { name: "Create slots from the song’s beats" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("No clear beat was found in this song, so it cannot set the cuts.");
  view.unmount();
  result = { status: "incomplete", message: null, sequence: { schema_version: 2, revision: 1, slots: [slot], output_frames: 30, music: { every_beats: 4 } } };
  render(<SequenceEditor projectId={pid} onState={() => {}} song />);
  expect(await screen.findByText("Cut spacing: every 4 beats (widened to stay within 60 slots)")).toBeInTheDocument();
  expect(screen.queryByText("Automatic selection")).not.toBeInTheDocument();
});

it("names the first section Song and leaves Color out for a song project", () => {
  render(<GuidedWorkspace hasFootage song><WorkspaceSection section="reference"><p>Song panel</p></WorkspaceSection></GuidedWorkspace>);
  const rail = screen.getByRole("navigation", { name: "Editing sections" });
  expect(within(rail).getByRole("button", { name: "Song" })).toBeInTheDocument();
  expect(within(rail).queryByRole("button", { name: "Color" })).not.toBeInTheDocument();
  expect(within(rail).queryByRole("button", { name: "Reference" })).not.toBeInTheDocument();
  expect(within(rail).getByRole("button", { name: "Subtitles" })).toBeInTheDocument();
  expect(within(rail).queryByRole("button", { name: "Captions" })).not.toBeInTheDocument();
});

it("creates a song project with its song and clips, then opens Customize (Generate is offered too)", async () => {
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:fixture"), revokeObjectURL: vi.fn() }));
  const library = { clips: [{ id: pid, name: "Clip", primary: true, available: true, sha256: "a".repeat(64), metadata: { filename: "clip.mp4", size_bytes: 1000, duration_seconds: 3, width: 64, height: 64, video_codec: "h264", has_audio: false, audio_codec: null, frame_rate: 30, validation_status: "accepted", storage_status: "not_retained" } }], total_bytes: 1000, max_clips: 10, max_bytes: 500 * 1024 * 1024 };
  let uploaded = false;
  const bodies: unknown[] = [];
  class Upload {
    upload = { onprogress: null }; status = 200; responseText = ""; onload: (() => void) | null = null; onabort = null; onerror = null; ontimeout = null; timeout = 0;
    open() {} abort() {}
    send() { uploaded = true; this.responseText = JSON.stringify(library); queueMicrotask(() => this.onload?.()); }
  }
  vi.stubGlobal("XMLHttpRequest", Upload);
  const earlier = { id: "22222222-2222-4222-8222-222222222222", name: "Earlier song", kind: "song", reference: null, status: "active" };
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/clips")) return ok(uploaded ? library : { ...library, clips: [], total_bytes: 0 });
    if (url.endsWith("/song")) { bodies.push("song"); return ok({ status: "ready", song }); }
    if (url.endsWith("/generation")) return ok({ project_id: pid, revision: 0, operation_id: null, status: "idle", stage: null, output_id: null, notices: [], options: null, message: null, failure_code: null });
    if (options.method === "POST") { bodies.push(JSON.parse(options.body as string)); return ok({ id: pid, name: "My song video", kind: "song", reference: null }); }
    return ok([earlier]);
  }));
  render(<AutomaticMaker />);
  expect(await screen.findByRole("button", { name: "Open Earlier song" })).toBeInTheDocument(); // Listed without a reference.
  fireEvent.click(screen.getByRole("radio", { name: "A song" }));
  expect(screen.queryByLabelText("TikTok reference link")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Audio and captions" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Generate video" })).toBeDisabled();
  const create = screen.getByRole("button", { name: "Create and customize" });
  expect(create).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Your song"), { target: { files: [new File(["x"], "song.m4a")] } });
  fireEvent.change(screen.getByLabelText("Choose your clips"), { target: { files: [new File(["x"], "clip.mp4")] } });
  fireEvent.click(create);
  expect(await screen.findByText("Advanced editor")).toBeInTheDocument();
  await waitFor(() => expect(bodies).toEqual([{ name: "My song video", kind: "song" }, "song"]));
  expect(uploaded).toBe(true);
});

it("replaces a song without deleting it first, and keeps it when the new one fails", async () => {
  const calls: string[] = [];
  let fail = true;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    calls.push(`${options.method ?? "GET"} ${url.split(pid)[1]}`);
    if (url.endsWith("/song") && options.method === "POST") return fail ? ok({ error: { code: "unsupported_media", message: "Choose an MP3, WAV, M4A or AAC audio file." } }, 415) : ok({ status: "ready", song: { ...song, filename: "new.mp3" } });
    if (url.endsWith("/song")) return ok({ status: "ready", song });
    return ok({ status: "ready", message: null, failure_code: null, blueprint: { ...rhythm(true).blueprint, features: { accent: [1, 1], energy: [-9, -9] } } });
  }));
  render(<SongPanel projectId={pid} />);
  const input = await screen.findByLabelText("Replace the song");
  const cleared = vi.fn();  // Clearing the input lets the same file be chosen again after a failure.
  Object.defineProperty(input, "value", { configurable: true, get: () => "C:\\fakepath\\bad.mp3", set: cleared });
  fireEvent.change(input, { target: { files: [new File(["x"], "bad.mp3")] } });
  expect(await screen.findByRole("alert")).toHaveTextContent("Choose an MP3, WAV, M4A or AAC audio file.");
  expect(screen.getByText(/song\.m4a · 16\.7 s/)).toBeInTheDocument();
  expect(cleared).toHaveBeenCalledWith("");
  fail = false;
  fireEvent.change(screen.getByLabelText("Replace the song"), { target: { files: [new File(["x"], "new.mp3")] } });
  expect(await screen.findByText(/new\.mp3 · 16\.7 s/)).toBeInTheDocument();
  expect(calls.filter(c => !c.startsWith("GET"))).toEqual(["POST /song", "POST /song"]);
  expect(screen.getByRole("button", { name: "Find the beats" })).toBeDisabled();
});

it("offers to find the beats again, not to retry, after the trim changed", async () => {
  const changed = { operation_id: null, status: "failed", failure_code: "trim_changed", message: "The part of the song changed. Find the beats again.", blueprint: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/song") ? ok({ status: "ready", song }) : ok(changed)));
  render(<SongPanel projectId={pid} />);
  expect(await screen.findByRole("button", { name: "Find the beats again" })).toBeEnabled();
  expect(screen.getByRole("alert")).toHaveTextContent("The part of the song changed. Find the beats again.");
});

it("offers to find the beats again when they predate cutting styles", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/song") ? ok({ status: "ready", song }) : ok(rhythm(true))));
  render(<SongPanel projectId={pid} />);
  expect(await screen.findByRole("button", { name: "Find the beats again" })).toBeEnabled();
  expect(screen.getByText(/strong-beat and energy cutting styles/)).toBeInTheDocument();
});

it("rebuilds song slots in the chosen cutting style after a warning, and labels the result", async () => {
  const slot = { id: "00000000-0000-4000-8000-000000000000", clip_id: null, duration_frames: 30, source_start_frame: 0, source_end_frame: 30, output_start_frame: 0, output_end_frame: 30, reference_start_frame: null, reference_end_frame: null, source_hash: null };
  const sequence = (revision: number, music: object) => ({ status: "incomplete", message: null, sequence: { schema_version: 2, revision, slots: [slot], output_frames: 30, music } });
  let result: unknown = sequence(1, { style: "every_2", every_beats: 2, min_shot_frames: 3, widened: 1, intro_slots: 0, fallback_seconds: null });
  const bodies: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/clips")) return ok({ clips: [], total_bytes: 0, max_clips: 10, max_bytes: 1 });
    if (options.method === "POST") { bodies.push(JSON.parse(options.body as string)); result = sequence(2, { style: "strong", every_beats: null, min_shot_frames: 9, widened: 2, intro_slots: 3, fallback_seconds: null }); }
    return ok(result);
  }));
  render(<SequenceEditor projectId={pid} onState={() => {}} song />);
  expect(await screen.findByText("Cut spacing: every 2 beats")).toBeInTheDocument();
  const style = screen.getByRole("combobox", { name: "Cutting style" });
  fireEvent.change(style, { target: { value: "energy" } });
  expect(screen.getByText(/Saved slot assignments and unsaved edits reset/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Keep slots" }));
  expect(style).toHaveValue("every_2");
  expect(bodies).toEqual([]);
  fireEvent.change(style, { target: { value: "strong" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "Shortest shot (seconds)" }), { target: { value: "0.3" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm replace slots" }));
  expect(await screen.findByText("Cut spacing: strong beats only (widened ×2 to stay within 60 slots) · intro split into 4 slots")).toBeInTheDocument();
  expect(bodies).toEqual([{ expected_revision: 1, replace: true, style: "strong", min_shot_frames: 9 }]);
  expect(style).toHaveValue("strong");
});

it("labels the fixed grid of a song without a clear beat", async () => {
  const slot = { id: "00000000-0000-4000-8000-000000000000", clip_id: null, duration_frames: 30, source_start_frame: 0, source_end_frame: 30, output_start_frame: 0, output_end_frame: 30, reference_start_frame: null, reference_end_frame: null, source_hash: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/clips") ? ok({ clips: [], total_bytes: 0, max_clips: 10, max_bytes: 1 })
    : ok({ status: "incomplete", message: null, sequence: { schema_version: 2, revision: 1, slots: [slot], output_frames: 30, music: { style: "every_2", every_beats: null, widened: 1, intro_slots: 0, fallback_seconds: 1.2 } } })));
  render(<SequenceEditor projectId={pid} onState={() => {}} song />);
  expect(await screen.findByText("No clear beat: cutting every 1.2 s")).toBeInTheDocument();
});

it("says every beat, not every 1 beats", async () => {
  const slot = { id: "00000000-0000-4000-8000-000000000000", clip_id: null, duration_frames: 30, source_start_frame: 0, source_end_frame: 30, output_start_frame: 0, output_end_frame: 30, reference_start_frame: null, reference_end_frame: null, source_hash: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/clips") ? ok({ clips: [], total_bytes: 0, max_clips: 10, max_bytes: 1 })
    : ok({ status: "incomplete", message: null, sequence: { schema_version: 2, revision: 1, slots: [slot], output_frames: 30, music: { style: "every_1", every_beats: 1, widened: 1, intro_slots: 0, fallback_seconds: null } } })));
  render(<SequenceEditor projectId={pid} onState={() => {}} song />);
  expect(await screen.findByText("Cut spacing: every beat")).toBeInTheDocument();
});

it("trims the song to a part of at most 120 s, warns what resets, and saves it", async () => {
  const long = { ...song, duration_seconds: 200 };
  let saved: unknown = { status: "ready", song: long };
  const bodies: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/song/trim")) {
      const body = JSON.parse(options.body as string); bodies.push(body);
      saved = { status: "ready", song: { ...long, trim_start_seconds: body.start_seconds, trim_end_seconds: body.end_seconds } };
      return ok(saved);
    }
    if (url.endsWith("/song")) return ok(saved);
    return ok(rhythm(true));
  }));
  const onChange = vi.fn();
  render(<SongPanel projectId={pid} onChange={onChange} />);
  expect(await screen.findByText(/using 0\.0 s–120\.0 s/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Use this part" })).toBeDisabled();
  const start = screen.getByLabelText(/^Start/), end = screen.getByLabelText(/^End/);
  fireEvent.change(end, { target: { value: "190" } });  // 120 s at most: the start follows.
  expect(screen.getByLabelText(/^Start · 70\.0 s/)).toBeInTheDocument();
  fireEvent.change(start, { target: { value: "50" } });
  fireEvent.change(screen.getByLabelText(/^End/), { target: { value: "60" } });
  expect(screen.getByText("10.0 s of 200.0 s · at most 120 s")).toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("clips you assigned to slots reset, and subtitles must be read again");
  fireEvent.click(screen.getByRole("button", { name: "Use this part" }));
  expect(await screen.findByText(/using 50\.0 s–60\.0 s/)).toBeInTheDocument();
  expect(bodies).toEqual([{ expected_sha256: song.sha256, start_seconds: 50, end_seconds: 60 }]);
  expect(onChange).toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Use the first 120 s" }));
  expect(await screen.findByText(/using 0\.0 s–120\.0 s/)).toBeInTheDocument();
  expect(bodies[1]).toEqual({ expected_sha256: song.sha256, start_seconds: null, end_seconds: null });
});

it("generates a song video in one click with the song's stages and its subtitles choice", async () => {
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:fixture"), revokeObjectURL: vi.fn() }));
  const library = { clips: [{ id: pid, name: "Clip", primary: true, available: true, sha256: "a".repeat(64), metadata: { filename: "clip.mp4", size_bytes: 1000, duration_seconds: 3, width: 64, height: 64, video_codec: "h264", has_audio: false, audio_codec: null, frame_rate: 30, validation_status: "accepted", storage_status: "not_retained" } }], total_bytes: 1000, max_clips: 10, max_bytes: 500 * 1024 * 1024 };
  let uploaded = false, generation: Record<string, unknown> = { project_id: pid, revision: 0, operation_id: null, status: "idle", stage: null, output_id: null, notices: [], options: null, message: null, failure_code: null };
  const posts: [string, unknown][] = [];
  class Upload {
    upload = { onprogress: null }; status = 200; responseText = ""; onload: (() => void) | null = null; onabort = null; onerror = null; ontimeout = null; timeout = 0;
    open() {} abort() {}
    send() { uploaded = true; this.responseText = JSON.stringify(library); queueMicrotask(() => this.onload?.()); }
  }
  vi.stubGlobal("XMLHttpRequest", Upload);
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    const path = url.split("/api/projects")[1];
    if (options.method === "POST") posts.push([path, options.body instanceof FormData ? "file" : JSON.parse(options.body as string)]);
    if (path.endsWith("/clips")) return ok(uploaded ? library : { ...library, clips: [], total_bytes: 0 });
    if (path.endsWith("/song")) return ok({ status: "ready", song });
    if (path.endsWith("/generation") && options.method === "POST") { generation = { ...generation, revision: 1, operation_id: "op", status: "running", stage: "Reading lyrics" }; return ok(generation); }
    if (path.endsWith("/generation")) return ok(generation);
    if (path.endsWith("/render")) return ok({ output: null });
    if (options.method === "POST") return ok({ id: pid, name: "My song video", kind: "song", reference: null });
    return ok([]);
  }));
  render(<AutomaticMaker />);
  fireEvent.click(await screen.findByRole("radio", { name: "A song" }));
  expect(screen.getByLabelText("Subtitles")).toHaveValue("output_audio");
  expect(screen.getByText(/Select several MP4 or MOV files.*then choose Generate video/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Your song"), { target: { files: [new File(["x"], "song.m4a")] } });
  fireEvent.change(screen.getByLabelText("Choose your clips"), { target: { files: [new File(["x"], "clip.mp4")] } });
  fireEvent.click(screen.getByRole("button", { name: "Generate video" }));
  const progress = await screen.findByRole("status", { name: "Generation progress" });
  expect(within(progress).getByText("Reading lyrics")).toBeInTheDocument();
  expect(within(progress).getByText("Finding the beats")).toBeInTheDocument();
  expect(posts.map(([path]) => path)).toEqual(["", `/${pid}/song`, `/${pid}/generation`]);
  expect(posts[0][1]).toEqual({ name: "My song video", kind: "song" });
  expect(posts[2][1]).toEqual(expect.objectContaining({ captions: "output_audio", expected_revision: 0 }));
});

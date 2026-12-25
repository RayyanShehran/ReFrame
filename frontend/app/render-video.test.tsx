import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RenderVideo } from "./render-video";
import { GuidedWorkspace, WorkspaceSection } from "./guided-workspace";
import { captionContent } from "./caption-editor";
import { defaultAnimation } from "./caption-animation";
import { defaultStyle } from "./caption-style-controls";
import { colorContent, defaultControls } from "./grading-controls";

const id = "11111111-1111-4111-8111-111111111111";
const idle = { status: "idle", output: null, spec: null, outdated: false, message: null, failure_code: null };
const ready = { ...idle, status: "ready", spec: { recipe_revision: 2 }, output: { output_id: id, spec: { recipe_revision: 2 }, width: 320, height: 240, duration_seconds: 2, size_bytes: 30000 } };
const ok = (value: unknown) => ({ ok: true, json: async () => value } as Response);
afterEach(() => vi.unstubAllGlobals());

it("requires saved framing, binds its revision and retains older playable output", async () => {
  const fetcher = vi.fn(async (_url: string, options: RequestInit) => {
    if (options.method === "POST") expect(JSON.parse(options.body as string)).toEqual({ expected_revision: 2, expected_audio_revision: 0, expected_caption_revision: 0, expected_framing_revision: 3 });
    return ok(ready);
  });
  vi.stubGlobal("fetch", fetcher);
  const framing = { revision: 3, ready: true, busy: false, dirty: true, format: "square" as const, dimensions: "720 × 720" };
  const view = render(<RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} framingState={framing} />);
  expect(await screen.findByText(/Outdated output/)).toBeInTheDocument();
  expect(screen.getByText("Saved format: Square · 720 × 720")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
  expect(screen.getByLabelText("Rendered video, recipe revision 2")).toBeInTheDocument();
  view.rerender(<RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} framingState={{ ...framing, dirty: false }} />);
  fireEvent.click(screen.getByRole("button", { name: "Render video" }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ method: "POST" })));
});

it("requires saved captions for the selected timeline and binds their revision", async () => {
  const fetcher = vi.fn(async (_url: string, options: RequestInit) => {
    if (options.method === "POST") expect(JSON.parse(options.body as string)).toEqual({ expected_revision: 2, expected_audio_revision: 0, expected_caption_revision: 4, expected_framing_revision: 0, expected_plan_revision: 3 });
    return ok(idle);
  });
  vi.stubGlobal("fetch", fetcher);
  const plan = { revision: 3, ready: true, dirty: false, busy: false };
  const captions = { revision: 4, ready: true, dirty: true, busy: false, enabled: true, mode: "cuts" as const, planRevision: 3 };
  const view = render(<RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} planState={plan} captionState={captions} />);
  await screen.findByText(/Save your unsaved caption changes/);
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
  view.rerender(<RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} planState={plan} captionState={{ ...captions, dirty: false }} />);
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Render mode"), { target: { value: "cuts" } });
  fireEvent.click(screen.getByRole("button", { name: "Render video" }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ method: "POST" })));
});

it("binds saved plan and recipe revisions and blocks unsaved cuts only in cut mode", async () => {
  const mock = vi.fn(async (_url: string, options: RequestInit) => {
    if (options.method === "POST") expect(JSON.parse(options.body as string)).toEqual({ expected_revision: 2, expected_audio_revision: 0, expected_caption_revision: 0, expected_plan_revision: 3 });
    return ok(idle);
  });
  vi.stubGlobal("fetch", mock);
  const plan = { revision: 3, ready: true, dirty: true, busy: false };
  const view = render(<RenderVideo projectId="project" revision={2} recipeReady dirty={false} busy={false} planState={plan} />);
  await screen.findByRole("combobox", { name: "Render mode" });
  expect(screen.getByRole("button", { name: "Render video" })).toBeEnabled();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "cuts" } });
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
  view.rerender(<RenderVideo projectId="project" revision={2} recipeReady dirty={false} busy={false} planState={{ ...plan, dirty: false }} />);
  fireEvent.click(screen.getByRole("button", { name: "Render video" }));
  await waitFor(() => expect(mock).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ method: "POST" })));
});

it("requires a saved valid recipe and sends only its revision, then restores native playback", async () => {
  let result = idle as unknown;
  const mock = vi.fn(async (_url: string, options: RequestInit) => {
    if (options.method === "POST") { expect(JSON.parse(options.body as string)).toEqual({ expected_revision: 2, expected_audio_revision: 0, expected_caption_revision: 0, expected_framing_revision: 0 }); result = ready; }
    return ok(result);
  });
  vi.stubGlobal("fetch", mock);
  const view = render(<RenderVideo projectId="project" revision={2} recipeReady dirty busy={false} />);
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
  expect(screen.getByText(/Save your unsaved/)).toBeInTheDocument();
  view.rerender(<RenderVideo projectId="project" revision={2} recipeReady dirty={false} busy={false} />);
  fireEvent.click(screen.getByRole("button", { name: "Render video" }));
  expect(await screen.findByLabelText("Rendered video, recipe revision 2")).toHaveAttribute("controls");
  expect(screen.getByRole("link", { name: "Download MP4" })).toHaveAttribute("href", expect.stringContaining(`/outputs/${id}/download`));
  // In the page itself, a download would ask about unsaved edits although nothing is lost.
  expect(screen.getByRole("link", { name: "Download MP4" })).toHaveAttribute("target", "_blank");
  view.unmount();
  render(<RenderVideo projectId="project" revision={3} recipeReady dirty={false} busy={false} />);
  expect(await screen.findByText(/Outdated output/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Render video" })).toBeEnabled();
});

it("shows running and failed replacement while retaining the completed video", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ok({ ...ready, status: "running", spec: { recipe_revision: 3 }, outdated: true })));
  const view = render(<RenderVideo projectId="project" revision={3} recipeReady dirty={false} busy={false} />);
  expect(await screen.findByText(/Rendering saved color settings/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
  view.unmount();
  vi.stubGlobal("fetch", vi.fn(async () => ok({ ...ready, status: "failed", outdated: true, message: "Encoder failed safely." })));
  render(<RenderVideo projectId="project" revision={3} recipeReady dirty={false} busy={false} />);
  expect(await screen.findByText("Encoder failed safely.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Retry render" })).toBeEnabled();
  expect(screen.getByLabelText("Rendered video, recipe revision 2")).toBeInTheDocument();
});

it("blocks stale recipes and rejects malformed output instead of creating file links", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ok({ ...ready, output: { ...ready.output, output_id: "../other" } })));
  render(<RenderVideo projectId="project" revision={2} recipeReady={false} dirty={false} busy={false} />);
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Invalid rendered video response."));
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
  expect(screen.queryByRole("link", { name: "Download MP4" })).not.toBeInTheDocument();
});

it("blocks unsaved audio and binds its saved revision while preserving outdated playback", async () => {
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options: RequestInit) => {
    if (options.method === "POST") expect(JSON.parse(options.body as string)).toEqual({ expected_revision: 2, expected_audio_revision: 3, expected_caption_revision: 0, expected_framing_revision: 0 });
    return ok({ ...ready, output: { ...ready.output, spec: { recipe_revision: 2, audio: { revision: 2, mode: "reference" } } } });
  }));
  const state = { revision: 3, ready: true, dirty: true, busy: false };
  const view = render(<RenderVideo projectId="project" revision={2} recipeReady dirty={false} busy={false} audioState={state} />);
  expect(await screen.findByText(/Reference audio.*Audio revision 2/)).toBeInTheDocument();
  expect(screen.getByText(/Outdated output/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
  view.rerender(<RenderVideo projectId="project" revision={2} recipeReady dirty={false} busy={false} audioState={{ ...state, dirty: false }} />);
  fireEvent.click(screen.getByRole("button", { name: "Render video" }));
  await waitFor(() => expect(fetch).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ method: "POST" })));
});


it("restores the saved sequence render mode without overwriting an explicit selection", async () => {
 vi.stubGlobal("fetch",vi.fn(async()=>ok({...ready,output:{...ready.output,spec:{recipe_revision:2,sequence:{revision:3}}}})));
 render(<RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} sequenceState={{revision:3,ready:true,dirty:false,busy:false}} />);
 await screen.findByText(/Multi-clip sequence revision 3/);
 expect(screen.getByLabelText("Render mode")).toHaveValue("sequence");
 fireEvent.change(screen.getByLabelText("Render mode"),{target:{value:"whole"}});
 expect(screen.getByLabelText("Render mode")).toHaveValue("whole");
});


it("labels reference-aspect automatic framing accurately", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ok(idle)));
  render(<RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} framingState={{ revision: 2, ready: true, busy: false, dirty: false, format: "reference", fit: "automatic", dimensions: "1280 x 720" }} />);
  expect(await screen.findByText("Saved fit: Automatic (per-slot Fill or Fit)")).toBeInTheDocument();
  expect(screen.getByText("Saved format: Reference aspect · 1280 x 720")).toBeInTheDocument();
});

it("saves the camera motion choice and binds its revision to the render", async () => {
  const bodies: Record<string, unknown>[] = [];
  let motion = { status: "ready", settings: { revision: 2, enabled: true, shots: [{ moves: ["zoom_in"] }, { moves: [] }] } };
  const fetcher = vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/camera-motion")) {
      if (options.method === "POST") {
        expect(JSON.parse(options.body as string)).toEqual({ expected_revision: 2, enabled: false });
        motion = { status: "ready", settings: { ...motion.settings, revision: 3, enabled: false } };
      }
      return ok(motion);
    }
    if (options.method === "POST") bodies.push(JSON.parse(options.body as string));
    return ok(idle);
  });
  vi.stubGlobal("fetch", fetcher);
  render(<RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} />);
  const toggle = await screen.findByRole("checkbox", { name: /Copy camera motion from the reference/ });
  expect(toggle).toBeChecked();
  expect(screen.getByText(/1 of 2 reference shots move/)).toBeInTheDocument();
  fireEvent.click(toggle);
  await waitFor(() => expect(toggle).not.toBeChecked());
  fireEvent.click(screen.getByRole("button", { name: "Render video" }));
  await waitFor(() => expect(bodies).toHaveLength(1));
  expect(bodies[0]).toMatchObject({ expected_revision: 2, expected_motion_revision: 3 });
});

it("does not claim there is no export while the export is still loading", async () => {
  let answer: (value: Response) => void = () => {};
  vi.stubGlobal("fetch", vi.fn((url: string) => url.endsWith("/render") ? new Promise<Response>(resolve => { answer = resolve; }) : Promise.resolve(ok({}))));
  render(<RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} />);
  expect(screen.getByText("Loading your last export…")).toBeInTheDocument();
  expect(screen.queryByText(/No exported video yet/)).not.toBeInTheDocument();
  await waitFor(() => expect(fetch).toHaveBeenCalledWith(expect.stringContaining("/render"), expect.anything()));
  answer(ok(idle));
  expect(await screen.findByText(/No exported video yet/)).toBeInTheDocument();
  expect(screen.queryByText("Loading your last export…")).not.toBeInTheDocument();
});

it("names the slots after a re-analysis, not the captions, framing and color that only followed them", async () => {
  const kept = "00000000-0000-4000-8000-000000000001", old = "00000000-0000-4000-8000-000000000002", rebuilt = "00000000-0000-4000-8000-000000000003";
  const slot = { fit: "fill" as const, horizontal: .5, vertical: .5, zoom: 1, bars: "auto" as const };
  const cues = [{ start: 0, end: 1, text: "Hello" }];
  const captions = { schema_version: 1 as const, enabled: true, cues, style: defaultStyle, animation: defaultAnimation, provenance: "manual" as const, timeline: { mode: "sequence" as const, plan_revision: null, sequence_revision: 1, duration_seconds: 2 } };
  const framing = { schema_version: 1, format: "portrait" as const, fit: "automatic" as const, horizontal: .5, vertical: .5, bars: "auto" as const, slots: { [kept]: slot, [old]: slot } };
  const color = { mode: "transfer" as const, controls: { "clip:a": defaultControls, [`slot:${kept}`]: defaultControls, [`slot:${old}`]: defaultControls }, shot_slots: [kept, old] };
  const left = { mode: "transfer" as const, controls: { [`slot:${kept}`]: defaultControls, "clip:a": defaultControls }, shot_slots: [kept] };
  const spec = { recipe_revision: 0, grading: { settings: { ...color, revision: 4 } }, sequence: { revision: 1, slots: [{ id: kept }, { id: old }] }, captions: { ...captions, revision: 4 }, framing: { ...framing, revision: 4 } };
  vi.stubGlobal("fetch", vi.fn(async () => ok({ ...ready, spec, output: { ...ready.output, spec }, outdated: true })));
  const sequenceState = { revision: 2, ready: true, dirty: false, busy: false, slots: [{ id: kept, clip: "a", start: 0, end: 30 }, { id: rebuilt, clip: "a", start: 30, end: 60 }] };
  const captionState = { revision: 5, ready: true, dirty: false, busy: false, enabled: true, mode: "sequence" as const, planRevision: null, sequenceRevision: 2, content: captionContent({ ...captions, revision: 5 }) };
  const framingState = { revision: 5, ready: true, dirty: false, busy: false, saved: { ...framing, slots: { [kept]: slot, [rebuilt]: slot } } };
  const grading = { revision: 5, mode: "transfer" as const, ready: true, dirty: false, busy: false, sequenceReady: true, choices: [], sequenceRevision: 2, content: colorContent(left) };
  const props = { projectId: "one", grading, revision: 0, recipeReady: true, dirty: false, busy: false, sequenceState, framingState, captionState };
  const view = render(<RenderVideo {...props} />);
  expect(await screen.findByText(/^Saved slots changed since this output\./)).toBeInTheDocument();
  // Real edits on top are still named.
  view.rerender(<RenderVideo {...props} grading={{ ...grading, content: colorContent({ ...left, controls: { ...left.controls, "clip:a": { ...defaultControls, strength: .9 } } }) }} captionState={{ ...captionState, content: captionContent({ ...captions, revision: 5, cues: [{ start: 0, end: 1, text: "Bye" }] }) }}
    framingState={{ ...framingState, saved: { ...framingState.saved, slots: { [kept]: { ...slot, zoom: 1.5 }, [rebuilt]: slot } } }} />);
  expect(screen.getByText(/^Saved slots, color, captions, framing changed since this output\./)).toBeInTheDocument();
});

it("asks for a re-analysis, without blocking the render, only while old camera motion is in use", async () => {
  let motion = { status: "ready", outdated: true, settings: { revision: 2, enabled: true, shots: [{ moves: ["zoom_in"] }] } };
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (!url.endsWith("/camera-motion")) return ok(idle);
    if (options.method === "POST") motion = { ...motion, settings: { ...motion.settings, revision: motion.settings.revision + 1, enabled: !motion.settings.enabled } };
    return ok(motion);
  }));
  const note = /camera motion was measured for older cuts/;
  const editor = (key: string) => <GuidedWorkspace key={key} hasFootage><WorkspaceSection section="export"><RenderVideo projectId="one" revision={2} recipeReady dirty={false} busy={false} /></WorkspaceSection></GuidedWorkspace>;
  const view = render(editor("old"));
  // Customize opens on Cuts: the note stands with the preview, which every section shows.
  expect(await screen.findByText(note)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Open Cuts" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Export" }));
  // In Export it stands once, beside the button, which still works.
  expect(screen.getByText(note)).toBeVisible();
  expect(screen.getByRole("button", { name: "Render video" })).toBeEnabled();
  const toggle = screen.getByRole("checkbox", { name: /Copy camera motion/ });
  fireEvent.click(toggle);
  await waitFor(() => expect(screen.queryByText(note)).not.toBeInTheDocument());
  await waitFor(() => expect(toggle).toBeEnabled());
  fireEvent.click(toggle);
  fireEvent.click(within((await screen.findByText(note)).closest("[role=note]") as HTMLElement).getByRole("button", { name: "Open Cuts" }));
  expect(screen.getByRole("heading", { name: "Cuts" })).toBeVisible();
  motion = { ...motion, outdated: false };
  view.rerender(editor("measured again"));
  await screen.findByText(/1 of 1 reference shots move/);
  expect(screen.queryByText(note)).not.toBeInTheDocument();
});

it("tells the page around the editor when a render starts, succeeds or fails", async () => {
  let state: unknown = ready;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/camera-motion")) return ok({});
    if (options.method === "POST") state = { ...ready, status: "running" };
    return ok(state);
  }));
  const onRendered = vi.fn();
  render(<GuidedWorkspace hasFootage onRendered={onRendered}><WorkspaceSection section="export"><RenderVideo projectId="one" revision={3} recipeReady dirty={false} busy={false} /></WorkspaceSection></GuidedWorkspace>);
  fireEvent.click(screen.getByRole("button", { name: "Export" }));
  await screen.findByText(/Outdated output/);
  const before = onRendered.mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Render video" }));
  await waitFor(() => expect(onRendered).toHaveBeenCalledTimes(before + 1));
  state = { ...ready, output: { ...ready.output, output_id: "22222222-2222-4222-8222-222222222222" } };
  await waitFor(() => expect(onRendered).toHaveBeenCalledTimes(before + 2), { timeout: 4000 });
});

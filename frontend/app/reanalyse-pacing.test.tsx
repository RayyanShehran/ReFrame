import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { GuidedWorkspace, WorkspaceSection } from "./guided-workspace";
import { ReanalysePacing } from "./reanalyse-pacing";
import { ProjectColors } from "./project-colors";
import { SequenceEditor } from "./sequence-editor";

vi.mock("./assembly-review", () => ({ AssemblyReview: () => null }));
vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
const ok = (data: unknown) => ({ ok: true, json: async () => data } as Response);
const clipId = "11111111-1111-4111-8111-111111111111";
const library = { clips: [{ id: clipId, name: "Camera A", primary: true, available: true, sha256: "a".repeat(64), metadata: { filename: "a.mp4", size_bytes: 1000, duration_seconds: 5, width: 320, height: 180, video_codec: "h264", has_audio: false, audio_codec: null, frame_rate: 30, validation_status: "accepted", storage_status: "not_retained" } }], total_bytes: 1000, max_clips: 10, max_bytes: 500 * 1024 * 1024 };
const slot = { id: "00000000-0000-4000-8000-000000000000", clip_id: clipId, duration_frames: 30, source_start_frame: 0, source_end_frame: 30, output_start_frame: 0, output_end_frame: 30, reference_start_frame: 0, reference_end_frame: 30, source_hash: "a".repeat(64) };
const sequence = { status: "ready", message: null, sequence: { schema_version: 2, revision: 1, slots: [slot], output_frames: 30 } };
const found = { changed: true, flashes: 4, blurs: 25, kept_slots: 29, changed_slots: 8, needs_footage: [3], notes: ["Choose footage for slot 3."] };
const run = (status: string, extra = {}) => ({ operation_id: "run-1", status, message: null, failure_code: null, summary: status === "ready" ? found : null, ...extra });

let state: unknown, posts: number;
beforeEach(() => {
  state = { ...run("idle"), operation_id: null }; posts = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/clips")) return ok(library);
    if (url.endsWith("/sequence")) return ok(sequence);
    if (options.method === "POST") { posts++; state = run("running"); }
    return ok(state);
  }));
  vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["setTimeout", "clearTimeout"] });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
const poll = () => act(async () => { await vi.advanceTimersByTimeAsync(2100); });
async function confirm() {
  // Disabled until the first status answer.
  await waitFor(() => expect(screen.getByRole("button", { name: "Re-analyse" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "Re-analyse" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm re-analysis" }));
  await screen.findByText(/Your current slots stay in use/);
}

it("asks first, shows progress and the result, and reloads the editors once", async () => {
  const onDone = vi.fn();
  render(<ReanalysePacing projectId="one" onDone={onDone} />);
  const button = await screen.findByRole("button", { name: "Re-analyse" });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
  expect(screen.getByText(/^Kept: your clips/)).toBeVisible();
  expect(screen.getByText(/^May reset:/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(posts).toBe(0);
  await confirm();
  expect(screen.queryByRole("button", { name: "Re-analyse" })).not.toBeInTheDocument();
  state = run("ready"); await poll();
  expect(screen.getByText(/4 flashes and 25 blurs found\. 29 slots kept, 8 rebuilt\./)).toBeVisible();
  expect(screen.getByText("Choose footage for slot 3.")).toBeVisible();
  await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
  await poll();
  expect(onDone).toHaveBeenCalledTimes(1); expect(posts).toBe(1);
});

it("says that an up-to-date project did not change and leaves the editors alone", async () => {
  const onDone = vi.fn();
  render(<ReanalysePacing projectId="one" onDone={onDone} />);
  await confirm();
  state = run("ready", { summary: { ...found, changed: false, flashes: 1, blurs: 0, kept_slots: 0, changed_slots: 0, notes: [] } }); await poll();
  expect(screen.getByText(/1 flash and 0 blurs found\. The analysis was already up to date, so nothing changed\./)).toBeVisible();
  expect(onDone).not.toHaveBeenCalled();
});

it("explains a failure, says the project is unchanged and can run again", async () => {
  const onDone = vi.fn();
  render(<ReanalysePacing projectId="one" onDone={onDone} />);
  await confirm();
  state = run("failed", { message: "Consecutive-frame decoding failed.", failure_code: "decode_failed" }); await poll();
  expect(screen.getByRole("alert")).toHaveTextContent("Re-analysis failed: Consecutive-frame decoding failed. Your project was not changed. (decode_failed)");
  expect(screen.getByRole("button", { name: "Re-analyse" })).toBeEnabled();
  expect(onDone).not.toHaveBeenCalled();
});

it("does not start over unsaved edits, nor drop ones made while it runs", async () => {
  const onDone = vi.fn();
  render(<GuidedWorkspace hasFootage><WorkspaceSection section="cuts"><SequenceEditor projectId="one" onState={() => {}} /><ReanalysePacing projectId="one" onDone={onDone} /></WorkspaceSection></GuidedWorkspace>);
  const start = await screen.findByRole("spinbutton", { name: "Start (seconds)" });
  fireEvent.change(start, { target: { value: "2" } });
  fireEvent.click(await screen.findByRole("button", { name: "Re-analyse" }));
  expect(screen.getByText("Save or discard your unsaved edits in Cuts first.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Confirm re-analysis" })).toBeDisabled();
  fireEvent.change(start, { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm re-analysis" }));
  await screen.findByText(/Your current slots stay in use/);
  fireEvent.change(start, { target: { value: "1" } });
  state = run("ready"); await poll();
  expect(screen.getByText(/you have unsaved edits in Cuts\./)).toBeVisible();
  expect(start).toHaveValue(1);
  expect(onDone).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Discard unsaved edits and load the new slots" }));
  expect(onDone).toHaveBeenCalledTimes(1);
  expect(screen.queryByText(/you have unsaved edits in Cuts\./)).not.toBeInTheDocument();
});

it("is not offered in song projects", async () => {
  render(<ProjectColors projectId="one" hasFootage song />);
  await poll();
  expect(screen.queryByRole("button", { name: "Re-analyse" })).not.toBeInTheDocument();
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("/pacing"))).toBe(false);
});

it("names the step it is on and says that only the camera motion changed", async () => {
  const onDone = vi.fn();
  render(<ReanalysePacing projectId="one" onDone={onDone} />);
  await confirm();
  state = run("running", { stage: "Measuring camera motion" }); await poll();
  expect(screen.getByRole("status")).toHaveTextContent("Measuring camera motion");
  const note = "Camera motion was measured again: 35 of 52 reference shots move.";
  state = run("ready", { stage: null, summary: { ...found, kept_slots: 0, changed_slots: 0, needs_footage: [], notes: [note] } }); await poll();
  expect(screen.getByText(note)).toBeVisible();
  expect(screen.queryByText(/nothing changed/)).not.toBeInTheDocument();
  await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
});

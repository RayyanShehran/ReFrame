import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SequenceEditor } from "./sequence-editor";
import { RenderVideo } from "./render-video";

vi.mock("./assembly-review", () => ({ AssemblyReview: () => null }));

const a = "11111111-1111-4111-8111-111111111111", b = "22222222-2222-4222-8222-222222222222";
const clip = (id: string, name: string) => ({ id, name, primary: id === a, available: true, sha256: "a".repeat(64), metadata: { filename: `${name}.mp4`, size_bytes: 1000, duration_seconds: 5, width: 320, height: 180, video_codec: "h264", has_audio: id === a, audio_codec: id === a ? "aac" : null, frame_rate: 30, validation_status: "accepted", storage_status: "not_retained" } });
const library = { clips: [clip(a, "Camera A"), clip(b, "Camera B")], total_bytes: 2000, max_clips: 10, max_bytes: 500 * 1024 * 1024 };
const slots = [a,b,a].map((id,i) => ({ id: `00000000-0000-4000-8000-00000000000${i}`, clip_id: id, duration_frames: 30, source_start_frame: 0, source_end_frame: 30, output_start_frame: i*30, output_end_frame: (i+1)*30, reference_start_frame: i*30, reference_end_frame: (i+1)*30, source_hash: "a".repeat(64) }));
const saved = { status: "ready", message: null, sequence: { schema_version: 1, revision: 1, slots, output_frames: 90 } };
const ok = (data: unknown) => ({ ok: true, json: async () => data } as Response);
vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
afterEach(() => vi.unstubAllGlobals());

it("keeps trimmed drafts across slots, rejects short ranges, saves frames and restores", async () => {
  let result = saved;
  const onState = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/clips")) return ok(library);
    if (options.method === "POST") {
      const body = JSON.parse(options.body as string);
      expect(body.expected_revision).toBe(1);
      expect(body.slots[0]).toEqual({ id: slots[0].id, clip_id: a, duration_frames: 30, source_start_frame: 60, reference_start_frame: 0, reference_end_frame: 30 });
      expect(body.slots[2].clip_id).toBe(a);
      result = { ...saved, sequence: { ...saved.sequence, revision: 2, slots: slots.map((s,i) => i === 0 ? { ...s, source_start_frame: 60, source_end_frame: 90 } : s) } };
    }
    return ok(result);
  }));
  const view = render(<SequenceEditor projectId="project" onState={onState} />);
  const start = await screen.findByRole("spinbutton", { name: "Start (seconds)" });
  fireEvent.change(start, { target: { value: "4.5" } });
  expect(screen.getByRole("button", { name: "Save sequence" })).toBeDisabled();
  fireEvent.change(start, { target: { value: "2" } });
  expect(screen.getByRole("spinbutton", { name: "End (seconds)" })).toHaveValue(3);
  fireEvent.click(screen.getByRole("button", { name: /Slot 2 ·/ }));
  fireEvent.click(screen.getByRole("button", { name: /Slot 1 ·/ }));
  expect(screen.getByRole("spinbutton", { name: "Start (seconds)" })).toHaveValue(2);
  fireEvent.click(screen.getByRole("button", { name: "Save sequence" }));
  await waitFor(() => expect(onState).toHaveBeenLastCalledWith({ revision: 2, ready: true, dirty: false, busy: false, duration: 3,
    slots: [{ id: slots[0].id, clip: a, start: 60, end: 90 }, { id: slots[1].id, clip: b, start: 0, end: 30 }, { id: slots[2].id, clip: a, start: 0, end: 30 }] }));
  view.unmount();
  render(<SequenceEditor projectId="project" onState={onState} />);
  expect(await screen.findByRole("spinbutton", { name: "Start (seconds)" })).toHaveValue(2);
});

it("retains edits on conflict and confirms regeneration", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => url.endsWith("/clips") ? ok(library) : options.method === "POST" ? { ok: false, json: async () => ({ error: { message: "Sequence changed elsewhere." } }) } as Response : ok(saved)));
  render(<SequenceEditor projectId="project" onState={vi.fn()} />);
  fireEvent.change(await screen.findByRole("spinbutton", { name: "Start (seconds)" }), { target: { value: "2" } });
  fireEvent.click(screen.getByRole("button", { name: "Save sequence" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Sequence changed elsewhere.");
  expect(screen.getByRole("spinbutton", { name: "Start (seconds)" })).toHaveValue(2);
  fireEvent.click(screen.getByRole("button", { name: "Regenerate slots from reference pacing" }));
  expect(screen.getByRole("group", { name: "Confirm slot replacement" })).toBeInTheDocument();
});

it("sends the saved sequence revision and blocks unsaved edits", async () => {
  const fetch = vi.fn(async () => ok({ status: "idle", output: null, spec: null, outdated: false }));
  vi.stubGlobal("fetch", fetch);
  const state = { revision: 3, ready: true, dirty: false, busy: false, duration: 3 };
  const view = render(<RenderVideo projectId="project" revision={1} recipeReady dirty={false} busy={false} sequenceState={state} />);
  await screen.findByRole("combobox", { name: "Render mode" });
  fireEvent.change(screen.getByRole("combobox", { name: "Render mode" }), { target: { value: "sequence" } });
  fireEvent.click(screen.getByRole("button", { name: "Render video" }));
  await waitFor(() => expect(fetch.mock.calls.some(call => JSON.stringify(call).includes("expected_sequence_revision"))).toBe(true));
  view.rerender(<RenderVideo projectId="project" revision={1} recipeReady dirty={false} busy={false} sequenceState={{ ...state, dirty: true }} />);
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
});

it("keeps the actual reference association when slots are reordered", async () => {
  const fetcher = vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/clips")) return ok(library);
    if (options.method === "POST") {
      const body = JSON.parse(options.body as string);
      expect(body.slots.map((s: { reference_start_frame: number }) => s.reference_start_frame)).toEqual([30,0,60]);
      expect(body.slots[0].id).toBe(slots[1].id);
    }
    return ok(saved);
  });
  vi.stubGlobal("fetch", fetcher);
  render(<SequenceEditor projectId="project" onState={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Move slot 1 later" }));
  fireEvent.click(screen.getByRole("button", { name: "Save sequence" }));
  await waitFor(() => expect(fetcher.mock.calls.some(c => c[1].method === "POST")).toBe(true));
});

it("opens a schema 2 sequence (slots follow every pacing cut) and rejects unknown schema versions", async () => {
  let result: unknown = { ...saved, sequence: { ...saved.sequence, schema_version: 2 } };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ok(url.endsWith("/clips") ? library : result)));
  const view = render(<SequenceEditor projectId="project" onState={vi.fn()} />);
  expect(await screen.findByRole("button", { name: /Slot 3 ·/ })).toBeInTheDocument();
  expect(screen.queryByText("Invalid sequence response.")).not.toBeInTheDocument();
  view.unmount();
  result = { ...saved, sequence: { ...saved.sequence, schema_version: 3 } };
  render(<SequenceEditor projectId="project" onState={vi.fn()} />);
  expect(await screen.findByText("Invalid sequence response.")).toBeInTheDocument();
});

it("says how long a slot is black and previews it black there", async () => {
  const dark = slots.map((s, i) => i === 0 ? { ...s, black_in: 6 } : i === 2 ? { ...s, duration_frames: 36, source_end_frame: 36, black_out: 23 } : s);
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ok(url.endsWith("/clips") ? library : { ...saved, sequence: { ...saved.sequence, slots: dark, output_frames: 96 } })));
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  const onState = vi.fn();
  render(<SequenceEditor projectId="project" onState={onState} />);
  expect(await screen.findByRole("button", { name: "Slot 1 · 1.000 s · Camera A · Starts in black for 0.20 s" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Slot 2 · 1.000 s · Camera B" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Slot 3 · 1.200 s · Camera A · Ends in black for 0.77 s" }));
  expect(screen.getByText(/^Ends in black for 0\.77 s, as in the reference\./)).toBeInTheDocument();
  const video = screen.getByLabelText("Selected source video") as HTMLVideoElement;
  const at = (frame: number) => { video.currentTime = frame / 30; fireEvent.timeUpdate(video); return video.dataset.black === "true"; };
  // Looking through the clip by hand always shows the footage.
  expect(at(20)).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Preview selected range" }));
  expect([at(5), at(12.5), at(13), at(30)]).toEqual([false, false, true, true]);
  // It stops at the end of the range, still black.
  expect(at(36)).toBe(true);
  expect(at(20)).toBe(false);
  // A shorter slot keeps at least 3 frames of footage, as saving does.
  fireEvent.change(screen.getByRole("spinbutton", { name: "Slot duration (seconds)" }), { target: { value: "0.5" } });
  expect(screen.getByText(/^Ends in black for 0\.40 s/)).toBeInTheDocument();
});

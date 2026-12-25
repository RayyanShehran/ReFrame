import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ClipLibrary } from "./clip-library";
import { GuidedWorkspace, useWorkspaceReport } from "./guided-workspace";
import { ReferenceOcr } from "./reference-ocr";
import { SongPanel } from "./song-panel";
import { TranscriptionReview } from "./transcription-review";

const ok = (data: unknown) => ({ ok: true, json: async () => data } as Response);
afterEach(() => vi.unstubAllGlobals());
/** Whether the browser would ask before leaving the page. */
function asks() {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

it("asks before leaving Customize only while a section has unsaved edits, also when it is not the open one", () => {
  function Panel({ dirty }: { dirty: boolean }) { useWorkspaceReport("audio-settings", "audio", "Ready", undefined, dirty); return null; }
  const page = (dirty: boolean) => <GuidedWorkspace hasFootage><Panel dirty={dirty} /></GuidedWorkspace>;
  const view = render(page(false));
  expect(asks()).toBe(false);
  view.rerender(page(true));
  expect(asks()).toBe(true);
  view.rerender(page(false));  // Saved or discarded.
  expect(asks()).toBe(false);
  view.rerender(page(true));
  view.unmount();
  expect(asks()).toBe(false);
});

it("asks while a new part of the song or a clip name is not saved", async () => {
  const song = { filename: "song.m4a", size_bytes: 1000, duration_seconds: 60, audio_codec: "aac", sha256: "a".repeat(64), saved_at: "today" };
  const metadata = { filename: "old.mp4", size_bytes: 1000, duration_seconds: 1, width: 32, height: 24, video_codec: "h264", has_audio: false, audio_codec: null, frame_rate: 30, validation_status: "accepted", storage_status: "not_retained" };
  const clips = { clips: [{ id: "11111111-1111-4111-8111-111111111111", name: "Beach", primary: true, available: true, sha256: "a".repeat(64), metadata }], total_bytes: 1000, max_clips: 10, max_bytes: 500 * 1024 * 1024 };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ok(url.endsWith("/clips") ? clips : url.endsWith("/song") ? { status: "ready", song } : { status: "idle", message: null, failure_code: null, blueprint: null })));
  const panel = render(<SongPanel projectId="one" />);
  const start = await screen.findByLabelText(/^Start/);
  expect(asks()).toBe(false);
  fireEvent.change(start, { target: { value: "5" } });
  expect(asks()).toBe(true);
  fireEvent.change(start, { target: { value: "0" } });
  expect(asks()).toBe(false);
  panel.unmount();
  render(<ClipLibrary projectId="one" sourceKey="1" onSaved={() => {}} />);
  const name = await screen.findByLabelText("Clip name");
  expect(asks()).toBe(false);
  fireEvent.change(name, { target: { value: "Harbour" } });
  expect(asks()).toBe(true);
});

it("asks while proposed subtitles are corrected but not applied", async () => {
  const cue = { start: .5, end: 2, text: "Hello world." }, timeline = { mode: "whole", plan_revision: null, duration_seconds: 4 };
  const operation = { status: "ready", message: null, failure_code: null, operation_id: "one", stale: false, proposal: { cues: [cue], requested_language: "en", detected_language: "en", binding: { timeline }, model_revision: "pinned" } };
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => ok(url.endsWith("/apply")
    ? { cues: JSON.parse(options.body as string).cues, timeline, automatic_proposal_id: "one", provenance: "automatic_transcription" } : operation)));
  const onApply = vi.fn();
  render(<TranscriptionReview projectId="one" revision={0} draftToken="" hasText={false} busy={false} onApply={onApply} onBusy={() => {}} />);
  const text = await screen.findByLabelText("Proposed cue 1 text");
  expect(asks()).toBe(false);
  fireEvent.change(text, { target: { value: "Hello there." } });
  expect(asks()).toBe(true);
  // Applied cues are the caption editor's unsaved edits from here on.
  fireEvent.click(screen.getByRole("button", { name: /^Apply|^Use/ }));
  await waitFor(() => expect(onApply).toHaveBeenCalled());
  await waitFor(() => expect(asks()).toBe(false));
  expect(screen.getByLabelText("Proposed cue 1 text")).toHaveValue("Hello there.");
});

it("asks while text read from the reference is corrected but not applied", async () => {
  const cap = { available: true, method: "tesseract-fast-block-v1", token: "a".repeat(64), engine_version: "tesseract 5.5.3", assets_commit: "b".repeat(40), message: "Local OCR ready" };
  const frame = { project_id: "one", reference_operation_id: "22222222-2222-4222-8222-222222222222", source: { media_sha256: "c".repeat(64) }, requested_timestamp_seconds: 1, timestamp_seconds: 1, image: { width: 640, height: 360, png_base64: "iVBORw0KGgoAAA==" } };
  const rectangle = { x: .1, y: .4, width: .8, height: .4 };
  const proposal = { schema_version: 1, project_id: "one", source: frame.source, reference_operation_id: frame.reference_operation_id, requested_timestamp_seconds: 1, timestamp_seconds: 1, rectangle, language: "english", polarity: "light", ...cap, capability_token: cap.token, text: "Known caption", token: "d".repeat(64), processing_width: 640, processing_height: 200, preprocessing_attempts: 1 };
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options: RequestInit = {}) => ok(options.method === "POST" ? proposal : cap)));
  render(<ReferenceOcr projectId="one" frame={frame} rectangle={rectangle} polarity="light" disabled={false} onApply={() => {}} onBusy={() => {}} />);
  await waitFor(() => expect(screen.getByRole("button", { name: "Extract text from this region" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "Extract text from this region" }));
  const field = await screen.findByLabelText("Review extracted reference text");
  expect(asks()).toBe(false);
  fireEvent.change(field, { target: { value: "Known captions" } });
  expect(asks()).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Discard OCR proposal" }));
  expect(asks()).toBe(false);
});

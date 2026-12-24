import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { GradingControls, defaultControls, initialGrading, type GradingState } from "./grading-controls";
import { SlotNotice } from "./slot-notice";
const id = "11111111-1111-4111-8111-111111111111", hash = "a".repeat(64), key = `clip:${id}`;
const metadata = { filename: "texture.mp4", size_bytes: 1000, duration_seconds: 3, width: 320, height: 180, video_codec: "h264", has_audio: true, audio_codec: "aac", frame_rate: 30, validation_status: "accepted", storage_status: "not_retained" };
const library = { clips: [{ id, name: "Texture", primary: true, available: true, sha256: hash, metadata }], total_bytes: 1000, max_clips: 10, max_bytes: 500 * 1024 * 1024 };
const empty = { status: "idle", settings: { schema_version: 1, revision: 0, mode: "basic", controls: {}, shot_slots: [], updated_at: null }, entries: [], completed: 0, total: 0, message: null, failure_code: null };
const entry = { valid: true, message: null, match: { key, clip_id: id, slot_id: null, sequence_revision: null, source_hash: hash, reference: { source: { canonical_url: "https://www.tiktok.com/@fixture/video/1", media_sha256: hash } }, model: { algorithm: "regularized-encoded-tone-chroma-v1", warnings: ["Different content can bias matching."] }, prepared_at: "2026-10-07" } };
const sequence = { revision: null, ready: false, dirty: false, busy: false };
const ok = (data: unknown) => ({ ok: true, json: async () => data } as Response);
afterEach(() => vi.unstubAllGlobals());
it("prepares independently, explicitly saves transfer, preserves refinements and restores after remount", async () => {
  let saved: Omit<typeof empty, "entries"> & { entries: typeof entry[] } = empty; const posted: Record<string, unknown>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/clips")) return ok(library);
    if (url.endsWith("/sequence")) return ok({ status: "empty", sequence: null });
    if (url.endsWith("/prepare")) { saved = { ...saved, status: "ready", entries: [entry] }; return ok(saved); }
    if (options.method === "POST") {
      const body = JSON.parse(String(options.body)); posted.push(body);
      saved = { ...saved, settings: { ...saved.settings, mode: body.mode, controls: body.controls, shot_slots: body.shot_slots, revision: saved.settings.revision + 1 } };
    }
    return ok(saved);
  }));
  const state = vi.fn(); const props = { projectId: id, sourceKey: "one", analysesReady: true, sequence, onState: state };
  const view = render(<GradingControls {...props} />);
  await waitFor(() => expect(screen.getByRole("button", { name: "Match reference colors" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "Match reference colors" }));
  await screen.findByText("Prepared match");
  expect(screen.getByText(/Unsaved color changes/)).toBeInTheDocument();
  expect(posted).toHaveLength(0);
  await waitFor(() => expect(screen.getByLabelText(/Match strength/)).toBeEnabled());
  fireEvent.change(screen.getByLabelText(/Match strength/), { target: { value: "70" } });
  fireEvent.click(screen.getByRole("button", { name: "Save color mode and matches" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toMatchObject({ expected_revision: 0, mode: "transfer", controls: { [key]: { ...defaultControls, strength: .7 } } });
  await waitFor(() => expect(screen.getByRole("button", { name: "Save color mode and matches" })).toBeDisabled());
  view.unmount(); render(<GradingControls {...props} />);
  await waitFor(() => expect(screen.getByLabelText(/Match strength/)).toHaveValue("70"));
  fireEvent.click(screen.getByRole("button", { name: "Match reference colors" }));
  expect(screen.getByRole("group", { name: "Confirm color rematching" })).toBeInTheDocument();
});
it("saves Original without reference analysis and keeps an unsaved draft after a conflict", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/clips")) return ok(library);
    if (url.endsWith("/sequence")) return ok({ status: "empty", sequence: null });
    if (options.method === "POST") return { ok: false, json: async () => ({ error: { message: "Saved color mode changed. Reload; your draft is retained." } }) } as Response;
    return ok(empty);
  }));
  render(<GradingControls projectId={id} sourceKey="" analysesReady={false} sequence={sequence} onState={vi.fn()} />);
  await screen.findByLabelText("Color mode");
  fireEvent.change(screen.getByLabelText("Color mode"), { target: { value: "original" } });
  fireEvent.click(screen.getByRole("button", { name: "Save color mode and matches" }));
  await screen.findByRole("alert");
  expect(screen.getByLabelText("Color mode")).toHaveValue("original");
  expect(screen.getByText(/Unsaved color changes/)).toBeInTheDocument();
});

const slotIds = ["22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"];
const slotRow = (slot: string) => ({ id: slot, clip_id: id, source_start_frame: 0, source_end_frame: 30, reference_start_frame: 0, reference_end_frame: 30 });
const slotEntry = (slot: string, valid = true) => ({ ...entry, valid, match: { ...entry.match, key: `slot:${slot}`, slot_id: slot, sequence_revision: 1 } });
const strengthOf = (strength: number) => ({ ...defaultControls, strength });
const slotSettings = (slots = slotIds) => ({ schema_version: 1, revision: 4, mode: "transfer", controls: Object.fromEntries(slots.map(slot => [`slot:${slot}`, strengthOf(.7)])), shot_slots: slots, updated_at: null });
/** The color panel with the notice the editor shows next to Save and Render. */
function Panel({ revision = 1 }: { revision?: number }) {
  const [grading, setGrading] = useState<GradingState>(initialGrading);
  return <><GradingControls projectId={id} sourceKey="" analysesReady sequence={{ revision, ready: true, dirty: false, busy: false }} onState={setGrading} /><SlotNotice color={grading.rematch} busy={grading.busy} /></>;
}
it("names a moved slot, matches only it with unsaved edits in place, then saves those edits", async () => {
  let saved = { ...empty, status: "ready", settings: slotSettings(), entries: [entry, slotEntry(slotIds[0]), slotEntry(slotIds[1], false)] };
  const posted: { url: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/clips")) return ok(library);
    if (url.endsWith("/sequence")) return ok({ status: "ready", sequence: { slots: slotIds.map(slotRow) } });
    if (options.method === "POST") {
      posted.push({ url, body: JSON.parse(String(options.body)) });
      saved = url.endsWith("/prepare") ? { ...saved, entries: [entry, ...slotIds.map(slot => slotEntry(slot))] } : { ...saved, settings: { ...saved.settings, ...posted.at(-1)!.body, revision: 5 } };
    }
    return ok(saved);
  }));
  render(<Panel />);
  const match = await screen.findByRole("button", { name: "Match slot 2 again" });
  expect(match.closest(".banner")).toHaveTextContent("Slot 2 changed");
  fireEvent.change(screen.getByLabelText("Clip or slot to refine"), { target: { value: `slot:${slotIds[0]}` } });
  fireEvent.change(screen.getByLabelText(/Match strength/), { target: { value: "40" } });
  expect(match).toBeEnabled();
  fireEvent.click(match);
  await waitFor(() => expect(screen.queryByRole("button", { name: /Match slot 2/ })).not.toBeInTheDocument());
  expect(posted[0].url).toMatch(/\/grading\/prepare$/);
  expect(posted[0].body).toEqual({ expected_revision: 4, replace: false, shot_slots: [slotIds[1]], expected_sequence_revision: 1 });
  expect(screen.getByLabelText(/Match strength/)).toHaveValue("40");
  fireEvent.click(screen.getByRole("button", { name: "Save color mode and matches" }));
  await waitFor(() => expect(posted).toHaveLength(2));
  expect(posted[1].body).toMatchObject({ shot_slots: slotIds, controls: { [`slot:${slotIds[0]}`]: { strength: .4 }, [`slot:${slotIds[1]}`]: { strength: .7 } } });
});
it("drops only a removed slot from an open color draft and keeps the other slots' edits", async () => {
  let kept = slotIds; const posted: Record<string, unknown>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/clips")) return ok(library);
    if (url.endsWith("/sequence")) return ok({ status: "ready", sequence: { slots: kept.map(slotRow) } });
    if (options.method === "POST") posted.push(JSON.parse(String(options.body)));
    return ok({ ...empty, status: "ready", settings: slotSettings(kept), entries: [entry, ...kept.map(slot => slotEntry(slot))] });
  }));
  const view = render(<Panel />);
  await screen.findByText(/Saved color mode:/);
  kept = [slotIds[0]];
  view.rerender(<Panel revision={2} />);
  await waitFor(() => expect(screen.getByLabelText("Clip or slot to refine").querySelectorAll("option")).toHaveLength(2));
  expect(screen.getByText(/Saved color mode:/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Clip or slot to refine"), { target: { value: `slot:${slotIds[0]}` } });
  fireEvent.change(screen.getByLabelText(/Match strength/), { target: { value: "40" } });
  fireEvent.click(screen.getByRole("button", { name: "Save color mode and matches" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toMatchObject({ shot_slots: [slotIds[0]], controls: { [`slot:${slotIds[0]}`]: { strength: .4 } } });
  expect(Object.keys(posted[0].controls as object)).toEqual([`slot:${slotIds[0]}`]);
});

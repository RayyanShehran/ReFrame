import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { FramingControls, type FramingState } from "./framing-controls";
import { SlotNotice } from "./slot-notice";

const initial = { status: "default", settings: { schema_version: 1, revision: 0, format: "original", fit: "fit", horizontal: .5, vertical: .5 } };
const geometry = { display_width: 640, display_height: 360, original_width: 640, original_height: 360 };
const ok = (data: unknown) => ({ ok: true, json: async () => data } as Response);
afterEach(() => vi.unstubAllGlobals());

it("disables both crop axes for an exact square despite floating point scaling", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ok(url.endsWith("/source") ? { display_width: 169, display_height: 169, original_width: 168, original_height: 168 } : initial)));
  render(<FramingControls projectId="one" onState={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText("Output format"), { target: { value: "square" } });
  fireEvent.change(screen.getByLabelText("How footage fits"), { target: { value: "fill" } });
  await screen.findByText(/Draft canvas: 720 × 720/);
  expect(screen.getByLabelText("Horizontal crop position")).toBeDisabled();
  expect(screen.getByLabelText("Vertical crop position")).toBeDisabled();
});

it("saves framing, restores it and keeps Reset as a draft change", async () => {
  let saved = initial;
  const fetcher = vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/source")) return ok(geometry);
    if (options.method === "POST") {
      const body = JSON.parse(options.body as string);
      expect(body).toMatchObject({ expected_revision: 0, format: "square", fit: "fill", horizontal: .8, vertical: .5 });
      saved = { status: "ready", settings: { ...initial.settings, ...body, revision: 1 } };
    }
    return ok(saved);
  });
  vi.stubGlobal("fetch", fetcher);
  const state = vi.fn();
  const view = render(<FramingControls projectId="one" onState={state} />);
  fireEvent.change(await screen.findByLabelText("Output format"), { target: { value: "square" } });
  fireEvent.change(screen.getByLabelText("How footage fits"), { target: { value: "fill" } });
  await waitFor(() => expect(screen.getByLabelText("Horizontal crop position")).toBeEnabled());
  expect(screen.getByLabelText("Vertical crop position")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Horizontal crop position"), { target: { value: "80" } });
  fireEvent.click(screen.getByRole("button", { name: "Save framing" }));
  expect(await screen.findByText(/Framing saved.*Revision 1.*Square.*720 × 720/)).toBeInTheDocument();
  view.unmount();
  render(<FramingControls projectId="one" onState={state} />);
  expect(await screen.findByLabelText("Output format")).toHaveValue("square");
  expect(screen.getByLabelText("Horizontal crop position")).toHaveValue("80");
  fireEvent.click(screen.getByRole("button", { name: "Reset framing" }));
  expect(screen.getByLabelText("Output format")).toHaveValue("original");
  expect(screen.getByText(/Unsaved framing changes/)).toBeInTheDocument();
  expect(fetcher.mock.calls.filter(([, options]) => options.method === "POST")).toHaveLength(1);
});

it("uses normalized display geometry for crop axes and retains draft after conflict", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/source")) return ok({ ...geometry, display_width: 360, display_height: 1280, original_width: 360, original_height: 1280 });
    if (options.method === "POST") return { ok: false, json: async () => ({ error: { code: "revision_conflict", message: "Framing changed elsewhere." } }) } as Response;
    return ok(initial);
  }));
  render(<FramingControls projectId="one" onState={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText("Output format"), { target: { value: "landscape" } });
  fireEvent.change(screen.getByLabelText("How footage fits"), { target: { value: "fill" } });
  await waitFor(() => expect(screen.getByLabelText("Vertical crop position")).toBeEnabled());
  expect(screen.getByLabelText("Horizontal crop position")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Vertical crop position"), { target: { value: "20" } });
  fireEvent.click(screen.getByRole("button", { name: "Save framing" }));
  expect(await screen.findByText("Framing changed elsewhere.")).toBeInTheDocument();
  expect(screen.getByLabelText("Vertical crop position")).toHaveValue("20");
  expect(screen.getByText(/Unsaved framing changes/)).toBeInTheDocument();
});

it("keeps selected-slot drafts, hides saved previews after edits, and restores overrides", async () => {
  const a = "11111111-1111-4111-8111-111111111111", b = "22222222-2222-4222-8222-222222222222";
  const picture = { width: 2, height: 2, png_base64: "iVBORw0KGgoAAA==" };
  let saved = { status: "ready", settings: { ...initial.settings, format: "square", fit: "automatic", bars: "auto", slots: {}, canvas: null, decisions: {}, revision: 1 } };
  const grading = { revision: 1, mode: "original" as const, ready: true, dirty: false, busy: false, sequenceReady: true, sequenceRevision: 2, choices: [a,b].map((id,i) => ({ key: `slot:${id}`, name: `Shot ${i+1}`, clipId: id, slotId: id, start: 0, end: 1, version: "v1" })) };
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes("/source")) return ok(geometry);
    if (url.endsWith("/frame-preview")) return ok({ edited: picture, framing_revision: saved.settings.revision, grading_revision: 1, slot_id: a, framing_note: "Center Fill" });
    if (options.method === "POST") {
      const body = JSON.parse(options.body as string);
      saved = { ...saved, settings: { ...saved.settings, ...body, revision: saved.settings.revision+1 } };
    }
    return ok(saved);
  }));
  const view = render(<FramingControls projectId="one" onState={vi.fn()} grading={grading} />);
  await screen.findByLabelText("Slot to frame");
  fireEvent.click(screen.getByRole("button", { name: "Update saved framing preview" }));
  expect(await screen.findByAltText(/Actual selected footage/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Slot framing"), { target: { value: "fill" } });
  fireEvent.change(screen.getByLabelText("Slot zoom"), { target: { value: "1.25" } });
  expect(screen.queryByAltText(/Actual selected footage/)).not.toBeInTheDocument();
  expect(screen.getByText(/Preview pending/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Slot to frame"), { target: { value: `slot:${b}` } });
  fireEvent.change(screen.getByLabelText("Slot to frame"), { target: { value: `slot:${a}` } });
  expect(screen.getByLabelText("Slot zoom")).toHaveValue("1.25");
  fireEvent.click(screen.getByRole("button", { name: "Save framing" }));
  await screen.findByText(/Framing saved.*Revision 2/);
  view.unmount();
  render(<FramingControls projectId="one" onState={vi.fn()} grading={grading} />);
  expect(await screen.findByLabelText("Slot zoom")).toHaveValue("1.25");
  fireEvent.click(screen.getByRole("button", { name: "Reset selected slot to automatic" }));
  expect(screen.getByLabelText("Slot framing")).toHaveValue("automatic");
  expect(screen.getByText(/Unsaved framing changes/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Embedded-bar removal"), { target: { value: "off" } });
  expect(screen.getByLabelText("Top border trim")).toBeDisabled();
});


it("chooses default embedded-bar removal from a segmented radio group and saves it", async () => {
  const posts: unknown[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.endsWith("/source")) return ok(geometry);
    if (options.method === "POST") { const body = JSON.parse(options.body as string); posts.push(body); return ok({ status: "ready", settings: { ...initial.settings, ...body, revision: 1 } }); }
    return ok(initial);
  }));
  render(<FramingControls projectId="one" onState={vi.fn()} />);
  const group = await screen.findByRole("group", { name: "Default embedded-bar removal" });
  const off = screen.getByRole("radio", { name: "Off" }), auto = screen.getByRole("radio", { name: "Auto (confident borders only)" });
  expect(group).toContainElement(auto);
  expect(off).toBeChecked();
  fireEvent.click(auto);
  expect(auto).toBeChecked();
  expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Save framing" }));
  await waitFor(() => expect(posts).toHaveLength(1));
  expect(posts[0]).toMatchObject({ bars: "auto" });
});

const slotIds = ["22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444"];
const wide = { fit: "fill", horizontal: .2, vertical: .5, zoom: 1, bars: "auto" };
it("names a slot whose range moved and refreshes its saved framing without touching the draft", async () => {
  const decision = (start: number) => ({ insets: [0, 0, 0, 0], note: "", clip_id: slotIds[0], start_frame: start, end_frame: start + 30 });
  // The third framed slot was removed from the sequence; the second one moved by three frames.
  const saved = { status: "ready", settings: { ...initial.settings, revision: 3, format: "square", fit: "automatic", bars: "auto", canvas: [720, 720], slots: { [slotIds[1]]: wide, [slotIds[2]]: wide }, decisions: { [slotIds[0]]: decision(0), [slotIds[1]]: decision(60), [slotIds[2]]: decision(90) } } };
  const posted: { expected_revision: number; fit: string; slots: object }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes("/source")) return ok(geometry);
    if (options.method !== "POST") return ok(saved);
    posted.push(JSON.parse(String(options.body)));
    return ok({ ...saved, settings: { ...saved.settings, revision: 4, slots: posted[0].slots, decisions: { [slotIds[0]]: decision(0), [slotIds[1]]: decision(63) } } });
  }));
  const sequence = { revision: 2, ready: true, dirty: false, busy: false, slots: [{ id: slotIds[0], clip: slotIds[0], start: 0, end: 30 }, { id: slotIds[1], clip: slotIds[0], start: 63, end: 93 }] };
  function Host() {
    const [state, setState] = useState<FramingState>({ revision: null, ready: false, dirty: false, busy: false });
    return <><FramingControls projectId="one" sequence={sequence} onState={setState} /><SlotNotice framing={state.refresh} busy={state.busy} /></>;
  }
  render(<Host />);
  const update = await screen.findByRole("button", { name: "Update slot 2" });
  expect(update.closest(".banner")).toHaveTextContent("Slot 2 changed, so its framing needs updating");
  fireEvent.change(screen.getByLabelText("How footage fits"), { target: { value: "fit" } });
  fireEvent.click(update);
  await waitFor(() => expect(screen.queryByRole("button", { name: "Update slot 2" })).not.toBeInTheDocument());
  expect(posted).toHaveLength(1);
  expect(posted[0]).toMatchObject({ expected_revision: 3, fit: "automatic", slots: { [slotIds[1]]: wide } });
  expect(Object.keys(posted[0].slots)).toEqual([slotIds[1]]);
  expect(screen.getByLabelText("How footage fits")).toHaveValue("fit");
});

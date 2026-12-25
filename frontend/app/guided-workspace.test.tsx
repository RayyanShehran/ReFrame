import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { GuidedWorkspace, WorkspaceSection, WorkspaceSurface, useWorkspaceNavigation, useWorkspaceReport } from "./guided-workspace";
import { ColorRecipe } from "./color-recipe";
import { RenderVideo } from "./render-video";

vi.mock("./edit-plan", () => ({ EditPlan: () => null }));
vi.mock("./audio-choices", async (original) => ({ ...await original<typeof import("./audio-choices")>(), AudioChoices: () => null }));
vi.mock("./caption-editor", () => ({ CaptionEditor: () => null }));
vi.mock("./framing-controls", async (original) => ({ ...await original<typeof import("./framing-controls")>(), FramingControls: () => null }));
const values = { brightness: .1, contrast: 1, saturation: 1 };
const saved = { status: "ready", recipe: { schema_version: 1, suggestion_algorithm_version: "sampled-color-ratios-v1", suggested: values, selected: values, strength: .5, revision: 1, updated_at: "today", explanations: [] }, effective: { ...values, brightness: .05 }, message: null };
const idle = { status: "idle", output: null, spec: null, outdated: false, message: null, failure_code: null };
afterEach(() => vi.unstubAllGlobals());

function SourceStatus({ working = false }: { working?: boolean }) {
  useWorkspaceReport("reference-media", "reference", "Ready");
  useWorkspaceReport("style-blueprint", "style", "Ready");
  useWorkspaceReport("footage-color", "style", working ? "Working" : "Ready", "Analyzing footage colors…");
  useWorkspaceReport("audio-settings", "audio", "Ready");
  useWorkspaceReport("caption-settings", "audio", "Ready");
  useWorkspaceReport("transcription", "audio", "Needs input");
  return null;
}

it("keeps a real unsaved recipe across sections without fetching or saving it again", async () => {
  const fetcher = vi.fn(async (url: string) => ({ ok: true, json: async () => url.endsWith("/color-recipe") ? saved : idle } as Response));
  vi.stubGlobal("fetch", fetcher);
  render(<GuidedWorkspace hasFootage><ColorRecipe projectId="one" analysesReady /></GuidedWorkspace>);
  fireEvent.click(screen.getByRole("button", { name: "Color" }));
  const slider = await screen.findByRole("slider", { name: /Brightness offset/ });
  fireEvent.change(slider, { target: { value: "-.15" } });
  const count = fetcher.mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Audio" }));
  expect(slider).not.toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Color" }));
  expect(slider).toBeVisible();
  expect(slider).toHaveValue("-0.15");
  expect(screen.getByRole("button", { name: "Save recipe" })).toBeEnabled();
  expect(fetcher).toHaveBeenCalledTimes(count);
});

it("does not require optional cuts or captions to render a whole clip", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => idle } as Response)));
  render(<GuidedWorkspace hasFootage><SourceStatus /><WorkspaceSection section="export"><RenderVideo projectId="one" revision={1} recipeReady dirty={false} busy={false} planState={{ revision: null, ready: false, dirty: true, busy: false }} /></WorkspaceSection></GuidedWorkspace>);
  fireEvent.click(screen.getByRole("button", { name: "Export" }));
  await screen.findByText(/Whole clip · Cuts optional/);
  expect(screen.getByRole("button", { name: "Render video" })).toBeEnabled();
  expect(screen.getByText(/Saved captions: disabled/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Audio" })).toHaveAccessibleDescription("Ready");
  fireEvent.change(screen.getByLabelText("Render mode"), { target: { value: "cuts" } });
  expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
});

it("links an actual render blocker to its section without starting work", async () => {
  const fetcher = vi.fn<(url: string, options: RequestInit) => Promise<Response>>(async () => ({ ok: true, json: async () => idle } as Response));
  vi.stubGlobal("fetch", fetcher);
  render(<GuidedWorkspace hasFootage><SourceStatus /><WorkspaceSection section="export"><RenderVideo projectId="one" revision={1} recipeReady dirty={false} busy={false} audioState={{ revision: 2, ready: true, dirty: true, busy: false }} /></WorkspaceSection><WorkspaceSection section="audio"><p>Audio draft editor</p></WorkspaceSection></GuidedWorkspace>);
  fireEvent.click(screen.getByRole("button", { name: "Export" }));
  expect(await screen.findByRole("button", { name: "Render video" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Open Audio" }));
  expect(screen.getByText("Audio draft editor")).toBeVisible();
  await waitFor(() => expect(screen.getByRole("heading", { name: "Audio" })).toHaveFocus());
  expect(fetcher.mock.calls.every(call => (call[1] as RequestInit | undefined)?.method !== "POST")).toBe(true);
});

it("resets section, draft and running status when switching project identity", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => ({ ok: true, json: async () => url.endsWith("/color-recipe") ? saved : idle } as Response)));
  const view = render(<GuidedWorkspace key="one" hasFootage><SourceStatus working /><ColorRecipe projectId="one" analysesReady /></GuidedWorkspace>);
  fireEvent.click(screen.getByRole("button", { name: "Color" }));
  fireEvent.change(await screen.findByRole("slider", { name: /Brightness offset/ }), { target: { value: "-.2" } });
  expect(screen.getByText("Analyzing footage colors…")).toBeVisible();
  view.rerender(<GuidedWorkspace key="two" hasFootage><SourceStatus /><ColorRecipe projectId="two" analysesReady /></GuidedWorkspace>);
  expect(screen.getByRole("button", { name: "Cuts" })).toHaveAttribute("aria-current", "page");
  expect(screen.queryByText("Analyzing footage colors…")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Color" }));
  expect(await screen.findByRole("slider", { name: /Brightness offset/ })).toHaveValue("0.1");
  expect(screen.getByRole("button", { name: "Save recipe" })).toBeDisabled();
});

it("uses the compact section picker without remounting drafts and focuses the selected heading", async () => {
 vi.stubGlobal("fetch", vi.fn(async (url: string) => ({ok: true, json: async () => url.endsWith("/color-recipe") ? saved : idle} as Response)));
 render(<GuidedWorkspace hasFootage><SourceStatus /><ColorRecipe projectId="one" analysesReady /></GuidedWorkspace>);
 const picker = screen.getByLabelText("Editing section");
 fireEvent.change(picker, {target: {value: "style"}});
 const slider = await screen.findByRole("slider", {name: /Brightness offset/});
 fireEvent.change(slider, {target: {value: "-.15"}});
 fireEvent.change(picker, {target: {value: "audio"}});
 await waitFor(() => expect(screen.getByRole("heading", {name: "Audio"})).toHaveFocus());
 fireEvent.change(picker, {target: {value: "style"}});
 expect(slider).toHaveValue("-0.15");
 expect(screen.getByRole("button", {name: "Save recipe"})).toBeEnabled();
 expect(picker).toHaveValue("style");
 expect(screen.getByRole("option", {name: "Audio · Ready"})).toBeInTheDocument();
});


function SelectionProbe() {
  const navigation = useWorkspaceNavigation();
  return <><button onClick={() => navigation?.select({kind: "slot", id: "slot-one", label: "Sequence slot 1", time: 2})}>Select test slot</button><button onClick={() => navigation?.select({kind: "cue", id: "0", label: "Caption cue 1", time: 3})}>Select test cue</button><output aria-label="Selection">{navigation?.selection?.id}</output></>;
}
it("retains independent slot and cue selection while categories change", () => {
 render(<GuidedWorkspace hasFootage><SelectionProbe /></GuidedWorkspace>);
 fireEvent.click(screen.getByRole("button", {name: "Select test slot"}));
 fireEvent.click(screen.getByRole("button", {name: "Color"}));
 expect(screen.getByLabelText("Selection")).toHaveTextContent("slot-one");
 fireEvent.click(screen.getByRole("button", {name: "Select test cue"}));
 expect(screen.getByLabelText("Selection")).toHaveTextContent("0");
 fireEvent.click(screen.getByRole("button", {name: "Color"}));
 expect(screen.getByLabelText("Selection")).toHaveTextContent("slot-one");
 fireEvent.click(screen.getByRole("button", {name: "Captions"}));
 expect(screen.getByLabelText("Selection")).toHaveTextContent("0");
});


function PartialCaptionStatus() {
 useWorkspaceReport("caption-settings", "captions", "Ready");
 useWorkspaceReport("caption-proposal", "captions", "Needs attention");
 return null;
}
it("flags incomplete recognition even when the separate saved caption track is valid", () => {
 render(<GuidedWorkspace hasFootage><PartialCaptionStatus /></GuidedWorkspace>);
 expect(screen.getByRole("button", {name:"Captions"})).toHaveAccessibleDescription("Needs attention");
});

function DirtyAudio() {
 useWorkspaceReport("audio-settings", "audio", "Ready", undefined, true);
 return null;
}
it("dots rail sections that need attention or hold unsaved edits and keeps their state as the description", () => {
 const view = render(<GuidedWorkspace hasFootage><PartialCaptionStatus /><DirtyAudio /></GuidedWorkspace>);
 const dot = (name: string) => screen.getByRole("button", {name}).querySelector(".rail-dot");
 expect(dot("Captions")).toHaveAttribute("aria-hidden", "true");
 expect(dot("Audio")).toBeInTheDocument();
 expect(screen.getByRole("button", {name: "Audio"})).toHaveAccessibleDescription("Unsaved");
 expect(dot("Media")).toBeNull();
 expect(dot("Export")).toBeNull();
 expect(view.container.querySelectorAll(".rail-dot")).toHaveLength(2);
});

it("shows the unsaved-edits banner only at the top of the affected section's inspector", () => {
 const view = render(<GuidedWorkspace hasFootage><DirtyAudio /></GuidedWorkspace>);
 expect(screen.queryByText(/Unsaved edits/)).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole("button", {name: "Audio"}));
 const banner = screen.getByText(/Unsaved edits in Audio/);
 expect(banner).toHaveClass("banner", "banner-warning");
 expect(banner).toHaveAttribute("role", "status");
 const body = view.container.querySelector(".editor-inspector-body")!;
 expect(body.firstElementChild).toBe(banner);
 expect(banner.compareDocumentPosition(screen.getByRole("heading", {name: "Audio"})) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
 fireEvent.click(screen.getByRole("button", {name: "Color"}));
 expect(screen.queryByText(/Unsaved edits/)).not.toBeInTheDocument();
});

it("fills the header slots with a Working badge and a Render video shortcut that opens Export", async () => {
 const status = document.body.appendChild(document.createElement("div")), action = document.body.appendChild(document.createElement("div"));
 const view = render(<GuidedWorkspace hasFootage headerStatusTarget={status} headerActionTarget={action}><SourceStatus working /></GuidedWorkspace>);
 expect(within(status).getByText("Working")).toHaveClass("badge-working");
 fireEvent.click(within(action).getByRole("button", {name: "Render video"}));
 await waitFor(() => expect(screen.getByRole("heading", {name: "Export"})).toHaveFocus());
 expect(within(action).queryByRole("button", {name: "Render video"})).not.toBeInTheDocument();
 view.rerender(<GuidedWorkspace hasFootage headerStatusTarget={status} headerActionTarget={action}><SourceStatus /></GuidedWorkspace>);
 expect(within(status).queryByText("Working")).not.toBeInTheDocument();
 status.remove(); action.remove();
});

it("shows only the active section's buttons in the inspector footer and keeps them inline outside the editor", () => {
 const view = render(<GuidedWorkspace hasFootage><WorkspaceSection section="audio"><WorkspaceSurface name="footer"><button>Save audio</button></WorkspaceSurface></WorkspaceSection><WorkspaceSection section="framing"><WorkspaceSurface name="footer"><button>Save framing</button></WorkspaceSurface></WorkspaceSection></GuidedWorkspace>);
 const footer = view.container.querySelector(".editor-inspector-footer")!;
 expect(footer).toBeEmptyDOMElement();
 fireEvent.click(screen.getByRole("button", {name: "Audio"}));
 expect(within(footer as HTMLElement).getByRole("button", {name: "Save audio"})).toBeVisible();
 expect(screen.queryByRole("button", {name: "Save framing"})).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole("button", {name: "Framing"}));
 expect(within(footer as HTMLElement).getByRole("button", {name: "Save framing"})).toBeVisible();
 expect(screen.queryByRole("button", {name: "Save audio"})).not.toBeInTheDocument();
 view.unmount();
 render(<WorkspaceSurface name="footer"><button>Save inline</button></WorkspaceSurface>);
 expect(screen.getByRole("button", {name: "Save inline"})).toBeVisible();
});

it("opens on the section in the address and keeps the address on the open section", () => {
  window.history.replaceState(null, "", "/?project=one&edit=captions");
  const onSection = vi.fn();
  const view = render(<GuidedWorkspace hasFootage onSection={onSection}><p /></GuidedWorkspace>);
  expect(screen.getByRole("heading", { name: "Captions" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Framing" }));
  expect(onSection).toHaveBeenLastCalledWith("framing");
  view.unmount();
  // A song project has no Color section.
  window.history.replaceState(null, "", "/?project=one&edit=style");
  render(<GuidedWorkspace hasFootage song><p /></GuidedWorkspace>);
  expect(screen.getByRole("heading", { name: "Cuts" })).toBeInTheDocument();
  window.history.replaceState(null, "", "/");
});

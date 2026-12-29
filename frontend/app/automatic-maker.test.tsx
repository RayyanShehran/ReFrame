import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AutomaticMaker } from "./automatic-maker";
import { sections } from "./guided-workspace";
vi.mock("./workspace", () => ({ Workspace: ({ onDeleted, onRendered, generated }: { onDeleted?: (id: string) => void; onRendered?: () => void; generated?: number }) => <div data-testid="editor" data-generated={generated}>Advanced editor<button onClick={onRendered}>Report render</button><input aria-label="Custom caption draft" defaultValue="Saved" /><button onClick={() => onDeleted?.("11111111-1111-4111-8111-111111111111")}>Report deletion</button></div> }));
const pid = "11111111-1111-4111-8111-111111111111";
const metadata = { filename: "clip.mp4", size_bytes: 1000, duration_seconds: 3, width: 64, height: 64, video_codec: "h264", has_audio: false, audio_codec: null, frame_rate: 30, validation_status: "accepted", storage_status: "not_retained" };
const library = (count: number) => ({ clips: Array.from({ length: count }, (_, i) => ({ id: `11111111-1111-4111-8111-${String(i).padStart(12,"0")}`, name: `Clip ${i}`, primary: i===0, available: true, sha256: "a".repeat(64), metadata })), total_bytes: count*1000, max_clips: 10, max_bytes: 500*1024*1024 });
const ok = (value: unknown) => ({ ok: true, json: async () => value } as Response);
afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState(null,"","/"); });
it("accepts multiple clips before a link, uploads sequentially and starts one persisted generation", async () => {
  window.history.replaceState(null,"","/");
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(()=>"blob:fixture"), revokeObjectURL: vi.fn() }));
  let count = 0, running = false, revision = 0;
  const uploads: string[] = [], requests: string[] = [];
  class Upload {
    upload = { onprogress: null }; status=200; responseText=""; onload: (()=>void)|null=null; onabort:(()=>void)|null=null; onerror=null; ontimeout=null; timeout=0;
    open() {} abort() { this.onabort?.(); }
    send(body: FormData) { uploads.push((body.get("file") as File).name); count++; this.responseText=JSON.stringify(library(count)); queueMicrotask(()=>this.onload?.()); }
  }
  vi.stubGlobal("XMLHttpRequest", Upload);
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit={}) => {
    if (url.endsWith("/clips")) return ok(library(count));
    if (url.endsWith("/generation")) {
      if(options.method==="POST") { expect(uploads).toEqual(["first.mp4","second.mov"]); running=true; revision=1; requests.push(url); }
      return ok({project_id:pid, revision, operation_id:null,status:running?"running":"idle",stage:running?"Reading reference":null,output_id:null,notices:[],options:null,message:null,failure_code:null});
    }
    if (options.method==="POST") { requests.push(url); return ok({id:pid,name:"My ReFrame video",reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}}); }
    return ok([]);
  }));
  render(<AutomaticMaker />);
  await waitFor(()=>expect(screen.getByLabelText("Choose your clips")).toBeEnabled());
  expect(screen.getByLabelText("Choose your clips")).toHaveAttribute("multiple");
  fireEvent.change(screen.getByLabelText("Choose your clips"),{target:{files:[new File(["fixture"],"first.mp4"),new File(["fixture"],"second.mov")]}});
  expect(screen.getByText("first.mp4")).toBeInTheDocument();
  expect(screen.queryByText("Advanced editor")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("TikTok reference link"),{target:{value:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
  fireEvent.click(screen.getByRole("button",{name:"Generate video"}));
  await screen.findByText("Reading reference");
  expect(requests).toHaveLength(2); expect(uploads).toHaveLength(2);
});
it("restores the saved generation and playable output without opening Customize", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  vi.stubGlobal("fetch",vi.fn(async (url:string)=> {
    if(url.endsWith("/clips")) return ok(library(2));
    if(url.endsWith("/render")) return ok({output:{output_id:"saved-output"}});
    if(url.endsWith("/generation")) return ok({project_id:pid,revision:3,status:"ready",stage:"Rendering",output_id:"saved-output",options:{audio:"mute",captions:"off",allow_reused_ranges:false},notices:[],failure_code:null,message:null});
    if(url.endsWith(pid)) return ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video");
  await waitFor(()=>expect(screen.getByLabelText("Audio")).toHaveValue("mute"));
  expect(screen.getByLabelText("Captions")).toHaveValue("off");
  expect(screen.getByRole("link",{name:"Download video"})).toHaveAttribute("href",expect.stringContaining("saved-output/download"));
  expect(screen.getByRole("link",{name:"Download video"})).toHaveAttribute("target","_blank");  // Unsaved edits in the hidden editor must not ask here.
  expect(screen.queryByText("Advanced editor")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  expect(screen.getByText("Advanced editor")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Custom caption draft"),{target:{value:"My unsaved correction"}});
  fireEvent.click(screen.getByRole("button",{name:"Close Customize"}));
  expect(screen.getByText("Advanced editor")).not.toBeVisible();
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  expect(screen.getByLabelText("Custom caption draft")).toHaveValue("My unsaved correction");
});

it("offers direct measurement continuation for a visual limit without reopening or uploading clips", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  let continued = false;
  const starts: unknown[] = [];
  vi.stubGlobal("fetch",vi.fn(async (url:string, init:RequestInit={})=> {
    if(url.endsWith("/clips")) return ok(library(3));
    if(url.endsWith("/render")) return ok({output:{output_id:"previous-output"}});
    if(url.endsWith("/generation")) {
      if(init.method === "POST") { starts.push(JSON.parse(init.body as string)); continued = true; }
      return ok({project_id:pid,revision:continued?3:2,status:continued?"running":"failed",stage:"Choosing your clips",output_id:null,options:{audio:"mute",captions:"off",allow_reused_ranges:false},notices:[],failure_code:continued?null:"sample_limit",message:continued?null:"Visual coverage unavailable"});
    }
    if(url.endsWith(pid)) return ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  fireEvent.click(await screen.findByRole("button",{name:"Continue using motion and scenes"}));
  await waitFor(()=>expect(starts).toHaveLength(1));
  expect(starts[0]).toMatchObject({expected_revision:2,matching_mode:"measurements",audio:"mute",captions:"off"});
  expect(screen.queryByText("Advanced editor")).not.toBeInTheDocument();
  expect(screen.getByLabelText("Generated video")).toHaveAttribute("src",expect.stringContaining("previous-output"));
});

it.each(["Retry caption reading", "Continue without captions", "Use detected captions"])("offers %s beside incomplete reading without repeating upload or requiring Customize", async (action) => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  const starts: Record<string,unknown>[] = [];
  vi.stubGlobal("fetch",vi.fn(async (url:string, init:RequestInit={})=> {
    if(url.endsWith("/clips")) return ok(library(3));
    if(url.endsWith("/render")) return ok({output:{output_id:"previous-output"}});
    if(url.endsWith("/generation")) {
      if(init.method === "POST") starts.push(JSON.parse(init.body as string));
      return ok({project_id:pid,revision:3,status:starts.length?"running":"failed",stage:"Recreating captions",output_id:null,options:{audio:"reference",captions:"reference",allow_reused_ranges:false},notices:[],failure_code:"caption_partial",message:"Caption reading is incomplete.",caption_review:{cues:[{start:1,end:2,text:"Reliable words"}],unreadable_samples:2}});
    }
    if(url.endsWith(pid)) return ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  await screen.findByRole("button",{name:"Retry caption reading"});
  expect(screen.getByRole("button",{name:"Use detected captions"})).toBeDisabled();
  if(action === "Use detected captions") fireEvent.click(screen.getByRole("checkbox",{name:/I want to export these incomplete captions/}));
  fireEvent.click(screen.getByRole("button",{name:action}));
  await waitFor(()=>expect(starts).toHaveLength(1));
  expect(starts[0]).toMatchObject({expected_revision:3,captions:action==="Continue without captions"?"off":"reference",accept_partial_captions:action==="Use detected captions"});
  expect(screen.queryByText("Advanced editor")).not.toBeInTheDocument();
  expect(screen.getByLabelText("Generated video")).toHaveAttribute("src",expect.stringContaining("previous-output"));
});

it("shows three numbered create steps and usage from saved and queued clips", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(()=>"blob:fixture"), revokeObjectURL: vi.fn() }));
  const saved = { ...library(2), total_bytes: 3 * 1024 * 1024 };
  vi.stubGlobal("fetch",vi.fn(async (url:string)=> {
    if(url.endsWith("/clips")) return ok(saved);
    if(url.endsWith("/render")) return ok({output:null});
    if(url.endsWith("/generation")) return ok({project_id:pid,revision:0,status:"idle",stage:null,output_id:null,options:null,notices:[],failure_code:null,message:null});
    if(url.endsWith(pid)) return ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  const steps = within(screen.getByRole("list", { name: "Create steps" })).getAllByRole("heading", { level: 2 });
  expect(steps.map(step => step.textContent)).toEqual(["Reference link", "Clips", "Audio and captions"]);
  expect(await screen.findByText("2 of 10 · 3.0 of 500 MiB")).toBeInTheDocument();
  expect(screen.getByText("Clip 0")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Choose your clips"),{target:{files:[new File([new Uint8Array(1024 * 1024)],"third.mp4")]}});
  expect(screen.getByText("3 of 10 · 4.0 of 500 MiB")).toBeInTheDocument();
});

it("previews a valid link's title and creator after a pause, aborting requests for links that changed", async () => {
  const inspected: { url: string; signal: AbortSignal }[] = [];
  let answer: ((value: Response) => void) | null = null;
  vi.stubGlobal("fetch", vi.fn((url: string, init: RequestInit = {}) => {
    if (url.endsWith("/api/references/inspect")) {
      inspected.push({ url: JSON.parse(init.body as string).url, signal: init.signal! });
      return new Promise<Response>(resolve => { answer = resolve; });
    }
    return Promise.resolve(ok([]));
  }));
  render(<AutomaticMaker />);
  await act(async () => {});  // Let the mount-time open(null) reset finish before typing.
  const input = screen.getByLabelText("TikTok reference link");
  fireEvent.change(input, { target: { value: "https://www.tiktok.com/@a/video/1" } });
  fireEvent.change(input, { target: { value: "https://www.tiktok.com/@b/video/2" } });
  await waitFor(() => expect(inspected).toHaveLength(1));
  expect(inspected[0].url).toBe("https://www.tiktok.com/@b/video/2");  // The first link was never requested.
  fireEvent.change(input, { target: { value: "https://www.tiktok.com/@c/video/3" } });
  expect(inspected[0].signal.aborted).toBe(true);  // An in-flight request for a changed link is aborted.
  await waitFor(() => expect(inspected).toHaveLength(2));
  answer!(ok({ provider: "tiktok", video_id: "3", canonical_url: "https://www.tiktok.com/@c/video/3", title: "Sunset edit", author_name: "C", metadata_status: "available", analysis_status: "not_started" }));
  expect(await screen.findByText("Sunset edit · C")).toBeInTheDocument();
});

it("shows a hint when the reference preview fails and still allows Generate", async () => {
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(()=>"blob:fixture"), revokeObjectURL: vi.fn() }));
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/api/references/inspect")
    ? ({ ok: false, json: async () => ({ error: { message: "Reference unavailable" } }) } as Response) : ok([])));
  render(<AutomaticMaker />);
  await act(async () => {});
  fireEvent.change(screen.getByLabelText("Choose your clips"),{target:{files:[new File(["fixture"],"first.mp4")]}});
  fireEvent.change(screen.getByLabelText("TikTok reference link"), { target: { value: "https://www.tiktok.com/@a/video/1" } });
  expect(await screen.findByText("Reference details could not be loaded. You can still generate.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Generate video" })).toBeEnabled();
});

it("shows generation progress as steps from the reported stage, with Cancel", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  const cancels: string[] = [];
  vi.stubGlobal("fetch",vi.fn(async (url:string, init:RequestInit={})=> {
    if(url.endsWith("/clips")) return ok(library(2));
    if(url.endsWith("/render")) return ok({output:null});
    if(url.endsWith("/generation/cancel")) { cancels.push(init.method ?? "GET"); return ok({project_id:pid,revision:4,status:"failed",stage:"Choosing your clips",output_id:null,options:null,notices:[],failure_code:"cancelled",message:"Generation stopped."}); }
    if(url.endsWith("/generation")) return ok({project_id:pid,revision:4,status:"running",stage:"Choosing your clips",output_id:null,options:null,notices:[],failure_code:null,message:null});
    if(url.endsWith(pid)) return ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  const progress = await screen.findByRole("status", { name: "Generation progress" });
  const steps = within(progress).getAllByRole("listitem");
  expect(steps.map(step => step.dataset.state)).toEqual(["done", "current", "upcoming", "upcoming", "upcoming"]);
  expect(within(progress).getByText("Choosing your clips")).toHaveAttribute("aria-current", "step");
  fireEvent.click(within(progress).getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(cancels).toEqual(["POST"]));
});

it("groups a failure's recovery options beneath one danger banner", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  vi.stubGlobal("fetch",vi.fn(async (url:string)=> {
    if(url.endsWith("/clips")) return ok(library(3));
    if(url.endsWith("/render")) return ok({output:{output_id:"previous-output"}});
    if(url.endsWith("/generation")) return ok({project_id:pid,revision:3,status:"failed",stage:"Recreating captions",output_id:null,options:{audio:"reference",captions:"reference",allow_reused_ranges:false},notices:[],failure_code:"caption_setup",message:"Caption reading needs setup.",caption_review:null});
    if(url.endsWith(pid)) return ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Caption reading needs setup.");
  expect(alert).toHaveClass("banner", "banner-danger");
  const recovery = screen.getByRole("group", { name: "Recovery options" });
  expect(within(recovery).getByRole("button", { name: "Retry caption reading" })).toBeInTheDocument();
  expect(within(recovery).getByRole("button", { name: "Continue without captions" })).toBeInTheDocument();
  expect(within(recovery).getByText("Setup details")).toBeInTheDocument();
});

it("puts Download, Customize and the single Generate again button in the result's action row", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  vi.stubGlobal("fetch",vi.fn(async (url:string)=> {
    if(url.endsWith("/clips")) return ok(library(2));
    if(url.endsWith("/render")) return ok({output:{output_id:"saved-output"}});
    if(url.endsWith("/generation")) return ok({project_id:pid,revision:3,status:"ready",stage:"Rendering",output_id:"saved-output",options:{audio:"mute",captions:"off",allow_reused_ranges:false},notices:["Estimated cuts.","Estimated cuts."],failure_code:null,message:null});
    if(url.endsWith(pid)) return ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  const result = await screen.findByRole("region", { name: "Your video" });
  await waitFor(() => expect(screen.getAllByRole("button", { name: "Generate again" })).toHaveLength(1));
  const download = within(result).getByRole("link", { name: "Download video" });
  expect(download.tagName).toBe("A");
  const row = download.parentElement!;
  expect(within(row).getByRole("button", { name: "Customize" })).toBeInTheDocument();
  expect(within(row).getByRole("button", { name: "Generate again" })).toBeInTheDocument();
  expect(within(result).getAllByRole("listitem")).toHaveLength(1);  // Notices are de-duplicated.
});

it("lists recent projects on the Create screen with known status and opens one", async () => {
  const other = "22222222-2222-4222-8222-222222222222";
  vi.stubGlobal("fetch",vi.fn(async (url:string)=> {
    if(url.endsWith("/api/projects")) return ok([
      {id:pid,name:"Beach edit",reference:{canonical_url:"https://www.tiktok.com/@fixture/video/1"},status:"active"},
      {id:other,name:"Old edit",reference:{canonical_url:"https://www.tiktok.com/@older/video/2"},status:"deleting"}]);
    if(url.endsWith("/clips")) return ok(library(1));
    if(url.endsWith("/render")) return ok({output:null});
    if(url.endsWith("/generation")) return ok({project_id:pid,revision:0,status:"idle",stage:null,output_id:null,options:null,notices:[],failure_code:null,message:null});
    if(url.endsWith(pid)) return ok({id:pid,name:"Beach edit",reference:{canonical_url:"https://www.tiktok.com/@fixture/video/1"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  const recent = await screen.findByRole("region", { name: "Recent projects" });
  const items = within(recent).getAllByRole("listitem");
  expect(items).toHaveLength(2);
  expect(items[0]).toHaveTextContent("Beach edit");
  expect(items[0]).toHaveTextContent("@fixture");
  expect(within(items[0]).queryByText("Deletion incomplete")).not.toBeInTheDocument();
  expect(within(items[1]).getByText("Deletion incomplete")).toHaveClass("badge-needs-attention");
  fireEvent.click(within(recent).getByRole("button", { name: "Open Beach edit" }));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get("project")).toBe(pid));
  expect(screen.queryByRole("region", { name: "Recent projects" })).not.toBeInTheDocument();
});

const beach = { id: pid, name: "Beach edit", reference: { canonical_url: "https://www.tiktok.com/@fixture/video/1" }, status: "active", created_at: "2026-12-20T10:00:00+00:00" };
const old = { ...beach, id: "22222222-2222-4222-8222-222222222222", name: "Old edit" };
const gone = { ok: false, status: 404, json: async () => ({ error: { code: "project_not_found", message: "This project no longer exists." } }) } as Response;
/** A server that holds these projects; `refuse` makes every deletion fail. */
function projectServer(refuse = false) {
  let saved = [beach, old]; const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.split("/api/projects")[1], id = path.split("/")[1], method = init.method ?? "GET";
    calls.push(`${method} ${path}`);
    if (!id) return ok(saved);
    if (!saved.some(p => p.id === id)) return gone;
    if (method === "DELETE") {
      if (refuse) return { ok: false, status: 500, json: async () => ({ error: { code: "cleanup_failure", message: "The project files could not be removed. Retry deletion." } }) } as Response;
      saved = saved.filter(p => p.id !== id); return { ok: true, status: 204, json: async () => { throw new Error("No body"); } } as unknown as Response;
    }
    if (path.endsWith("/clips")) return ok(library(2));
    if (path.endsWith("/render")) return ok({ output: { output_id: "saved-output" } });
    if (path.includes("/generation")) return ok({ project_id: id, revision: 1, status: "ready", stage: "Rendering", output_id: "saved-output", options: null, notices: [], failure_code: null, message: null });
    return ok(saved.find(p => p.id === id));
  }));
  return calls;
}
const menu = () => within(document.querySelector(".project-switcher") as HTMLElement);

it("deletes the open project from Saved videos after a confirmation and returns to a clean start", async () => {
  window.history.replaceState(null, "", `/?project=${pid}`);
  const calls = projectServer();
  render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video");
  const remove = await menu().findByRole("button", { name: "Delete Beach edit" });
  remove.focus(); fireEvent.click(remove);
  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveFocus();
  expect(dialog).toHaveTextContent("Delete “Beach edit”?");
  expect(dialog).toHaveTextContent("@fixture");
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel deletion" }));
  expect(dialog).not.toBeInTheDocument();
  expect(remove).toHaveFocus();
  expect(calls.filter(call => call.startsWith("DELETE"))).toEqual([]);
  expect(screen.getByLabelText("Generated video")).toBeInTheDocument();
  fireEvent.click(remove);
  fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
  await waitFor(() => expect(screen.getByLabelText("TikTok reference link")).toHaveValue(""));
  expect(screen.getByLabelText("TikTok reference link")).toBeEnabled();
  expect(screen.queryByLabelText("Generated video")).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(window.location.search).toBe("");
  expect(screen.queryByRole("button", { name: "Open Beach edit" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Open Old edit" })).toBeInTheDocument();
});

it("leaves the open project alone when another one is deleted", async () => {
  window.history.replaceState(null, "", `/?project=${pid}`);
  const calls = projectServer();
  render(<AutomaticMaker />);
  const video = await screen.findByLabelText("Generated video");
  fireEvent.click(await menu().findByRole("button", { name: "Delete Old edit" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
  await waitFor(() => expect(menu().queryByRole("button", { name: "Delete Old edit" })).not.toBeInTheDocument());
  expect(video).toBeInTheDocument();
  expect(window.location.search).toContain(pid);
  expect(calls.filter(call => call.includes("cancel"))).toEqual([]);
});

it("keeps the project and says why when a deletion fails", async () => {
  window.history.replaceState(null, "", `/?project=${pid}`);
  projectServer(true);
  render(<AutomaticMaker />);
  const video = await screen.findByLabelText("Generated video");
  fireEvent.click(await menu().findByRole("button", { name: "Delete Beach edit" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm delete" }));
  expect(await within(screen.getByRole("dialog")).findByRole("alert")).toHaveTextContent("could not be removed");
  expect(screen.getByRole("button", { name: "Confirm delete" })).toBeEnabled();
  expect(video).toBeInTheDocument();
  expect(menu().getByRole("button", { name: "Delete Beach edit" })).toBeInTheDocument();
});

it("returns to a clean start when Customize deletes the open project, or its address is opened later", async () => {
  window.history.replaceState(null, "", `/?project=${pid}`);
  projectServer();
  const view = render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video");
  fireEvent.click(screen.getByRole("button", { name: "Customize" }));
  await act(async () => { await fetch(`http://x/api/projects/${pid}`, { method: "DELETE" }); });
  fireEvent.click(screen.getByRole("button", { name: "Report deletion" }));
  await waitFor(() => expect(screen.queryByText("Advanced editor")).not.toBeInTheDocument());
  expect(window.location.search).toBe("");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  view.unmount();
  window.history.replaceState(null, "", `/?project=${pid}`);
  render(<AutomaticMaker />);
  expect(await screen.findByRole("alert")).toHaveTextContent("no longer exists");
  await waitFor(() => expect(window.location.search).toBe(""));
  expect(screen.getByLabelText("TikTok reference link")).toBeEnabled();
});

it("shows the project limit beside Generate and opens Saved videos from there", async () => {
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:fixture"), revokeObjectURL: vi.fn() }));
  const posts: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    if (init.method === "POST" && !url.endsWith("/inspect")) { posts.push(url); return { ok: false, status: 409, json: async () => ({ error: { code: "project_limit", message: "You can save up to 10 projects. Delete one first." } }) } as Response; }
    return ok([beach]);
  }));
  render(<AutomaticMaker />);
  await screen.findByRole("region", { name: "Recent projects" });
  fireEvent.change(screen.getByLabelText("TikTok reference link"), { target: { value: "https://www.tiktok.com/@fixture/video/6718335390845095173" } });
  fireEvent.change(screen.getByLabelText("Choose your clips"), { target: { files: [new File(["x"], "clip.mp4", { type: "video/mp4" })] } });
  fireEvent.click(screen.getByRole("button", { name: "Generate video" }));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("up to 10 projects");
  expect(alert.closest(".generate-controls")).toContainElement(screen.getByRole("button", { name: "Generate video" }));
  expect(posts).toHaveLength(1);
  fireEvent.click(within(alert).getByRole("button", { name: "Open Saved videos" }));
  expect(document.querySelector(".project-switcher")).toHaveAttribute("open");
  expect(screen.getByText("Saved videos")).toHaveFocus();
});

it.each([[false, "smooth"], [true, "auto"]])("brings the progress and then the video into view once each, only after Generate (reduced motion: %s)", async (reduced, behavior) => {
  window.history.replaceState(null, "", `/?project=${pid}`);
  const scrolls: string[] = [];
  Element.prototype.scrollIntoView = function (options) { scrolls.push(`${this.className.split(" ")[0]} ${(options as ScrollIntoViewOptions).behavior}`); };
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: reduced && query.includes("reduce") }));
  let state = { status: "ready", stage: "Rendering", revision: 3, output_id: "first-output" as string | null };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    if (url.endsWith("/clips")) return ok(library(2));
    if (url.endsWith("/render")) return ok({ output: { output_id: "first-output" } });
    if (url.endsWith("/generation")) {
      if (init.method === "POST") state = { status: "running", stage: "Reading reference", revision: 4, output_id: null };
      return ok({ project_id: pid, ...state, options: null, notices: [], failure_code: null, message: null });
    }
    if (url.endsWith(pid)) return ok(beach);
    return ok([]);
  }));
  try {
    render(<AutomaticMaker />);
    await screen.findByLabelText("Generated video");
    await waitFor(() => expect(screen.getByRole("button", { name: "Generate again" })).toBeEnabled());
    expect(scrolls).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Generate again" }));
    await screen.findByRole("status", { name: "Generation progress" });
    await waitFor(() => expect(scrolls).toEqual([`progress-panel ${behavior}`]));
    state = { ...state, stage: "Rendering" };
    await waitFor(() => expect(screen.getByText("Rendering")).toHaveAttribute("aria-current", "step"), { timeout: 4000 });
    expect(scrolls).toHaveLength(1);
    state = { ...state, status: "ready", output_id: "second-output" };
    await waitFor(() => expect(scrolls).toEqual([`progress-panel ${behavior}`, `automatic-result ${behavior}`]), { timeout: 4000 });
  } finally { Reflect.deleteProperty(Element.prototype, "scrollIntoView"); }
}, 15000);

it("lists an uploaded clip once, and two clips that share a name as two", async () => {
  window.history.replaceState(null,"","/");
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(()=>"blob:fixture"), revokeObjectURL: vi.fn() }));
  let count = 0, running = false;
  const named = () => { const saved = library(count); return { ...saved, clips: saved.clips.map(c => ({ ...c, name: "clip.mp4" })) }; };
  class Upload {
    upload = { onprogress: null }; status=200; responseText=""; onload: (()=>void)|null=null;
    open() {} abort() {}
    send() { count++; this.responseText=JSON.stringify(named()); queueMicrotask(()=>this.onload?.()); }
  }
  vi.stubGlobal("XMLHttpRequest", Upload);
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit={}) => {
    if (url.endsWith("/clips")) return ok(named());
    if (url.endsWith("/generation")) { if (options.method==="POST") running=true; return ok({project_id:pid,revision:1,operation_id:null,status:running?"running":"idle",stage:running?"Reading reference":null,output_id:null,notices:[],options:null,message:null,failure_code:null}); }
    if (options.method==="POST") return ok({id:pid,name:"My ReFrame video",reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  await waitFor(()=>expect(screen.getByLabelText("Choose your clips")).toBeEnabled());
  fireEvent.change(screen.getByLabelText("Choose your clips"),{target:{files:[new File(["one"],"clip.mp4"),new File(["two!"],"clip.mp4")]}});
  expect(screen.getAllByText("clip.mp4")).toHaveLength(2);
  fireEvent.change(screen.getByLabelText("TikTok reference link"),{target:{value:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
  fireEvent.click(screen.getByRole("button",{name:"Generate video"}));
  await screen.findByText("Reading reference");
  expect(screen.getAllByText("clip.mp4")).toHaveLength(2);
  expect(screen.getAllByText("saved")).toHaveLength(2);
  expect(screen.getByText(/^2 of 10/)).toBeInTheDocument();
  // Their pictures are what tells the two apart.
  expect(screen.getAllByLabelText("Thumbnail: clip.mp4")).toHaveLength(2);
});

it("says on a song's result when no clear beat was found and the cuts follow a fixed grid", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  let music: unknown = { mode: "song", every_beats: null, fallback_seconds: 1.08 };
  vi.stubGlobal("fetch",vi.fn(async (url:string)=> {
    if(url.endsWith("/clips")) return ok(library(1));
    if(url.endsWith("/render")) return ok({output:{output_id:"song-output",spec:{sequence:{music}}}});
    if(url.endsWith("/generation")) return ok({project_id:pid,revision:1,status:"ready",stage:"Rendering",output_id:"song-output",options:null,notices:[],failure_code:null,message:null});
    if(url.endsWith(pid)) return ok({id:pid,kind:"song",reference:null});
    return ok([]);
  }));
  const view = render(<AutomaticMaker />);
  expect(await within(await screen.findByLabelText("Your video")).findByText("No clear beat was found in this song, so the cuts follow a fixed grid: one every 1.08 s.")).toBeVisible();
  view.unmount();
  music = { mode: "song", every_beats: 2 };
  render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video");
  await act(async () => {});
  expect(screen.queryByText(/No clear beat/)).not.toBeInTheDocument();
});

const saved = (status = 200) => vi.fn(async (url:string)=> {
  if(url.endsWith("/clips")) return ok(library(1));
  if(url.endsWith("/render")) return ok({output:{output_id:"saved-output"}});
  if(url.endsWith("/generation")) return ok({project_id:pid,revision:1,status:"ready",stage:"Rendering",output_id:"saved-output",options:null,notices:[],failure_code:null,message:null});
  if(url.endsWith(pid)) return status===200 ? ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}}) : { ok:false, status, json: async()=>({error:{code:"project_not_found",message:"This project was not found."}}) } as Response;
  return ok([]);
});
const back = async () => { const moved = new Promise(resolve => window.addEventListener("popstate", resolve, { once: true })); window.history.back(); await act(async () => { await moved; }); };

it("stays in Customize after a reload, and Back closes it without losing a draft", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  vi.stubGlobal("fetch",saved());
  const view = render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video");
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  expect(window.location.search).toBe(`?project=${pid}&edit=cuts`);
  view.unmount();
  render(<AutomaticMaker />);
  expect(await screen.findByText("Advanced editor")).toBeVisible();
  fireEvent.change(screen.getByLabelText("Custom caption draft"),{target:{value:"Unsaved"}});
  await back();
  expect(window.location.search).toBe(`?project=${pid}`);
  expect(screen.getByText("Advanced editor")).not.toBeVisible();
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  expect(screen.getByLabelText("Custom caption draft")).toHaveValue("Unsaved");
  fireEvent.click(screen.getByRole("button",{name:"Close Customize"}));
  expect(window.location.search).toBe(`?project=${pid}`);
  await back();
  expect(screen.getByText("Advanced editor")).toBeVisible();
});

it("starts clean when the project of a reloaded Customize was deleted", async () => {
  window.history.replaceState(null,"",`/?project=${pid}&edit=captions`);
  vi.stubGlobal("fetch",saved(404));
  render(<AutomaticMaker />);
  expect(await screen.findByText("This project was not found.")).toBeInTheDocument();
  expect(window.location.search).toBe("");
  expect(screen.queryByText("Advanced editor")).not.toBeInTheDocument();
  expect(screen.getByLabelText("TikTok reference link")).toBeEnabled();
});

// Generate's own record keeps naming the video it made, also after a newer render in Customize.
const rendering = (first: unknown) => {
  const server = { render: first, generated: Promise.resolve() };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/render")) return ok(server.render);
    if (url.endsWith("/generation")) { await server.generated; return ok({project_id:pid,revision:1,status:"ready",stage:"Rendering",output_id:"first",options:null,notices:[],failure_code:null,message:null}); }
    return saved()(url);
  }));
  window.history.replaceState(null,"",`/?project=${pid}`);
  return server;
};
const output = (id: string, status = "ready") => ({ status, message: null, failure_code: null, output: { output_id: id } });
const shows = (id: string) => waitFor(() => {
  expect(screen.getByLabelText("Generated video")).toHaveAttribute("src", expect.stringContaining(`/outputs/${id}/video`));
  expect(screen.getByRole("link",{name:"Download video"})).toHaveAttribute("href", expect.stringContaining(`/outputs/${id}/download`));
}, { timeout: 4000 });
const report = () => fireEvent.click(screen.getByRole("button",{name:"Report render"}));

it("plays and downloads the video rendered in Customize, also the second one and after Back", async () => {
  const server = rendering(output("first"));
  render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video"); await shows("first");
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  server.render = output("second"); report();
  fireEvent.click(screen.getByRole("button",{name:"Close Customize"}));
  await shows("second");
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  server.render = output("third"); report();
  await back();
  await shows("third");
});

it("takes over a render that ends after Customize was closed or the page was reloaded", async () => {
  const server = rendering(output("first"));
  const view = render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video"); await shows("first");
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  server.render = output("first", "running"); report();
  fireEvent.click(screen.getByRole("button",{name:"Close Customize"}));
  await act(async () => {}); await shows("first");
  server.render = output("second");
  await shows("second");
  view.unmount();
  server.render = output("second", "running");
  render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video"); await shows("second");
  server.render = output("third");
  await shows("third");
}, 10000);

it("keeps the last good video when a render in Customize fails", async () => {
  const server = rendering(output("first"));
  render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video"); await shows("first");
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  server.render = output("second"); report(); await shows("second");
  server.render = { ...output("second", "failed"), message: "Rendering failed.", failure_code: "render_failed" }; report();
  fireEvent.click(screen.getByRole("button",{name:"Close Customize"}));
  await act(async () => {}); await shows("second");
});

it("shows the newest video after a reload even when Generate's record answers last", async () => {
  const server = rendering(output("second"));
  let answer = () => {};
  server.generated = new Promise(resolve => { answer = resolve; });
  render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video"); await shows("second");
  await act(async () => { answer(); }); await act(async () => {});
  await shows("second");
});

it("takes the creator from the link when TikTok does not name one", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/api/references/inspect")
    ? ok({ provider: "tiktok", video_id: "123", canonical_url: "https://www.tiktok.com/@fixture/video/123", title: "Sunset", author_name: null, metadata_status: "available", analysis_status: "not_started" }) : ok([])));
  render(<AutomaticMaker />);
  await act(async () => {});  // Let the mount-time open(null) reset finish before typing.
  fireEvent.change(screen.getByLabelText("TikTok reference link"), { target: { value: "https://www.tiktok.com/@fixture/video/123" } });
  expect(await screen.findByText("Sunset · @fixture", undefined, { timeout: 3000 })).toBeVisible();
});

it("tells the open editor when Generate has replaced its video", async () => {
  const generation = (status: string, id: string) => ({project_id:pid,revision:1,status,stage:"Rendering",output_id:id,options:null,notices:[],failure_code:null,message:null});
  let current = generation("ready", "first");
  vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit = {}) => {
    if (url.endsWith("/render")) return ok(output(current.output_id));
    if (!url.endsWith("/generation")) return saved()(url);
    if (options.method === "POST") current = generation("running", "first");
    return ok(current);
  }));
  window.history.replaceState(null,"",`/?project=${pid}`);
  render(<AutomaticMaker />);
  await screen.findByLabelText("Generated video"); await shows("first");
  fireEvent.click(screen.getByRole("button",{name:"Customize"}));
  const editor = screen.getByTestId("editor");
  expect(editor).toHaveAttribute("data-generated", "0");
  fireEvent.click(screen.getByRole("button",{name:"Close Customize"}));
  fireEvent.click(screen.getByRole("button",{name:"Generate again"}));
  await screen.findByLabelText("Generation progress");
  expect(editor).toHaveAttribute("data-generated", "0");
  current = generation("ready", "second");
  await shows("second");
  expect(editor).toHaveAttribute("data-generated", "1");
});
it("names a saved HDR clip beside the clips and says how to fix it", async () => {
  window.history.replaceState(null,"",`/?project=${pid}`);
  const saved = library(2);
  saved.clips[1] = { ...saved.clips[1], name: "beach.mov", metadata: { ...metadata, color_problem: "hdr" } as typeof metadata };
  vi.stubGlobal("fetch",vi.fn(async (url:string)=> {
    if(url.endsWith("/clips")) return ok(saved);
    if(url.endsWith("/render")) return ok({output:null});
    if(url.endsWith("/generation")) return ok({project_id:pid,revision:0,status:"idle",stage:null,output_id:null,options:null,notices:[],failure_code:null,message:null});
    if(url.endsWith(pid)) return ok({id:pid,reference:{canonical_url:"https://www.tiktok.com/@fixture/video/6718335390845095173"}});
    return ok([]);
  }));
  render(<AutomaticMaker />);
  const warning = await within(screen.getByRole("region",{name:"Create video"})).findByRole("status",{name:"Clips ReFrame can’t use"});
  expect(warning).toHaveTextContent("“beach.mov” is HDR, and ReFrame can’t use HDR yet.");
  // The name on the editor's own rail, and an order that works in a full project.
  expect(warning).toHaveTextContent(`Then remove this one in Customize, under ${sections.footage}, and add that version.`);
});

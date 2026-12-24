"use client";

import { WorkspaceSurface } from "./guided-workspace";
import { Banner, Button } from "./ui";

/** Saved settings that no longer fit some slots (1-based numbers), and what brings them up to date. */
export type SlotUpdate = { slots: number[]; error: string; run: () => void | Promise<void> };
/** Beside Save and Render: which slots changed, what of theirs is out of date, and the button that updates it. */
export function SlotNotice({ color, framing, busy }: { color?: SlotUpdate; framing?: SlotUpdate; busy: boolean }) {
  const slots = [...new Set([...(color?.slots ?? []), ...(framing?.slots ?? [])])].sort((a, b) => a - b);
  if (!slots.length) return null;
  const one = slots.length === 1, names = one ? `slot ${slots[0]}` : `slots ${slots.slice(0, -1).join(", ")} and ${slots.at(-1)}`;
  const what = color && framing ? "color and framing need" : color ? one ? "color needs" : "colors need" : "framing needs";
  // Framing first: it is refused while the color job runs.
  async function run() { await framing?.run(); await color?.run(); }
  return <WorkspaceSurface name="footer"><Banner tone="warning" role="status" className="slot-notice"><span>S{names.slice(1)} changed, so {one ? "its" : "their"} {what} updating before you can render. Your edits are kept.</span>
    <Button disabled={busy} onClick={() => void run()}>{busy ? "Updating…" : framing ? `Update ${names}` : `Match ${names} again`}</Button>
    {!busy && [color?.error, framing?.error].filter(Boolean).map(error => <span role="alert" key={error}>{error}</span>)}</Banner></WorkspaceSurface>;
}

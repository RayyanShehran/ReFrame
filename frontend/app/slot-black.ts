/** The plain black the video shows over a slot's first and last frames, copied from the reference. */
export type SlotBlack = { black_in?: number | null; black_out?: number | null; flash?: { frames: number } | null };

/** The black frame ranges of a slot `duration` frames long, shortened as saving does (sequence.fitted_blacks). */
export function slotBlack(slot: SlotBlack | undefined, duration: number) {
  const left = Math.max(0, duration - 3);
  const start = Math.min(slot?.black_in ?? 0, left), end = Math.min(slot?.black_out ?? 0, left - start);
  // A closing flash is drawn over the black.
  const flash = Math.min(slot?.flash?.frames ?? 0, duration), ending = Math.max(0, end - flash);
  const seconds = (frames: number) => `${(frames / 30).toFixed(2)} s`;
  return {
    covers: (frame: number) => frame < start || (frame >= duration - end && frame < duration - flash),
    note: [start && `Starts in black for ${seconds(start)}`, ending && `Ends in black for ${seconds(ending)}`].filter(Boolean).join(" · "),
    /** The middle frame of the footage that shows. */
    middle: (start + duration - Math.max(end, flash)) / 2,
  };
}

/**
 * iOS presents one RN Modal at a time: a Modal asked to show while another is
 * still on screen or dismissing never appears, and its invisible window keeps
 * every touch (the add sheet's Import tile at 5 ⚡ froze the app this way).
 * Every BottomSheet counts itself here from the moment its Modal mounts until
 * React has unmounted it, and `afterSheets` holds a root sheet's open until
 * the count is back to 0.
 */
let shown = 0;
let waiting: (() => void)[] = [];

/** BottomSheet: its Modal has mounted. */
export function sheetShown(): void {
  shown += 1;
}

/** BottomSheet: its Modal has unmounted (the exit finished, or the screen holding it went away). */
export function sheetGone(): void {
  shown = Math.max(0, shown - 1);
  if (shown > 0) return;
  const run = waiting;
  waiting = [];
  run.forEach((fn) => fn());
}

/** Runs `fn` now when no sheet is on screen, else once the last one has left. */
export function afterSheets(fn: () => void): void {
  if (shown === 0) fn();
  else waiting.push(fn);
}

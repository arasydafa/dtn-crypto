/**
 * @module components/progress
 * @description Status line while a run streams: how far the simulated clock has got.
 */

/** Status text with the share of simulated time elapsed (events stream with their time). */
export function runningText(
  status: string,
  statusText: string,
  lastEventTime: number,
  duration: number,
): string {
  if (status !== "running" || duration <= 0 || lastEventTime <= 0) return statusText;
  const pct = Math.min(99, Math.floor((lastEventTime / duration) * 100));
  return `Simulation running... ${pct}% of simulated time`;
}

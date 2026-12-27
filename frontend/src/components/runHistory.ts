/**
 * @module components/runHistory
 * @description Labels for runs and comparison against a pinned baseline run.
 */

import type { MetricsResponse, SimulationConfig } from "../types";

/** One finished run kept for comparison. */
export interface RunRecord {
  id: number;
  label: string;
  metrics: MetricsResponse;
}

/** Short human description of the settings a run used (also tells stale results from new settings). */
export function configLabel(c: SimulationConfig): string {
  const parts: string[] = [
    c.router,
    c.scenario,
    `${c.nodes} nodes`,
    `${c.duration}s`,
    `${c.message_rate.toFixed(1)}/min`,
    `seed ${c.seed}`,
  ];
  if (c.cpabe_backend && c.cpabe_backend !== "simulated") parts.push(c.cpabe_backend);
  if (c.attack) parts.push(`${c.attack} ${Math.round((c.attacker_fraction ?? 0.2) * 100)}%`);
  if (c.relay_verify) parts.push("relay-verify");
  if (c.group_bundles) parts.push("group");
  if (c.crypto_cpu_slowdown && c.crypto_cpu_slowdown > 0) parts.push(`crypto x${c.crypto_cpu_slowdown}`);
  if (c.contact_plan && c.contact_plan.length > 0) parts.push(`plan ${c.contact_plan.length}`);
  return parts.join(" · ");
}

export interface Delta {
  label: string;
  /** Signed text such as "+3.2 pts". */
  text: string;
  /** Whether the change is an improvement, a regression or neutral. */
  tone: "good" | "bad" | "default";
}

function signed(value: number, digits: number, unit: string): string {
  const r = Number(value.toFixed(digits));
  if (r === 0) return `±0${unit}`;
  return `${r > 0 ? "+" : "−"}${Math.abs(r).toFixed(digits)}${unit}`;
}

/** Differences of the headline numbers between a run and a baseline. */
export function compareRuns(cur: MetricsResponse, base: MetricsResponse): Delta[] {
  const out: Delta[] = [];
  const higherIsBetter = (d: number): Delta["tone"] => (Math.abs(d) < 1e-9 ? "default" : d > 0 ? "good" : "bad");
  const lowerIsBetter = (d: number): Delta["tone"] => (Math.abs(d) < 1e-9 ? "default" : d < 0 ? "good" : "bad");

  const dRatio = (cur.delivery_ratio - base.delivery_ratio) * 100;
  out.push({ label: "Ratio", text: signed(dRatio, 1, " pts"), tone: higherIsBetter(dRatio) });
  if ((cur.policy_denied_bundles ?? 0) + (base.policy_denied_bundles ?? 0) > 0) {
    const dRead = ((cur.readable_ratio ?? 0) - (base.readable_ratio ?? 0)) * 100;
    out.push({ label: "Readable", text: signed(dRead, 1, " pts"), tone: higherIsBetter(dRead) });
  }
  const dLat = cur.avg_latency_seconds - base.avg_latency_seconds;
  out.push({ label: "Latency", text: signed(dLat, 0, " s"), tone: lowerIsBetter(dLat) });
  const copies = (m: MetricsResponse) =>
    m.delivered_bundles > 0 ? (m.total_transfers - m.delivered_bundles) / m.delivered_bundles : null;
  const a = copies(cur);
  const b = copies(base);
  if (a !== null && b !== null) out.push({ label: "Copies/delivery", text: signed(a - b, 1, "×"), tone: lowerIsBetter(a - b) });
  return out;
}

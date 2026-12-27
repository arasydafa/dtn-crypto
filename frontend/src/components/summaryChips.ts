/**
 * @module components/summaryChips
 * @description Headline result and security chips derived from the simulation metrics.
 */

import type { MetricsResponse } from "../types";

export type Tone = "default" | "good" | "bad" | "warn";

export interface Chip {
  label: string;
  value: string;
  tone?: Tone;
  title?: string;
}

export const toneClass: Record<Tone, string> = {
  default: "text-ot-text",
  good: "text-success",
  bad: "text-danger",
  warn: "text-warning",
};

function groupChips(m: MetricsResponse): Chip[] {
  const g = m.group ?? {};
  return [
    { label: "Eligible reached", value: `${g.eligible_reached ?? 0}/${g.eligible_total ?? 0}`, title: "Group bundles: nodes whose attributes satisfy the policy that read the bundle / that could" },
    { label: "Reach", value: `${((g.reach_ratio ?? 0) * 100).toFixed(1)}%`, tone: (g.reach_ratio ?? 0) >= 0.5 ? "good" : "warn" },
    { label: "First read", value: `${(g.avg_first_read_s ?? 0).toFixed(0)}s`, title: "Average time until the first eligible node read a bundle" },
    { label: "Last read", value: `${(g.avg_last_read_s ?? 0).toFixed(0)}s`, title: "Average time until the last eligible node that was reached read a bundle" },
    { label: "Copies sent", value: String(m.total_transfers), title: "Total bundle transfers between nodes" },
  ];
}

export function summaryChips(m: MetricsResponse): { results: Chip[]; security: Chip[] } {
  const overhead = m.delivered_bundles > 0 ? (m.total_transfers - m.delivered_bundles) / m.delivered_bundles : null;
  const isGroup = (m.group?.bundles ?? 0) > 0;
  const results: Chip[] = isGroup ? groupChips(m) : [
    { label: "Delivered", value: `${m.delivered_bundles}/${m.total_bundles}`, title: "Bundles delivered / created" },
    { label: "Ratio", value: `${(m.delivery_ratio * 100).toFixed(1)}%`, tone: m.delivery_ratio >= 0.5 ? "good" : "warn" },
    { label: "Latency", value: `${m.avg_latency_seconds.toFixed(0)}s`, title: "Average delivery latency (simulated time)" },
    { label: "Copies/delivery", value: overhead === null ? "–" : `${overhead.toFixed(1)}×`, title: "Extra copies sent per delivered bundle (network overhead, not crypto)" },
    { label: "Crypto", value: `${(m.avg_encrypt_overhead_ms + m.avg_decrypt_overhead_ms).toFixed(1)} ms`, title: "Average encrypt + decrypt time per bundle" },
  ];

  if (!isGroup && (m.policy_denied_bundles ?? 0) > 0) {
    results.splice(2, 0, {
      label: "Readable",
      value: `${((m.readable_ratio ?? 0) * 100).toFixed(1)}%`,
      tone: "warn",
      title: `${m.policy_denied_bundles} delivered bundles could not be read by their destination: its attributes do not satisfy the CP-ABE policy.`,
    });
  }

  const a = m.attacks ?? {};
  const security: Chip[] = [];
  // Verification happens at the destination, so "caught" is measured against the modified
  // bundles that actually arrived there; bundles that never arrived cannot be verified.
  const tamperArrived = (a.tamper_detected ?? 0) + (a.tamper_undetected ?? 0);
  if ((a.tampered_bundles ?? 0) > 0) {
    const undetected = a.tamper_undetected ?? 0;
    security.push({
      label: "Tampering caught",
      value: `${a.tamper_detected ?? 0}/${tamperArrived}`,
      tone: undetected > 0 ? "bad" : "good",
      title:
        `${a.tampered_bundles} bundles were modified in transit; ${tamperArrived} reached a destination and ` +
        `${a.tamper_detected ?? 0} of those were rejected.` +
        (undetected > 0 ? ` ${undetected} modified bundles were DELIVERED undetected!` : ""),
    });
  }
  const forgeArrived = (a.forged_detected ?? 0) + (a.forged_accepted ?? 0);
  if ((a.forge ?? 0) > 0) {
    const accepted = a.forged_accepted ?? 0;
    security.push({
      label: "Forgeries rejected",
      value: `${a.forged_detected ?? 0}/${forgeArrived}`,
      tone: accepted > 0 ? "bad" : "good",
      title:
        `${a.forge} forged bundles were injected; ${forgeArrived} reached a destination and ` +
        `${a.forged_detected ?? 0} were rejected by signature verification.` +
        (accepted > 0 ? ` ${accepted} were ACCEPTED!` : ""),
    });
  }
  if ((a.insider_attempts ?? 0) > 0) {
    const breaches = a.breach ?? 0;
    security.push({
      label: "Policy breaches",
      value: `${breaches}/${a.insider_attempts}`,
      tone: breaches > 0 ? "bad" : "good",
      title: "Policy-denied bundles the insider managed to read",
    });
  }
  const stopped = (a.tamper_stopped_at_relay ?? 0) + (a.forged_stopped_at_relay ?? 0);
  if ((a.relay_rejected ?? 0) > 0) {
    security.push({
      label: "Stopped at relay",
      value: String(stopped),
      tone: (a.relay_false_positive ?? 0) > 0 ? "bad" : "good",
      title: `Relays refused ${a.relay_rejected} copies whose signature did not verify (${stopped} distinct modified or forged bundles).` + ((a.relay_false_positive ?? 0) > 0 ? ` ${a.relay_false_positive} were genuine!` : ""),
    });
  }
  if ((a.blackhole ?? 0) > 0) {
    security.push({ label: "Blackholed", value: String(a.blackhole), tone: "warn", title: "Bundles silently dropped by compromised relays" });
  }
  return { results, security };
}


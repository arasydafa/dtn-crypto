/**
 * @module components/charts/deliveryBreakdown
 * @description What happened to the created bundles, for the delivery gauge.
 */

import type { MetricsResponse } from "../../types";

/** Outcome counts for the breakdown, from final metrics or live counts. */
export function deliveryBreakdown(metrics: MetricsResponse, delivered: number, total: number) {
  const g = metrics.group;
  if (g && (g.bundles ?? 0) > 0) {
    // Group run: what matters is how many eligible readers each bundle reached.
    const total = g.eligible_total ?? 0;
    const reached = g.eligible_reached ?? 0;
    return {
      created: total,
      ratio: total > 0 ? reached / total : null,
      rows: [
        { label: "Read", value: reached, color: "#36d399" },
        { label: "Not reached", value: Math.max(0, total - reached), color: "#facc15" },
      ] as { label: string; value: number; color: string; sub?: boolean }[],
    };
  }
  const final = metrics.total_bundles > 0;
  const created = final ? metrics.total_bundles : total;
  const done = final ? metrics.delivered_bundles : delivered;
  const dropped = final ? metrics.dropped_bundles : 0;
  const expired = final ? metrics.expired_bundles : 0;
  const denied = final ? (metrics.policy_denied_bundles ?? 0) : 0;
  const inTransit = Math.max(0, created - done - dropped - expired);
  const rows: { label: string; value: number; color: string; sub?: boolean }[] = [
    { label: "Delivered", value: done, color: "#36d399" },
    { label: "In transit", value: inTransit, color: "#facc15" },
    { label: "Expired", value: expired, color: "#6b7280" },
    { label: "Dropped", value: dropped, color: "#ef4444" },
  ];
  // Part of Delivered, not an extra outcome: it reached its destination, but the access
  // policy withheld the content. Shown indented under Delivered so the rows still add up.
  if (denied > 0) rows.splice(1, 0, { label: "unreadable (policy)", value: denied, color: "#a78bfa", sub: true });
  return { created, ratio: created > 0 ? done / created : null, rows };
}

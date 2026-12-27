/**
 * @module components/charts/DeliveryGauge
 * @description Delivery ratio as a ring gauge with a breakdown of what happened to the bundles.
 *
 * Uses the final metrics when available, otherwise the live counts passed as props
 * (so the ring fills while a simulation is still streaming).
 *
 * @example
 * ```tsx
 * <DeliveryGauge metrics={metrics} delivered={5} total={10} />
 * ```
 */

import type { MetricsResponse } from "../../types";
import { Card } from "@omega-os/ui";
import { deliveryBreakdown } from "./deliveryBreakdown";

/** Props for the DeliveryGauge component. */
interface Props {
  /** Current simulation metrics. */
  metrics: MetricsResponse;

  /** Number of delivered bundles (live count from events). */
  delivered: number;

  /** Total number of bundles created (live count from events). */
  total: number;
}

const RADIUS = 50;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

/**
 * Delivery ratio ring gauge.
 *
 * The ring shows the delivered fraction; the list beside it breaks the created
 * bundles down into delivered, in transit, expired and dropped.
 */
export default function DeliveryGauge({ metrics, delivered, total }: Props) {
  const { created, ratio, rows } = deliveryBreakdown(metrics, delivered, total);
  const percent = ratio === null ? "--" : `${(ratio * 100).toFixed(1)}%`;
  const filled = ratio === null ? 0 : CIRCUMFERENCE * ratio;

  return (
    <Card className="flex h-[210px] flex-col overflow-hidden !p-3.5">
      <h3 className="mb-1.5 text-[10px] uppercase tracking-wider text-ot-muted">Delivery Ratio</h3>
      <div className="flex min-h-0 flex-1 items-center justify-center gap-6">
        <div className="relative h-[132px] w-[132px] flex-shrink-0" role="img" aria-label={`${percent} of bundles delivered`}>
          <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90">
            <defs>
              <linearGradient id="deliveryRing" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stopColor="var(--ot-navy)" />
                <stop offset="100%" stopColor="var(--ot-info)" />
              </linearGradient>
            </defs>
            <circle cx="60" cy="60" r={RADIUS} fill="none" strokeWidth="10" className="stroke-ot-border" />
            <circle
              cx="60"
              cy="60"
              r={RADIUS}
              fill="none"
              strokeWidth="10"
              strokeLinecap="round"
              stroke="url(#deliveryRing)"
              strokeDasharray={`${filled} ${CIRCUMFERENCE}`}
              style={{ transition: "stroke-dasharray 300ms ease" }}
            />
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            <span className="text-2xl font-bold tabular-nums text-ot-text">{percent}</span>
            <span className="text-[10px] uppercase tracking-wider text-ot-muted">delivered</span>
          </div>
        </div>
        <ul className="flex flex-col gap-1.5 text-xs">
          {rows.map((r) => (
            <li key={r.label} className={`flex items-center gap-2 ${r.sub ? "pl-3 text-[11px]" : ""}`}>
              <span aria-hidden className="h-2.5 w-2.5 flex-shrink-0 rounded-full" style={{ backgroundColor: r.color }} />
              <span className={r.sub ? "w-[104px] text-ot-muted" : "w-[68px] text-ot-muted"}>{r.label}</span>
              <span className="font-semibold tabular-nums text-ot-text">{r.value}</span>
            </li>
          ))}
          <li className="mt-0.5 flex items-center gap-2 border-t border-ot-border pt-1.5">
            <span aria-hidden className="h-2.5 w-2.5 flex-shrink-0" />
            <span className="w-[68px] text-ot-muted">Created</span>
            <span className="font-semibold tabular-nums text-ot-text">{created}</span>
          </li>
        </ul>
      </div>
    </Card>
  );
}

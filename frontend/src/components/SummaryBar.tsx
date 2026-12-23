/**
 * @module components/SummaryBar
 * @description Always-visible headline results (and security outcome) over the graph.
 */

import type { MetricsResponse } from "../types";
import { summaryChips, toneClass } from "./summaryChips";
import type { Chip } from "./summaryChips";

interface Props {
  metrics: MetricsResponse;
}

function ChipView({ chip }: { chip: Chip }) {
  return (
    <div className="flex flex-col items-start px-3 py-1" title={chip.title}>
      <span className={`text-sm font-bold tabular-nums leading-tight ${toneClass[chip.tone ?? "default"]}`}>{chip.value}</span>
      <span className="text-[10px] uppercase leading-tight tracking-wider text-ot-muted">{chip.label}</span>
    </div>
  );
}

export default function SummaryBar({ metrics }: Props) {
  if (metrics.total_bundles === 0) return null;
  const { results, security } = summaryChips(metrics);
  return (
    <div
      className="absolute left-3 right-3 top-14 z-30 flex flex-nowrap items-center divide-x divide-ot-border overflow-x-auto rounded-ot-md border border-ot-border bg-ot-bg shadow-ot-sm md:left-auto md:top-3 md:max-w-[calc(100%-330px)] md:flex-wrap"
      role="status"
      aria-label="Simulation results"
    >
      {results.map((c) => (
        <ChipView key={c.label} chip={c} />
      ))}
      {security.length > 0 && (
        <div className="flex items-center divide-x divide-ot-border bg-navy-bg">
          {security.map((c) => (
            <ChipView key={c.label} chip={c} />
          ))}
        </div>
      )}
    </div>
  );
}

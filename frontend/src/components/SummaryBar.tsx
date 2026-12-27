/**
 * @module components/SummaryBar
 * @description Always-visible headline results (and security outcome) over the graph,
 * with the settings they belong to and a comparison against a pinned baseline run.
 */

import type { MetricsResponse } from "../types";
import { summaryChips, toneClass } from "./summaryChips";
import type { Chip } from "./summaryChips";
import { compareRuns } from "./runHistory";
import type { RunRecord } from "./runHistory";

interface Props {
  metrics: MetricsResponse;
  /** Description of the settings the shown result was produced with. */
  label?: string;
  /** True when the sidebar settings differ from the ones behind the shown result. */
  stale?: boolean;
  history?: RunRecord[];
  baseline?: RunRecord | null;
  currentRunId?: number;
  onPin?: (id: number | null) => void;
  onClearHistory?: () => void;
}

function ChipView({ chip }: { chip: Chip }) {
  return (
    <div className="flex flex-col items-start px-3 py-1" title={chip.title}>
      <span className={`text-sm font-bold tabular-nums leading-tight ${toneClass[chip.tone ?? "default"]}`}>{chip.value}</span>
      <span className="text-[10px] uppercase leading-tight tracking-wider text-ot-muted">{chip.label}</span>
    </div>
  );
}

const deltaTone = { good: "text-success", bad: "text-danger", default: "text-ot-muted" } as const;

export default function SummaryBar({
  metrics,
  label,
  stale,
  history = [],
  baseline = null,
  currentRunId,
  onPin,
  onClearHistory,
}: Props) {
  if (metrics.total_bundles === 0 && (metrics.group?.bundles ?? 0) === 0) return null;
  const { results, security } = summaryChips(metrics);
  const deltas = baseline && baseline.metrics !== metrics ? compareRuns(metrics, baseline.metrics) : [];
  return (
    <div className="absolute left-3 right-3 top-14 z-30 flex flex-col items-end gap-1 md:left-auto md:top-3 md:max-w-[calc(100%-330px)]">
      <div
        className="flex w-full flex-nowrap items-center divide-x divide-ot-border overflow-x-auto rounded-ot-md border border-ot-border bg-ot-bg shadow-ot-sm md:flex-wrap"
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
      {deltas.length > 0 && baseline && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 rounded-ot-md border border-ot-border bg-ot-bg px-3 py-1 text-[11px] shadow-ot-sm">
          <span className="text-ot-muted" title={baseline.label}>vs pinned run:</span>
          {deltas.map((d) => (
            <span key={d.label} className={deltaTone[d.tone]}>
              {d.label} {d.text}
            </span>
          ))}
        </div>
      )}
      <div className="flex max-w-full items-center gap-2 text-[11px] text-ot-muted">
        {label && (
          <span className={`truncate ${stale ? "opacity-60" : ""}`} title={label}>
            {label}
            {stale ? " (settings changed since)" : ""}
          </span>
        )}
        {history.length > 0 && onPin && (
          <details className="relative">
            <summary className="cursor-pointer select-none underline underline-offset-2">
              Runs ({history.length})
            </summary>
            <div className="absolute right-0 z-40 mt-1 flex w-[min(420px,90vw)] flex-col gap-1 rounded-ot-md border border-ot-border bg-ot-bg p-2 shadow-ot-lg">
              {history.map((r) => (
                <div key={r.id} className="flex items-center justify-between gap-2">
                  <span className="min-w-0 truncate" title={r.label}>
                    {r.id === currentRunId ? "● " : ""}
                    {r.label}
                    <span className="ml-1 text-ot-text">
                      {(r.metrics.group?.bundles ?? 0) > 0
                        ? `${((r.metrics.group?.reach_ratio ?? 0) * 100).toFixed(0)}% reach`
                        : `${(r.metrics.delivery_ratio * 100).toFixed(0)}%`}
                    </span>
                  </span>
                  <button
                    type="button"
                    className="flex-shrink-0 underline underline-offset-2"
                    onClick={() => onPin(baseline?.id === r.id ? null : r.id)}
                  >
                    {baseline?.id === r.id ? "Unpin" : "Pin"}
                  </button>
                </div>
              ))}
              {onClearHistory && (
                <button type="button" className="self-start underline underline-offset-2" onClick={onClearHistory}>
                  Clear history
                </button>
              )}
            </div>
          </details>
        )}
      </div>
    </div>
  );
}

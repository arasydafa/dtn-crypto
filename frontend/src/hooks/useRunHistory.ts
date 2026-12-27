/**
 * @module hooks/useRunHistory
 * @description Keeps the last finished runs so one can be pinned as a baseline and the
 * next runs compared against it.
 */

import { useEffect, useState } from "react";
import type { MetricsResponse, SimulationConfig } from "../types";
import { configLabel } from "../components/runHistory";
import type { RunRecord } from "../components/runHistory";

const MAX_RUNS = 8;

export function useRunHistory(
  status: string,
  runId: number,
  metrics: MetricsResponse,
  resultConfig: SimulationConfig | null,
) {
  const [history, setHistory] = useState<RunRecord[]>([]);
  const [baselineId, setBaselineId] = useState<number | null>(null);

  const hasResult = metrics.total_bundles > 0 || (metrics.group?.bundles ?? 0) > 0;
  useEffect(() => {
    if (status !== "done" || !hasResult || !resultConfig) return;
    // The effect runs once per finished run (runId changes on every Run).
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setHistory((prev) =>
      prev.some((r) => r.id === runId)
        ? prev
        : [{ id: runId, label: configLabel(resultConfig), metrics }, ...prev].slice(0, MAX_RUNS),
    );
  }, [status, runId, hasResult, resultConfig, metrics]);

  const baseline = history.find((r) => r.id === baselineId) ?? null;
  return {
    history,
    baseline,
    pin: (id: number | null) => setBaselineId(id),
    clear: () => {
      setHistory([]);
      setBaselineId(null);
    },
  };
}

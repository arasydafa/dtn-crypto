/**
 * @module components/MetricsPanel
 * @description Bottom panel — OmegaOS phase 3.
 *
 * Tab bar uses @omega-os/ui Tabs; collapsed summary uses Tailwind ot tokens.
 * Chart cards keep their Chart.js internals (canvas logic untouched).
 */

import { useState } from "react";
import type { MetricsResponse, SimulationEvent } from "../types";
import type { AppLogEntry } from "../hooks/useSimulation";
import { Tabs } from "@omega-os/ui";
import { Activity, List, FileText } from "lucide-react";
import DeliveryGauge from "./charts/DeliveryGauge";
import { themeName } from "./charts/theme";
import LatencyChart from "./charts/LatencyChart";
import CryptoChart from "./charts/CryptoChart";
import StatusChart from "./charts/StatusChart";
import HopDistributionChart from "./charts/HopDistributionChart";
import NetworkStats from "./NetworkStats";
import EventLog from "./EventLog";
import AppLog from "./AppLog";

/** Metrics with the final outcome counts removed, so the delivery gauge counts the events shown. */
function liveMetrics(m: MetricsResponse): MetricsResponse {
    return { ...m, total_bundles: 0, delivered_bundles: 0, policy_denied_bundles: 0, group: undefined };
}

/** Props for the MetricsPanel component. */
interface Props {
  /** Current simulation metrics. */
  metrics: MetricsResponse;

  /** Array of all simulation events. */
  events: SimulationEvent[];

  /** Whether the panel is currently open (expanded). */
  open: boolean;

  /** Array of application log entries. */
  appLogs: AppLogEntry[];

  /** Callback to clear all application log entries. */
  onClearAppLogs: () => void;

  /** True while a finished run is being replayed: the charts then follow the events shown, not the final metrics. */
  replaying?: boolean;

  /** Open a bundle in the inspector (used by clicking an event-log row). */
  onSelectBundle?: (id: string) => void;
}

/**
 * Bottom metrics panel with tabbed interface.
 *
 * **Collapsed state**: horizontal summary bar with key metrics.
 * **Expanded state**: three tabs (Charts / Sim Events / App Log).
 */
export default function MetricsPanel({ metrics, events, open, appLogs, onClearAppLogs, replaying = false, onSelectBundle }: Props) {
    const [tab, setTab] = useState("charts");
    // Charts hold theme colours in their Chart.js options, so they are remounted on theme change.
    const theme = themeName();

    let delivered = 0;
    let total = 0;
    for (const e of events) {
        if (e.type === "BUNDLE_CREATE") total++;
        if (e.type === "BUNDLE_DELIVER") delivered++;
    }

    if (!open) {
        const cryptoOverhead = metrics.avg_encrypt_overhead_ms + metrics.avg_decrypt_overhead_ms;
        const items: Array<[string, string]> = [
            [`${metrics.delivered_bundles} / ${metrics.total_bundles}`, "delivered"],
            [`${(metrics.delivery_ratio * 100).toFixed(1)}%`, "Ratio"],
            [`${metrics.avg_latency_seconds.toFixed(1)}s`, "Latency"],
            [`${cryptoOverhead.toFixed(0)}ms`, "Crypto"],
            [`${metrics.dropped_bundles}`, "Dropped"],
            [`${metrics.expired_bundles}`, "Expired"],
            [`${events.length}`, "Events"],
        ];
        return (
            <div className="flex w-full items-center overflow-x-auto text-xs text-ot-muted">
                {items.map(([value, label], i) => (
                    <span
                        key={label}
                        className={`flex items-center gap-1 whitespace-nowrap px-4 ${i > 0 ? "border-l border-ot-border" : ""}`}
                    >
                        <strong className="font-bold tabular-nums text-ot-text">{value}</strong> {label}
                    </span>
                ))}
            </div>
        );
    }

    return (
        <>
            <div className="flex-shrink-0 border-b border-ot-border px-4 pt-2">
                <Tabs
                    value={tab}
                    onChange={setTab}
                    label="Bottom panel"
                    tabs={[
                        { id: "charts", label: "Charts", icon: <Activity size={14} aria-hidden /> },
                        { id: "events", label: `Sim Events (${events.length})`, icon: <List size={14} aria-hidden /> },
                        { id: "applog", label: `App Log (${appLogs.length})`, icon: <FileText size={14} aria-hidden /> },
                    ]}
                />
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto">
                {tab === "charts" && (
                    <div className="grid grid-cols-1 items-start gap-3.5 p-3 md:grid-cols-2 xl:grid-cols-3">
                        <DeliveryGauge metrics={replaying ? liveMetrics(metrics) : metrics} delivered={delivered} total={total} />
                        <LatencyChart key={`latency-${theme}`} events={events} />
                        <CryptoChart key={`crypto-${theme}`} metrics={metrics} />
                        <StatusChart key={`status-${theme}`} metrics={metrics} events={events} />
                        <HopDistributionChart key={`hops-${theme}`} metrics={metrics} />
                        <NetworkStats metrics={metrics} events={events} />
                    </div>
                )}
                {tab === "events" && <div className="px-4 py-2"><EventLog events={events} onSelectBundle={onSelectBundle} /></div>}
                {tab === "applog" && <div className="px-4 py-2"><AppLog logs={appLogs} onClear={onClearAppLogs} /></div>}
            </div>
        </>
    );
}

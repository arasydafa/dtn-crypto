import { describe, it, expect } from "vitest";
import { compareRuns, configLabel } from "../components/runHistory";
import type { MetricsResponse, SimulationConfig } from "../types";

const cfg = {
  router: "epidemic", nodes: 10, duration: 3600, scenario: "disaster", seed: 42,
  message_rate: 1, enable_pcap: false, cpabe_backend: "simulated",
} as SimulationConfig;

const m = (over: Partial<MetricsResponse>) =>
  ({ delivery_ratio: 0.5, avg_latency_seconds: 100, delivered_bundles: 10, total_transfers: 50, ...over }) as MetricsResponse;

describe("configLabel", () => {
  it("lists the settings that matter, and only the non-default extras", () => {
    expect(configLabel(cfg)).toBe("epidemic · disaster · 10 nodes · 3600s · 1.0/min · seed 42");
    const rich = configLabel({ ...cfg, attack: "tamper", attacker_fraction: 0.3, relay_verify: true, cpabe_backend: "bsw07" });
    expect(rich).toContain("tamper 30%");
    expect(rich).toContain("relay-verify");
    expect(rich).toContain("bsw07");
  });
});

describe("compareRuns", () => {
  it("shows signed differences and whether they are improvements", () => {
    const d = compareRuns(m({ delivery_ratio: 0.9, avg_latency_seconds: 60, total_transfers: 30 }), m({}));
    const by = Object.fromEntries(d.map((x) => [x.label, x]));
    expect(by["Ratio"]).toMatchObject({ text: "+40.0 pts", tone: "good" });
    expect(by["Latency"]).toMatchObject({ text: "−40 s", tone: "good" });
    expect(by["Copies/delivery"]).toMatchObject({ text: "−2.0×", tone: "good" });
  });
  it("is neutral when nothing changed", () => {
    expect(compareRuns(m({}), m({})).every((x) => x.tone === "default")).toBe(true);
  });
  it("marks regressions", () => {
    expect(compareRuns(m({ delivery_ratio: 0.2 }), m({}))[0].tone).toBe("bad");
  });
});

describe("configLabel with crypto cost", () => {
  it("mentions a crypto slowdown only when set", () => {
    expect(configLabel(cfg)).not.toContain("crypto");
    expect(configLabel({ ...cfg, crypto_cpu_slowdown: 50 })).toContain("crypto x50");
  });
});

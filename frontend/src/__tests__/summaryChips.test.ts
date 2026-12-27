import { describe, expect, it } from "vitest";
import { summaryChips } from "../components/summaryChips";
import type { MetricsResponse } from "../types";

const base = {
  total_bundles: 69,
  delivered_bundles: 29,
  delivery_ratio: 29 / 69,
  avg_latency_seconds: 170,
  total_transfers: 500,
  avg_encrypt_overhead_ms: 0.5,
  avg_decrypt_overhead_ms: 0.9,
} as MetricsResponse;

const withAttacks = (attacks: Record<string, number>): MetricsResponse => ({ ...base, attacks });

describe("summaryChips", () => {
  it("reports headline results without security chips for an honest run", () => {
    const { results, security } = summaryChips(base);
    expect(security).toEqual([]);
    expect(results.find((c) => c.label === "Delivered")?.value).toBe("29/69");
    expect(results.find((c) => c.label === "Copies/delivery")?.value).toBe("16.2×");
  });

  it("has no overhead when nothing was delivered", () => {
    const { results } = summaryChips({ ...base, delivered_bundles: 0 });
    expect(results.find((c) => c.label === "Copies/delivery")?.value).toBe("–");
  });

  it("measures tampering detection against bundles that reached a destination", () => {
    const { security } = summaryChips(
      withAttacks({ tampered_bundles: 65, tamper_detected: 21 }),
    );
    expect(security).toHaveLength(1);
    expect(security[0]).toMatchObject({ label: "Tampering caught", value: "21/21", tone: "good" });
    expect(security[0].title).toContain("65 bundles were modified");
  });

  it("flags undetected tampering and accepted forgeries as bad", () => {
    const tamper = summaryChips(withAttacks({ tampered_bundles: 5, tamper_detected: 3, tamper_undetected: 2 }));
    expect(tamper.security[0]).toMatchObject({ value: "3/5", tone: "bad" });
    expect(tamper.security[0].title).toContain("DELIVERED undetected");

    const forge = summaryChips(withAttacks({ forge: 10, forged_detected: 7, forged_accepted: 1 }));
    expect(forge.security[0]).toMatchObject({ label: "Forgeries rejected", value: "7/8", tone: "bad" });
  });

  it("reports insider breaches and blackholes", () => {
    const { security } = summaryChips(withAttacks({ insider_attempts: 10, breach: 10, blackhole: 4 }));
    expect(security.find((c) => c.label === "Policy breaches")).toMatchObject({ value: "10/10", tone: "bad" });
    expect(security.find((c) => c.label === "Blackholed")?.value).toBe("4");
    expect(summaryChips(withAttacks({ insider_attempts: 10 })).security[0].tone).toBe("good");
  });
});

describe("summaryChips with policy refusals and relay checks", () => {
  const base = {
    total_bundles: 69,
    delivered_bundles: 65,
    delivery_ratio: 65 / 69,
    avg_latency_seconds: 10,
    total_transfers: 100,
    avg_encrypt_overhead_ms: 0.3,
    avg_decrypt_overhead_ms: 0.3,
  } as MetricsResponse;

  it("adds a Readable chip only when the policy refused some deliveries", () => {
    expect(summaryChips(base).results.map((c) => c.label)).not.toContain("Readable");
    const denied = { ...base, policy_denied_bundles: 20, readable_ratio: 45 / 69 } as MetricsResponse;
    expect(summaryChips(denied).results.find((c) => c.label === "Readable")?.value).toBe("65.2%");
  });

  it("reports what relays stopped", () => {
    const m = {
      ...base,
      attacks: { relay_rejected: 9, tamper_stopped_at_relay: 4, forged_stopped_at_relay: 1 },
    } as MetricsResponse;
    expect(summaryChips(m).security.find((c) => c.label === "Stopped at relay")?.value).toBe("5");
  });
});

describe("group runs", () => {
  const m = {
    total_bundles: 0,
    delivered_bundles: 0,
    delivery_ratio: 0,
    avg_latency_seconds: 0,
    total_transfers: 120,
    avg_encrypt_overhead_ms: 0,
    avg_decrypt_overhead_ms: 0,
    group: { bundles: 5, eligible_total: 40, eligible_reached: 30, reach_ratio: 0.75, avg_first_read_s: 12, avg_last_read_s: 90 },
  } as unknown as MetricsResponse;

  it("reports reach instead of a meaningless 0/0 delivery", () => {
    const { results } = summaryChips(m);
    expect(results.find((c) => c.label === "Eligible reached")?.value).toBe("30/40");
    expect(results.find((c) => c.label === "Reach")?.value).toBe("75.0%");
    expect(results.map((c) => c.label)).not.toContain("Delivered");
  });
});

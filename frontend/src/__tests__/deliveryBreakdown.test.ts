import { describe, expect, it } from "vitest";
import { deliveryBreakdown } from "../components/charts/deliveryBreakdown";
import type { MetricsResponse } from "../types";

const final = {
  total_bundles: 69,
  delivered_bundles: 29,
  dropped_bundles: 2,
  expired_bundles: 15,
} as MetricsResponse;
const empty = { total_bundles: 0, delivered_bundles: 0, dropped_bundles: 0, expired_bundles: 0 } as MetricsResponse;

const value = (rows: { label: string; value: number }[], label: string) => rows.find((r) => r.label === label)?.value;

describe("deliveryBreakdown", () => {
  it("uses the final metrics and derives what is still in transit", () => {
    const { created, ratio, rows } = deliveryBreakdown(final, 0, 0);
    expect(created).toBe(69);
    expect(ratio).toBeCloseTo(29 / 69);
    expect(value(rows, "Delivered")).toBe(29);
    expect(value(rows, "Expired")).toBe(15);
    expect(value(rows, "Dropped")).toBe(2);
    expect(value(rows, "In transit")).toBe(23);
  });

  it("shows how many delivered bundles the policy withheld, only when there are some", () => {
    const none = deliveryBreakdown(final, 0, 0).rows.map((r) => r.label);
    expect(none).not.toContain("unreadable (policy)");
    const some = { ...final, policy_denied_bundles: 6 } as MetricsResponse;
    const { rows, ratio } = deliveryBreakdown(some, 0, 0);
    expect(value(rows, "unreadable (policy)")).toBe(6);
    expect(rows.find((r) => r.label === "unreadable (policy)")?.sub).toBe(true);
    expect(value(rows, "Delivered")).toBe(29);
    expect(ratio).toBeCloseTo(29 / 69);
  });

  it("falls back to live counts while a run is streaming", () => {
    const { created, ratio, rows } = deliveryBreakdown(empty, 3, 10);
    expect(created).toBe(10);
    expect(ratio).toBe(0.3);
    expect(value(rows, "In transit")).toBe(7);
  });

  it("has no ratio before anything exists, and never goes negative", () => {
    expect(deliveryBreakdown(empty, 0, 0).ratio).toBeNull();
    const odd = { ...final, delivered_bundles: 60, dropped_bundles: 10, expired_bundles: 10 } as MetricsResponse;
    expect(value(deliveryBreakdown(odd, 0, 0).rows, "In transit")).toBe(0);
  });
});

describe("deliveryBreakdown for group runs", () => {
  it("counts eligible readers reached", () => {
    const m = { total_bundles: 0, group: { bundles: 4, eligible_total: 20, eligible_reached: 15 } } as unknown as MetricsResponse;
    const { created, ratio, rows } = deliveryBreakdown(m, 0, 0);
    expect(created).toBe(20);
    expect(ratio).toBe(0.75);
    expect(rows.map((r) => [r.label, r.value])).toEqual([["Read", 15], ["Not reached", 5]]);
  });
});

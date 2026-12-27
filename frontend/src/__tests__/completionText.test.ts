import { describe, it, expect } from "vitest";
import { completionText } from "../hooks/useSimulation";
import type { MetricsResponse } from "../types";

describe("completionText", () => {
  it("reports deliveries for a normal run", () => {
    const m = { delivered_bundles: 65, total_bundles: 69, delivery_ratio: 65 / 69 } as MetricsResponse;
    expect(completionText(m)).toBe("Complete! 65/69 delivered (94.2%)");
  });
  it("reports eligible readers for a group run", () => {
    const m = {
      delivered_bundles: 0,
      total_bundles: 0,
      delivery_ratio: 0,
      group: { bundles: 4, eligible_total: 40, eligible_reached: 30, reach_ratio: 0.75 },
    } as unknown as MetricsResponse;
    expect(completionText(m)).toBe("Complete! 30/40 eligible readers reached (75.0%)");
  });
});

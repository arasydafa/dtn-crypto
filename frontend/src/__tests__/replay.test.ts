import { describe, expect, it } from "vitest";
import { upperBound } from "../hooks/useReplay";
import type { SimulationEvent } from "../types";

const ev = (time: number): SimulationEvent =>
  ({ type: "BUNDLE_TRANSFER", time, node_from: "a", node_to: "b", bundle_id: "x", event_data: {} }) as SimulationEvent;

describe("upperBound", () => {
  const events = [0, 0, 5, 5, 5, 9].map(ev);

  it("returns the number of events at or before t", () => {
    expect(upperBound(events, -1)).toBe(0);
    expect(upperBound(events, 0)).toBe(2);
    expect(upperBound(events, 4.9)).toBe(2);
    expect(upperBound(events, 5)).toBe(5);
    expect(upperBound(events, 9)).toBe(6);
    expect(upperBound(events, 1000)).toBe(6);
  });

  it("handles an empty list", () => {
    expect(upperBound([], 3)).toBe(0);
  });
});

describe("seekTime support", () => {
  it("upperBound gives the number of events a time position shows", () => {
    const events = [1, 2, 2, 7].map(ev);
    expect(upperBound(events, 2)).toBe(3);
    expect(upperBound(events, 6.9)).toBe(3);
  });
});

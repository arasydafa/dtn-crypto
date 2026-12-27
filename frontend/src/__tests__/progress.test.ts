import { describe, it, expect } from "vitest";
import { runningText } from "../components/progress";

describe("runningText", () => {
  it("shows the share of simulated time while running", () => {
    expect(runningText("running", "x", 900, 3600)).toBe("Simulation running... 25% of simulated time");
  });
  it("never reaches 100% before the result arrives", () => {
    expect(runningText("running", "x", 3600, 3600)).toContain("99%");
  });
  it("leaves other states and the start alone", () => {
    expect(runningText("done", "Complete!", 900, 3600)).toBe("Complete!");
    expect(runningText("running", "Connecting...", 0, 3600)).toBe("Connecting...");
  });
});

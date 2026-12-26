import { describe, it, expect } from "vitest";
import { parseContactPlan } from "../components/contactPlan";

describe("parseContactPlan", () => {
  it("treats empty text as no plan", () => {
    expect(parseContactPlan("  ")).toEqual({ plan: null, error: null });
  });
  it("accepts a list and the {contacts} wrapper", () => {
    const c = [{ node_a: "node-0", node_b: "node-1", start: 1, end: 2 }];
    expect(parseContactPlan(JSON.stringify(c)).plan).toEqual(c);
    expect(parseContactPlan(JSON.stringify({ contacts: c })).plan).toEqual(c);
  });
  it("reports bad JSON and wrong shapes", () => {
    expect(parseContactPlan("{").error).toMatch(/JSON/);
    expect(parseContactPlan("{}").error).toMatch(/Expected/);
    expect(parseContactPlan("[]").error).toMatch(/Expected/);
  });
});

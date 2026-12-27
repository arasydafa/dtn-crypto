import { describe, it, expect } from "vitest";
import { settingNotes } from "../components/settingsCheck";
import type { SimulationConfig } from "../types";

const base = {
  router: "epidemic",
  nodes: 10,
  duration: 3600,
  scenario: "disaster",
  seed: 42,
  message_rate: 1,
  enable_pcap: false,
  cpabe_backend: "simulated",
} as SimulationConfig;

describe("settingNotes", () => {
  it("is quiet for the defaults", () => {
    expect(settingNotes(base)).toEqual([]);
  });
  it("flags real CP-ABE beyond its limits and offers the fix", () => {
    const notes = settingNotes({ ...base, cpabe_backend: "bsw07", nodes: 30, message_rate: 3 });
    expect(notes).toHaveLength(1);
    expect(notes[0].fix?.patch).toEqual({ nodes: 20, duration: 1800, message_rate: 2 });
  });
  it("accepts real CP-ABE within the limits", () => {
    expect(settingNotes({ ...base, cpabe_backend: "bsw07", duration: 600 })).toEqual([]);
  });
  it("asks for a contact plan when CGR has none", () => {
    expect(settingNotes({ ...base, router: "cgr" })[0].field).toBe("router");
    const plan = [{ node_a: "node-0", node_b: "node-1", start: 1, end: 2 }];
    expect(settingNotes({ ...base, router: "cgr", contact_plan: plan })).toEqual([]);
  });
});

describe("settingNotes for group bundles", () => {
  it("allows epidemic and spray, refuses the others, and warns about the simulated backend", () => {
    expect(settingNotes({ ...base, group_bundles: true, router: "spray", cpabe_backend: "bsw07", duration: 600 })).toEqual([]);
    const notes = settingNotes({ ...base, group_bundles: true, router: "prophet" });
    expect(notes.map((n) => n.field).sort()).toEqual(["cpabe", "router"]);
    expect(notes.find((n) => n.field === "router")?.fix?.patch).toEqual({ router: "epidemic" });
  });
  it("is quiet for group bundles with epidemic and real CP-ABE", () => {
    expect(settingNotes({ ...base, group_bundles: true, cpabe_backend: "bsw07", duration: 600 })).toEqual([]);
  });
});

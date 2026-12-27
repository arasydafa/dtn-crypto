/**
 * @module components/settingsCheck
 * @description Problems with a run configuration that the server would reject, found
 * before pressing Run so the reason shows next to the control that causes it.
 */

import type { SimulationConfig } from "../types";

/** Limits the API enforces for the real (slow) CP-ABE backends. */
export const REAL_ABE_LIMITS = { nodes: 20, duration: 1800, message_rate: 2 };

export interface SettingNote {
  /** Which control the note belongs to. */
  field: "router" | "cpabe";
  text: string;
  /** Patch that resolves the problem, when there is a mechanical one. */
  fix?: { label: string; patch: Partial<SimulationConfig> };
}

export function settingNotes(config: SimulationConfig): SettingNote[] {
  const notes: SettingNote[] = [];
  const backend = config.cpabe_backend ?? "simulated";
  if (backend.startsWith("bsw07")) {
    const over =
      config.nodes > REAL_ABE_LIMITS.nodes ||
      config.duration > REAL_ABE_LIMITS.duration ||
      config.message_rate > REAL_ABE_LIMITS.message_rate;
    if (over) {
      notes.push({
        field: "cpabe",
        text: `Real CP-ABE is slow: at most ${REAL_ABE_LIMITS.nodes} nodes, ${REAL_ABE_LIMITS.duration} s and ${REAL_ABE_LIMITS.message_rate} msg/min.`,
        fix: {
          label: "Apply limits",
          patch: {
            nodes: Math.min(config.nodes, REAL_ABE_LIMITS.nodes),
            duration: Math.min(config.duration, REAL_ABE_LIMITS.duration),
            message_rate: Math.min(config.message_rate, REAL_ABE_LIMITS.message_rate),
          },
        },
      });
    }
  }
  if (config.router === "cgr" && !(config.contact_plan && config.contact_plan.length > 0)) {
    notes.push({
      field: "router",
      text: "CGR routes over a known contact plan: add one in the Contact plan section below.",
    });
  }
  if (config.group_bundles && config.router !== "epidemic" && config.router !== "spray") {
    notes.push({
      field: "router",
      text: "Group bundles are carried by the Epidemic or Spray-and-Wait router only.",
      fix: { label: "Use Epidemic", patch: { router: "epidemic" } },
    });
  }
  if (config.group_bundles && backend === "simulated") {
    notes.push({
      field: "cpabe",
      text: "Group bundles have no other protection than CP-ABE, and the simulated backend is not secure: any node can read them. Pick a real BSW07 backend for a meaningful result.",
    });
  }
  return notes;
}

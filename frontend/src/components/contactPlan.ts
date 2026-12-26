import type { ContactPlanEntry } from "../types";

/** Parse plan text; returns the entries or an error message. */
export function parseContactPlan(
  text: string,
): { plan: ContactPlanEntry[] | null; error: string | null } {
  if (!text.trim()) return { plan: null, error: null };
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return { plan: null, error: "Not valid JSON" };
  }
  const entries =
    data && typeof data === "object" && !Array.isArray(data)
      ? (data as { contacts?: unknown }).contacts
      : data;
  if (!Array.isArray(entries) || entries.length === 0) {
    return { plan: null, error: 'Expected a list of contacts or {"contacts": [...]}' };
  }
  if (entries.length > 5000) return { plan: null, error: "At most 5000 contacts" };
  return { plan: entries as ContactPlanEntry[], error: null };
}

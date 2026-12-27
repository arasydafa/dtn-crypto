import { describe, it, expect } from "vitest";
import { bundleIdAt } from "../components/eventLogHelpers";

type Fake = { textContent: string; parentElement: Fake | null };
const el = (textContent: string, parentElement: Fake | null): HTMLElement => ({ textContent, parentElement }) as unknown as HTMLElement;

describe("bundleIdAt", () => {
  const container = el("[CREATE] Bundle 0000000a created at node-1 [DELIVER] Bundle 0000000b delivered", null);

  it("finds the single bundle of the clicked row, climbing from a child", () => {
    const row = el("t=5.0s [CREATE] Bundle 0000000a created at node-1", container as unknown as Fake);
    const word = el("created", row as unknown as Fake);
    expect(bundleIdAt(word, container)).toBe("0000000a");
  });

  it("finds nothing for rows without a bundle and stops at the container", () => {
    const row = el("t=5.0s [CONTACT UP] node-1 ↔ node-2 in range", container as unknown as Fake);
    expect(bundleIdAt(row, container)).toBeNull();
  });

  it("refuses to guess when the click lands on something spanning several rows", () => {
    const wrapper = el("Bundle 0000000a ... Bundle 0000000b", container as unknown as Fake);
    expect(bundleIdAt(wrapper, container)).toBeNull();
  });
});

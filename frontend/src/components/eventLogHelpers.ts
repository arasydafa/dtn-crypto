/** Helpers for the event log. */

/** The single bundle id a log row mentions, found by walking up from the clicked element. */
export function bundleIdAt(target: HTMLElement, container: HTMLElement): string | null {
    for (let el: HTMLElement | null = target; el && el !== container; el = el.parentElement) {
        const ids = new Set(Array.from((el.textContent ?? "").matchAll(/Bundle ([0-9a-f]{8})/g), (m) => m[1]));
        if (ids.size === 1) return [...ids][0];
        if (ids.size > 1) return null; // climbed past one row into several
    }
    return null;
}

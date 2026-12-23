/**
 * @module components/EmptyState
 * @description Guidance shown over the empty graph before the first run.
 */

import { Play } from "lucide-react";

export default function EmptyState() {
  return (
    <div className="pointer-events-none absolute inset-0 z-20 grid place-items-center">
      <div className="mx-4 max-w-[360px] rounded-ot-lg border border-ot-border bg-ot-bg/90 px-6 py-5 backdrop-blur-sm text-center shadow-ot-md">
        <div className="mx-auto mb-3 grid h-10 w-10 place-items-center rounded-full bg-navy-bg text-navy-text">
          <Play size={18} aria-hidden />
        </div>
        <h2 className="mb-1 text-base font-semibold text-ot-text">Ready to simulate</h2>
        <p className="text-sm leading-relaxed text-ot-muted">
          Pick a scenario and a routing algorithm on the left, optionally turn on an attack, then press{" "}
          <strong className="text-ot-text">Run</strong> (Ctrl+R). Afterwards you can replay the whole run on this graph.
        </p>
      </div>
    </div>
  );
}

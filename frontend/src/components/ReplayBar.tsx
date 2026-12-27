/**
 * @module components/ReplayBar
 * @description Transport controls for replaying a finished simulation on the graph.
 */

import { Pause, Play, SkipBack, SkipForward } from "lucide-react";
import { Button } from "@omega-os/ui";
import type { Replay } from "../hooks/useReplay";

interface Props {
  replay: Replay;
}

const SPEEDS = [
  { value: 30, label: "30×" },
  { value: 120, label: "2 min/s" },
  { value: 600, label: "10 min/s" },
  { value: 3600, label: "1 h/s" },
];

function formatTime(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}

export default function ReplayBar({ replay }: Props) {
  return (
    <div
      className="absolute bottom-3 left-1/2 z-30 flex w-[min(680px,calc(100%-24px))] -translate-x-1/2 items-center gap-2 rounded-ot-md border border-ot-border bg-ot-bg px-3 py-2 shadow-ot-md"
      role="group"
      aria-label="Replay controls (Space: play/pause, ←/→: step, Home/End: start/end)"
      onKeyDown={(e) => {
        const t = e.target as HTMLElement;
        if (t.tagName === "BUTTON" || t.tagName === "SELECT") return;
        if (e.key === " ") {
          e.preventDefault();
          replay.togglePlay();
        } else if (e.key === "Home") {
          e.preventDefault();
          replay.restart();
        } else if (e.key === "End") {
          e.preventDefault();
          replay.showAll();
        }
      }}
    >
      <Button variant="ghost" size="sm" onClick={replay.restart} icon={<SkipBack size={14} aria-hidden />} title="Back to start" aria-label="Back to start" />
      <Button
        variant="primary"
        size="sm"
        onClick={replay.togglePlay}
        icon={replay.playing ? <Pause size={14} aria-hidden /> : <Play size={14} aria-hidden />}
        title={replay.playing ? "Pause" : "Play"}
        aria-label={replay.playing ? "Pause replay" : "Play replay"}
      />
      <Button variant="ghost" size="sm" onClick={replay.showAll} icon={<SkipForward size={14} aria-hidden />} title="Jump to end" aria-label="Jump to end" />

      <input
        type="range"
        className="mx-1 h-1.5 min-w-0 flex-1 cursor-pointer accent-[var(--ot-navy)]"
        min={0}
        max={Math.max(1, Math.ceil(replay.endTime))}
        step={Math.max(1, Math.round(replay.endTime / 200))}
        value={Math.min(replay.time, Math.max(1, Math.ceil(replay.endTime)))}
        onChange={(e) => replay.seekTime(Number(e.target.value))}
        aria-label="Replay position (simulated time)"
        aria-valuetext={`${formatTime(replay.time)} of ${formatTime(replay.endTime)}`}
      />

      <span className="w-[92px] flex-shrink-0 whitespace-nowrap text-center font-mono text-[11px] tabular-nums text-ot-muted sm:w-[112px] sm:text-xs">
        {formatTime(replay.time)} / {formatTime(replay.endTime)}
      </span>

      <select
        className="hidden h-8 flex-shrink-0 rounded-ot-sm border border-ot-border bg-ot-bg px-1.5 text-xs text-ot-text sm:block"
        value={replay.speed}
        onChange={(e) => replay.setSpeed(Number(e.target.value))}
        aria-label="Replay speed"
      >
        {SPEEDS.map((s) => (
          <option key={s.value} value={s.value}>
            {s.label}
          </option>
        ))}
      </select>
    </div>
  );
}

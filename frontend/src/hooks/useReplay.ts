/**
 * @module hooks/useReplay
 * @description Replay of a finished simulation: play/pause, scrub, speed.
 *
 * The graph is fed `graphEvents`, a prefix of the full event list. While a run is
 * live (or fully shown) `index` is `null` and the graph just follows `events`.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { SimulationEvent } from "../types";

/** First index whose event time is greater than `t` (events are time-ordered). */
export function upperBound(events: SimulationEvent[], t: number): number {
  let lo = 0;
  let hi = events.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (events[mid].time <= t) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export interface Replay {
  /** Events to draw on the graph (a prefix of all events while replaying). */
  graphEvents: SimulationEvent[];
  /** Number of events shown, or `null` when everything is shown. */
  index: number | null;
  /** Simulation time of the last event shown. */
  time: number;
  /** Simulation time of the final event. */
  endTime: number;
  playing: boolean;
  /** Simulated seconds per real second. */
  speed: number;
  setSpeed: (speed: number) => void;
  togglePlay: () => void;
  /** Jump to `i` events shown (pauses); `events.length` or more shows everything. */
  seek: (i: number) => void;
  /** Jump to simulation time `t` seconds (pauses): shows every event up to then. */
  seekTime: (t: number) => void;
  restart: () => void;
  showAll: () => void;
}

export function useReplay(events: SimulationEvent[], runId: number): Replay {
  // The replay position belongs to one run: a new run starts live again, which is
  // expressed by ignoring state recorded for another run (no effect, no extra render).
  const [store, setStore] = useState<{ runId: number; index: number | null; playing: boolean }>({
    runId,
    index: null,
    playing: false,
  });
  const current = store.runId === runId ? store : { runId, index: null, playing: false };
  const { index, playing } = current;
  const [speed, setSpeed] = useState(120);

  const eventsRef = useRef(events);
  const indexRef = useRef(index);
  useEffect(() => {
    eventsRef.current = events;
    indexRef.current = index;
  });

  const update = useCallback(
    (next: Partial<{ index: number | null; playing: boolean }>) =>
      setStore((prev) => {
        const base = prev.runId === runId ? prev : { runId, index: null, playing: false };
        return { ...base, runId, ...next };
      }),
    [runId],
  );

  useEffect(() => {
    if (!playing) return;
    const ev = eventsRef.current;
    const at = indexRef.current;
    let t = at === null || at >= ev.length ? 0 : (ev[at - 1]?.time ?? 0);
    let last = performance.now();
    let raf = 0;
    const step = (now: number) => {
      t += ((now - last) / 1000) * speed;
      last = now;
      const idx = upperBound(eventsRef.current, t);
      if (idx >= eventsRef.current.length) {
        update({ index: null, playing: false });
        return;
      }
      update({ index: idx });
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, update]);

  const graphEvents = useMemo(
    () => (index === null ? events : events.slice(0, index)),
    [events, index],
  );
  const endTime = events.length ? events[events.length - 1].time : 0;
  const time = index === null ? endTime : (events[index - 1]?.time ?? 0);

  return {
    graphEvents,
    index,
    time,
    endTime,
    playing,
    speed,
    setSpeed,
    togglePlay: () => {
      if (playing) {
        update({ playing: false });
      } else {
        // Starting from the end replays from the beginning.
        update({ playing: true, index: index === null || index >= events.length ? 0 : index });
      }
    },
    seek: (i: number) => update({ playing: false, index: i >= events.length ? null : Math.max(0, i) }),
    seekTime: (t: number) => {
      const i = upperBound(events, t);
      update({ playing: false, index: i >= events.length ? null : i });
    },
    restart: () => update({ playing: false, index: 0 }),
    showAll: () => update({ playing: false, index: null }),
  };
}

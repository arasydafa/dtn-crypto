/**
 * @module api/client
 * @description HTTP and WebSocket client for communicating with the DTN Crypto Simulator backend.
 *
 * All API calls go through this module. By default requests are same-origin
 * (relative URLs): in production the FastAPI server serves this SPA, and in
 * development Vite proxies `/simulate`, `/scenarios`, `/health` and `/ws` to
 * the backend. Set `VITE_API_URL` (e.g. `http://localhost:8000`) to point the
 * client at a backend on another origin.
 *
 * @example
 * ```typescript
 * import { runSimulation, getScenarios, getWsUrl } from "./api/client";
 *
 * // REST mode
 * const result = await runSimulation({ router: "epidemic", nodes: 10, ... });
 *
 * // WebSocket mode
 * const ws = new WebSocket(getWsUrl());
 * ```
 */

import type { SimulationConfig, SimulationResult, ScenarioInfo } from "../types";

/** Base URL for the FastAPI backend. Empty (same-origin) unless `VITE_API_URL` is set. */
const API: string = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

/**
 * Run a simulation via the REST API.
 *
 * Sends a `POST /simulate` request with the given configuration and waits
 * for the complete result. For real-time streaming, use the WebSocket
 * endpoint instead (see {@link getWsUrl}).
 *
 * @param config - Simulation configuration (router, nodes, duration, etc.).
 * @returns The complete simulation result including metrics, event log, and details.
 * @throws {Error} If the HTTP response is not OK (e.g., 422 validation error, 500 server error).
 *
 * @example
 * ```typescript
 * const result = await runSimulation({
 *   router: "prophet",
 *   nodes: 15,
 *   duration: 1800,
 *   scenario: "deepspace",
 *   seed: 42,
 *   message_rate: 1.0,
 *   enable_pcap: false,
 * });
 *
 * console.log(`Delivery ratio: ${result.metrics.delivery_ratio}`);
 * console.log(`Events: ${result.event_log.length}`);
 * ```
 */
export async function runSimulation(
    config: SimulationConfig,
): Promise<SimulationResult> {
    const resp = await fetch(`${API}/simulate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(config),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return resp.json();
}

/**
 * Fetch the list of available preset scenarios.
 *
 * @returns Array of scenario metadata (key, name, description).
 * @throws {Error} If the HTTP response is not OK.
 *
 * @example
 * ```typescript
 * const scenarios = await getScenarios();
 * scenarios.forEach(s => {
 *   console.log(`${s.key}: ${s.description}`);
 * });
 * // "deepspace: Interplanetary communication with high delays..."
 * ```
 */
export async function getScenarios(): Promise<ScenarioInfo[]> {
    const resp = await fetch(`${API}/scenarios`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return resp.json();
}

/**
 * Construct the WebSocket URL for real-time simulation streaming.
 *
 * Same-origin by default (`ws:` on http pages, `wss:` on https pages). If
 * `VITE_API_URL` is set, its scheme is mapped (`http` to `ws`, `https` to `wss`).
 *
 * @returns WebSocket URL string (e.g., `"ws://localhost:8000/ws/live"`).
 *
 * @example
 * ```typescript
 * const ws = new WebSocket(getWsUrl());
 * ws.onopen = () => {
 *   ws.send(JSON.stringify({ router: "epidemic", nodes: 10, ... }));
 * };
 * ws.onmessage = (event) => {
 *   const data = JSON.parse(event.data);
 *   // Process CONTACT_START, BUNDLE_TRANSFER, FINAL_RESULT, etc.
 * };
 * ```
 */
export function getWsUrl(): string {
    if (API) return API.replace(/^http/, "ws") + "/ws/live";
    const scheme = window.location.protocol === "https:" ? "wss" : "ws";
    return `${scheme}://${window.location.host}/ws/live`;
}

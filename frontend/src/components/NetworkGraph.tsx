/**
 * @module components/NetworkGraph
 * @description D3.js force-directed network graph visualization.
 *
 * Renders nodes as draggable circles with role-based color coding, animated
 * bundle transfers as moving dots, contact links, and path highlighting.
 * Supports zoom/pan, hover tooltips with live stats, and click-to-inspect.
 *
 * The graph processes simulation events incrementally, updating node states,
 * link visibility, and transfer animations in real-time during WebSocket
 * streaming.
 *
 * @example
 * ```tsx
 * <NetworkGraph
 *   numNodes={10}
 *   events={sim.events}
 *   onNodeSelect={sim.selectNode}
 *   highlightPath={["node-0", "node-1", "node-2"]}
 *   animationSpeed={1.5}
 *   runId={sim.runId}
 * />
 * ```
 */

import { useRef, useEffect, useCallback } from "react";
import * as d3 from "d3";
import "./NetworkGraph.css";
import type { SimulationEvent } from "../types";

/**
 * Extended D3 simulation node with a string ID.
 * D3's force simulation mutates x, y, vx, vy on these objects.
 */
interface GraphNode extends d3.SimulationNodeDatum {
    /** Unique node identifier (e.g., `"node-0"`). */
    id: string;
}

/**
 * Extended D3 simulation link with an active flag.
 * Links represent potential contacts between nodes.
 */
interface GraphLink extends d3.SimulationLinkDatum<GraphNode> {
    /** Whether this contact is currently active (nodes in range). */
    active: boolean;
}

/**
 * An in-flight bundle transfer being animated on the graph.
 * Tracked for tooltip display during hover.
 */
interface ActiveTransfer {
    /** Bundle ID being transferred. */
    bundleId: string;

    /** Source node ID. */
    from: string;

    /** Destination node ID. */
    to: string;

    /** Optional plaintext preview for tooltip display. */
    payloadPreview?: string;
}

/**
 * A persistent transfer line that remains visible after the transfer completes.
 * These lines accumulate to show the bundle's routing history on the graph.
 */
interface PersistentTransfer {
    /** Unique key for D3 data binding (`bundleId:from->to`). */
    key: string;

    /** Source node ID. */
    from: string;

    /** Destination node ID. */
    to: string;
}

/**
 * Node role derived from simulation events.
 * Determines the color ring drawn around each node.
 */
type NodeRole = "source" | "relay" | "destination";

/**
 * Props for the NetworkGraph component.
 */
interface Props {
    /** Nodes compromised in this run (node id -> attack); drawn with a red ring. */
    compromised?: Record<string, string>;

    /** Number of nodes to render in the graph. */
    numNodes: number;

    /** Array of simulation events to process for animations and state updates. */
    events: SimulationEvent[];

    /** Callback when a node is clicked (opens the node inspector modal). */
    onNodeSelect?: (nodeId: string) => void;

    /** Ordered list of node IDs to highlight as a path (from bundle selection). */
    highlightPath?: string[];

    /** Animation speed multiplier (0.5x - 3x). Affects transfer dot speed. */
    animationSpeed?: number;

    /** Incrementing counter that resets on each new simulation (triggers D3 re-init). */
    runId?: number;

    /** Layout algorithm for node positioning. */
    layout?: "force" | "circular" | "grid" | "tree";
}

/**
 * D3.js force-directed network graph component.
 *
 * Architecture:
 * - Uses refs (not state) for high-frequency D3 updates to avoid React re-renders
 * - Events are processed incrementally via `processedRef` tracking
 * - Transfer animations use `requestAnimationFrame` with manual interpolation
 * - Role rings are computed from the full event history on each update
 *
 * SVG structure:
 * ```
 * svg
 * ├── defs (glow filter, gradients)
 * └── g.zoom-group
 *     ├── g.links (contact lines + transfer lines)
 *     ├── g.role-rings (colored rings around nodes)
 *     ├── g.bundles (animated transfer dots)
 *     ├── g.nodes (draggable circles)
 *     └── g.labels (node ID text)
 * ```
 */
/** Escape text before interpolating it into tooltip HTML. */
function escapeHtml(text: string): string {
    return text
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

/** Separator for contact keys; node ids contain "-", so it must be something else. */
const CONTACT_KEY_SEP = "|";

/** Build the order-independent key of a contact between two nodes. */
function contactKey(a: string, b: string): string {
    return [a, b].sort().join(CONTACT_KEY_SEP);
}

/** True if the contact key involves exactly this node (not just a matching prefix such as node-1 vs node-10). */
function contactInvolves(key: string, nodeId: string): boolean {
    return key.split(CONTACT_KEY_SEP).includes(nodeId);
}

export default function NetworkGraph({ numNodes, events, onNodeSelect, highlightPath, animationSpeed = 1, runId = 0, layout = "force", compromised }: Props) {
    const containerRef = useRef<HTMLDivElement>(null);
    const svgRef = useRef<SVGSVGElement>(null);
    const simRef = useRef<d3.Simulation<GraphNode, GraphLink> | null>(null);
    const nodesRef = useRef<GraphNode[]>([]);
    const linksRef = useRef<GraphLink[]>([]);
    const activeContactsRef = useRef<Set<string>>(new Set());
    const nodeStatesRef = useRef<Record<string, string>>({});
    const bundleTransitsRef = useRef<
        { id: string; x: number; y: number; color: string }[]
    >([]);
    const processedRef = useRef(0);
    const tooltipRef = useRef<HTMLDivElement>(null);
    const bufferCountsRef = useRef<Record<string, number>>({});
    const deliverCountsRef = useRef<Record<string, number>>({});
    const draggedRef = useRef(false);
    const activeTransfersRef = useRef<ActiveTransfer[]>([]);
    const persistentTransfersRef = useRef<PersistentTransfer[]>([]);
    /** Node pairs that already have a persistent transfer line (one line per pair, not per bundle). */
    const transferPairsRef = useRef<Set<string>>(new Set());
    /** Plaintext previews by bundle id, taken from BUNDLE_CREATE events, for the tooltip. */
    const previewsRef = useRef<Map<string, string>>(new Map());
    const runIdRef = useRef(runId);
    /** Fits the whole graph into the viewport (set up with the zoom behaviour). */
    const fitRef = useRef<() => void>(() => {});
    /** True while a large batch of events is replayed at once (scrubbing): skip per-transfer animation. */
    const skipDotsRef = useRef(false);
    const nodeRolesRef = useRef<Record<string, Set<NodeRole>>>( {});
    const compromisedRef = useRef<Record<string, string>>({});

    /**
     * Render or re-render the graph's nodes, links, and labels.
     * Called after state mutations (not React state — D3 refs).
     */
    const renderGraph = useCallback(() => {
        const svg = d3.select(svgRef.current);
        const linkGroup = svg.select<SVGGElement>("g.links");
        const nodeGroup = svg.select<SVGGElement>("g.nodes");
        const labelGroup = svg.select<SVGGElement>("g.labels");

        // Links - only active ones (use class selector to avoid picking up transfer/highlight lines)
        const visLinks = linksRef.current.filter((l) => l.active);

        const linkSel = linkGroup.selectAll<SVGLineElement, GraphLink>("line.link-base")
            .data(visLinks, (d) => {
                if (!d) return "";
                const s = typeof d.source === "object" ? (d.source as GraphNode).id : String(d.source);
                const t = typeof d.target === "object" ? (d.target as GraphNode).id : String(d.target);
                return s + "-" + t;
            });
        linkSel.exit().remove();
        linkSel.enter().append("line").attr("class", "dtn-link link-base dtn-link-active");

        // Nodes
        const nodes = nodesRef.current;
        const nodeStates = nodeStatesRef.current;
        const nodeSel = nodeGroup
            .selectAll<SVGCircleElement, GraphNode>("circle")
            .data(nodes, (d) => d.id);
        nodeSel.exit().remove();
        const enter = nodeSel
            .enter()
            .append("circle")
            .attr("r", 12)
            .attr("filter", "url(#glow)")
            .attr("cursor", "pointer")
            .attr("tabindex", 0)
            .attr("role", "button")
            .attr("aria-label", (d: GraphNode) => `Open ${d.id}`)
            .on("keydown", function (event: KeyboardEvent, d: GraphNode) {
                if ((event.key === "Enter" || event.key === " ") && onNodeSelect) {
                    event.preventDefault();
                    onNodeSelect(d.id);
                }
            })
            .on("mouseover", function (event: MouseEvent, d: GraphNode) {
                if (!tooltipRef.current || !containerRef.current) return;
                const st = nodeStates[d.id] || "idle";
                const buf = bufferCountsRef.current[d.id] || 0;
                const del = deliverCountsRef.current[d.id] || 0;

                const nodeTransfers = activeTransfersRef.current.filter(
                    (t: ActiveTransfer) => t.from === d.id || t.to === d.id,
                );

                let html = `<div class="text-[13px] font-bold text-navy-text mb-1.5">${d.id}</div>`;
                html += `<div class="flex justify-between gap-3 text-ot-muted py-0.5 text-xs"><span>Status</span><span class="font-semibold text-ot-text">${st}</span></div>`;
                html += `<div class="flex justify-between gap-3 text-ot-muted py-0.5 text-xs"><span>Buffer</span><span class="font-semibold text-ot-text">${buf}</span></div>`;
                html += `<div class="flex justify-between gap-3 text-ot-muted py-0.5 text-xs"><span>Delivered</span><span class="font-semibold text-ot-text">${del}</span></div>`;

                if (nodeTransfers.length > 0) {
                    html += `<div class="h-px bg-ot-border my-1.5"></div>`;
                    html += `<div class="flex justify-between gap-3 py-0.5 text-xs"><span class="font-semibold text-warning">Transfers (${nodeTransfers.length})</span></div>`;
                    for (const transfer of nodeTransfers.slice(0, 3)) {
                        html += `<div class="flex justify-between gap-3 py-0.5 text-[11px] text-ot-muted">`;
                        html += `<span>${escapeHtml(transfer.from)} → ${escapeHtml(transfer.to)}</span>`;
                        html += `</div>`;
                        if (transfer.payloadPreview) {
                            html += `<div class="mt-1 max-h-[60px] overflow-hidden rounded-ot-sm bg-navy-bg px-2 py-1.5 font-mono text-[11px] leading-snug text-navy-text" style="word-break: break-all;">${escapeHtml(transfer.payloadPreview.length > 50 ? transfer.payloadPreview.slice(0, 50) + '...' : transfer.payloadPreview)}</div>`;
                        }
                    }
                }

                tooltipRef.current.innerHTML = html;
                tooltipRef.current.style.display = "block";
                const rect = containerRef.current.getBoundingClientRect();
                tooltipRef.current.style.left = event.clientX - rect.left + 15 + "px";
                tooltipRef.current.style.top = event.clientY - rect.top - 10 + "px";
            })
            .on("mouseout", function () {
                if (tooltipRef.current) tooltipRef.current.style.display = "none";
            })
            .on("click", function (_event: MouseEvent, d: GraphNode) {
                if (!draggedRef.current && onNodeSelect) {
                    onNodeSelect(d.id);
                }
            });

        if (simRef.current) {
            enter.call(
                d3
                    .drag<SVGCircleElement, GraphNode>()
                    .on("start", (event, d) => {
                        draggedRef.current = false;
                        if (!event.active) simRef.current!.alphaTarget(0.3).restart();
                        d.fx = d.x;
                        d.fy = d.y;
                    })
                    .on("drag", (_event, d) => {
                        draggedRef.current = true;
                        d.fx = _event.x;
                        d.fy = _event.y;
                    })
                    .on("end", (event, d) => {
                        if (!event.active) simRef.current!.alphaTarget(0);
                        d.fx = null;
                        d.fy = null;
                    }),
            );
        }

        enter.merge(nodeSel).attr("fill", (d) => {
            const st = nodeStates[d.id] || "idle";
            if (st === "delivering") return "var(--ot-success)";
            if (st === "active") return "var(--ot-navy)";
            return "var(--ot-muted)";
        });

        // Labels
        const labelSel = labelGroup
            .selectAll<SVGTextElement, GraphNode>("text")
            .data(nodes, (d) => d.id);
        labelSel.exit().remove();
        labelSel
            .enter()
            .append("text")
            .attr("class", "dtn-graph-label")
            .attr("dy", 26)
            .merge(labelSel)
            .text((d) => d.id);
    }, [onNodeSelect]);

    /**
     * Compute node roles from the full event history.
     * Roles determine the color rings drawn around each node.
     *
     * @param evts - Events to fold in (only the new ones when updating incrementally).
     * @param roles - Existing role map to update in place (a fresh map by default).
     * @returns Map of node IDs to their set of roles.
     */
    const computeNodeRoles = useCallback((evts: SimulationEvent[], roles: Record<string, Set<NodeRole>> = {}) => {
        for (const evt of evts) {
            if (evt.type === "BUNDLE_CREATE") {
                if (!roles[evt.node_from]) roles[evt.node_from] = new Set();
                roles[evt.node_from].add("source");
            } else if (evt.type === "BUNDLE_TRANSFER") {
                if (!roles[evt.node_from]) roles[evt.node_from] = new Set();
                roles[evt.node_from].add("relay");
                if (!roles[evt.node_to]) roles[evt.node_to] = new Set();
                roles[evt.node_to].add("relay");
            } else if (evt.type === "BUNDLE_DELIVER") {
                if (!roles[evt.node_to]) roles[evt.node_to] = new Set();
                roles[evt.node_to].add("destination");
            }
        }
        return roles;
    }, []);

    /**
     * Render colored rings around nodes based on their roles.
     * Source nodes get an outer ring, relay nodes a middle ring,
     * and destination nodes an inner ring.
     */
    const renderRoleRings = useCallback(() => {
        if (!svgRef.current) return;
        const svg = d3.select(svgRef.current);
        const roleRingsGroup = svg.select<SVGGElement>("g.role-rings");
        if (!roleRingsGroup) return;

        // Flatten roles into array of {nodeId, role, r, ringClass}
        const ringData: Array<{ nodeId: string; role: NodeRole | "compromised"; r: number; ringClass: string }> = [];
        const roleConfig: Record<NodeRole | "compromised", { r: number; ringClass: string }> = {
            compromised: { r: 21, ringClass: "dtn-compromised-ring" },
            source: { r: 17, ringClass: "dtn-source-ring" },
            relay: { r: 15, ringClass: "dtn-relay-ring" },
            destination: { r: 13, ringClass: "dtn-destination-ring" },
        };

        const pos = new Map(nodesRef.current.map((n) => [n.id, n]));
        for (const nodeId of Object.keys(compromisedRef.current)) {
            ringData.push({ nodeId, role: "compromised", ...roleConfig.compromised });
        }
        for (const [nodeId, roleSet] of Object.entries(nodeRolesRef.current)) {
            for (const role of roleSet) {
                ringData.push({ nodeId, role, ...roleConfig[role] });
            }
        }

        const ringSel = roleRingsGroup
            .selectAll<SVGCircleElement, typeof ringData[number]>("circle.dtn-role-ring")
            .data(ringData, (d: typeof ringData[number]) => `${d.nodeId}-${d.role}`);
        ringSel.exit().remove();
        ringSel.enter().append("circle")
            .attr("class", (d) => `dtn-role-ring ${d.ringClass}`)
            .attr("r", (d) => d.r)
            .attr("fill", "none")
            .attr("stroke-width", 1.5)
            .merge(ringSel)
            .attr("cx", (d: typeof ringData[number]) => {
                const node = pos.get(d.nodeId);
                return node?.x ?? 0;
            })
            .attr("cy", (d: typeof ringData[number]) => {
                const node = pos.get(d.nodeId);
                return node?.y ?? 0;
            });
    }, []);

    // Mark compromised nodes (known once the run's result arrives).
    useEffect(() => {
        compromisedRef.current = compromised ?? {};
        renderRoleRings();
    }, [compromised, renderRoleRings]);

    /**
     * Initialize the D3 force simulation, SVG structure, zoom behavior,
     * and resize handler. Runs once on mount and when numNodes changes.
     */
    useEffect(() => {
        if (!svgRef.current || !containerRef.current) return;
        const container = containerRef.current;
        const width = container.clientWidth;
        const height = container.clientHeight;
        const svg = d3.select(svgRef.current);
        svg.selectAll("*").remove();

        // Defs
        const defs = svg.append("defs");
        const filter = defs.append("filter").attr("id", "glow");
        filter.append("feGaussianBlur").attr("stdDeviation", "3").attr("result", "blur");
        const merge = filter.append("feMerge");
        merge.append("feMergeNode").attr("in", "blur");
        merge.append("feMergeNode").attr("in", "SourceGraphic");

        // Link gradient
        const linkGrad = defs.append("linearGradient")
            .attr("id", "linkGradient")
            .attr("gradientUnits", "userSpaceOnUse");
        linkGrad.append("stop").attr("offset", "0%").attr("stop-color", "var(--ot-navy)");
        linkGrad.append("stop").attr("offset", "100%").attr("stop-color", "var(--ot-info)");

        // Path highlight gradient
        const pathGrad = defs.append("linearGradient")
            .attr("id", "pathGradient")
            .attr("gradientUnits", "userSpaceOnUse");
        pathGrad.append("stop").attr("offset", "0%").attr("stop-color", "var(--ot-navy)");
        pathGrad.append("stop").attr("offset", "50%").attr("stop-color", "var(--ot-warning)");
        pathGrad.append("stop").attr("offset", "100%").attr("stop-color", "var(--ot-success)");

        const zoomGroup = svg.append("g").attr("class", "zoom-group");
        const linkGroup = zoomGroup.append("g").attr("class", "links");
        zoomGroup.append("g").attr("class", "role-rings");
        zoomGroup.append("g").attr("class", "bundles");
        const nodeGroup = zoomGroup.append("g").attr("class", "nodes");
        const labelGroup = zoomGroup.append("g").attr("class", "labels");

        // Zoom behavior
        const zoom = d3.zoom<SVGSVGElement, unknown>()
            .scaleExtent([0.3, 4])
            .on("zoom", (event) => {
                zoomGroup.attr("transform", event.transform.toString());
            });
        svg.call(zoom);

        // Fit all nodes into the viewport (leaves room for the toolbar and the legend/replay bar)
        const fitToView = () => {
            const w = container.clientWidth;
            const h = container.clientHeight;
            // d3-zoom needs a laid-out SVG (it reads its width/height); skip while hidden or detached.
            if (!w || !h || !svgRef.current?.isConnected) return;
            const ns = nodesRef.current;
            if (!ns.length || ns.some((n) => n.x == null || n.y == null)) return;
            const xs = ns.map((n) => n.x as number);
            const ys = ns.map((n) => n.y as number);
            const minX = Math.min(...xs) - 70, maxX = Math.max(...xs) + 70;
            // On narrow screens the results strip sits under the toolbar and needs extra room.
            const minY = Math.min(...ys) - (w < 768 ? 145 : 60), maxY = Math.max(...ys) + 85;
            const k = Math.max(0.3, Math.min(2.2, Math.min(w / (maxX - minX), h / (maxY - minY))));
            const tx = w / 2 - (k * (minX + maxX)) / 2;
            const ty = h / 2 - (k * (minY + maxY)) / 2;
            try {
                svg.transition().duration(450).call(zoom.transform, d3.zoomIdentity.translate(tx, ty).scale(k));
            } catch {
                // The SVG lost its layout between the checks above and the transition; try again next time.
            }
        };
        fitRef.current = fitToView;

        // Refit when the canvas size changes (dragging the bottom panel, resizing the window).
        let resizeTimer: ReturnType<typeof setTimeout> | undefined;
        const resizeObserver = new ResizeObserver(() => {
            clearTimeout(resizeTimer);
            resizeTimer = setTimeout(fitToView, 200);
        });
        resizeObserver.observe(container);

        // Double-click to fit the graph to the view
        svg.on("dblclick.zoom", () => fitToView());

        // Create nodes with initial positions (random; layout useEffect will reposition)
        const nodes: GraphNode[] = Array.from({ length: numNodes }, (_, i) => ({
            id: `node-${i}`,
            x: width / 2 + (Math.random() - 0.5) * 100,
            y: height / 2 + (Math.random() - 0.5) * 100,
        }));
        nodesRef.current = nodes;

        // Create all possible links
        const links: GraphLink[] = [];
        for (let i = 0; i < numNodes; i++) {
            for (let j = i + 1; j < numNodes; j++) {
                links.push({ source: `node-${i}`, target: `node-${j}`, active: false });
            }
        }
        linksRef.current = links;

        // Reset state
        activeContactsRef.current = new Set();
        const nodeStates: Record<string, string> = {};
        nodes.forEach((n) => (nodeStates[n.id] = "idle"));
        nodeStatesRef.current = nodeStates;
        bundleTransitsRef.current = [];
        persistentTransfersRef.current = [];
        transferPairsRef.current = new Set();
        previewsRef.current = new Map();
        nodeRolesRef.current = {};
        bufferCountsRef.current = {};
        deliverCountsRef.current = {};
        processedRef.current = 0;

        const simulation: d3.Simulation<GraphNode, GraphLink> = d3
            .forceSimulation(nodes)
            .force("charge", d3.forceManyBody().strength(-200))
            .force("center", d3.forceCenter(width / 2, height / 2))
            .force("collision", d3.forceCollide(30))
            .force("x", d3.forceX(width / 2).strength(0.05))
            .force("y", d3.forceY(height / 2).strength(0.05));

        simulation
            .on("tick", () => {
                const pos = new Map(nodesRef.current.map((n) => [n.id, n]));
                // Update data-bound links
                linkGroup
                    .selectAll<SVGLineElement, GraphLink>("line.link-base")
                    .attr("x1", (d) => ((d.source as GraphNode).x ?? 0))
                    .attr("y1", (d) => ((d.source as GraphNode).y ?? 0))
                    .attr("x2", (d) => ((d.target as GraphNode).x ?? 0))
                    .attr("y2", (d) => ((d.target as GraphNode).y ?? 0));

                // Update persistent transfer lines
                linkGroup
                    .selectAll<SVGLineElement, PersistentTransfer>("line.dtn-link-transfer")
                    .attr("x1", (d) => {
                        const node = pos.get(d.from);
                        return node?.x ?? 0;
                    })
                    .attr("y1", (d) => {
                        const node = pos.get(d.from);
                        return node?.y ?? 0;
                    })
                    .attr("x2", (d) => {
                        const node = pos.get(d.to);
                        return node?.x ?? 0;
                    })
                    .attr("y2", (d) => {
                        const node = pos.get(d.to);
                        return node?.y ?? 0;
                    });

                nodeGroup
                    .selectAll<SVGCircleElement, GraphNode>("circle")
                    .attr("cx", (d) => d.x ?? 0)
                    .attr("cy", (d) => d.y ?? 0);

                labelGroup
                    .selectAll<SVGTextElement, GraphNode>("text")
                    .attr("x", (d) => d.x ?? 0)
                    .attr("y", (d) => d.y ?? 0);

                // Update role rings
                const roleRingsGroup = svgRef.current ? d3.select(svgRef.current).select<SVGGElement>("g.role-rings") : null;
                if (roleRingsGroup) {
                    roleRingsGroup
                        .selectAll<SVGCircleElement, { nodeId: string; role: NodeRole | "compromised"; r: number; ringClass: string }>("circle.dtn-role-ring")
                        .attr("cx", (d) => {
                            const node = pos.get(d.nodeId);
                            return node?.x ?? 0;
                        })
                        .attr("cy", (d) => {
                            const node = pos.get(d.nodeId);
                            return node?.y ?? 0;
                        });
                }

                // Bundle dots
                const bundleGroup = d3.select(svgRef.current).select<SVGGElement>("g.bundles");
                const bSel = bundleGroup
                    .selectAll<SVGCircleElement, { id: string; x: number; y: number; color: string }>("circle")
                    .data(bundleTransitsRef.current, (d) => d.id);
                bSel.exit().remove();
                bSel
                    .enter()
                    .append("circle")
                    .attr("r", 5)
                    .attr("fill", (d) => d.color)
                    .merge(bSel)
                    .attr("cx", (d) => d.x)
                    .attr("cy", (d) => d.y);
            });

        simulation.on("end", fitToView);
        simRef.current = simulation;
        renderGraph();

        /**
         * Handle window resize by re-centering the force simulation.
         */
        const handleResize = () => {
            const w = container.clientWidth;
            const h = container.clientHeight;
            simulation.force("center", d3.forceCenter(w / 2, h / 2));
            simulation.force("x", d3.forceX(w / 2).strength(0.05));
            simulation.force("y", d3.forceY(h / 2).strength(0.05));
            simulation.alpha(0.3).restart();
        };
        window.addEventListener("resize", handleResize);

        return () => {
            window.removeEventListener("resize", handleResize);
            resizeObserver.disconnect();
            clearTimeout(resizeTimer);
            simulation.stop();
        };
    }, [numNodes, renderGraph]);

    /**
     * Handle layout changes: reposition nodes to new layout positions
     * and restart the simulation with appropriate forces.
     * Does NOT reset event state — simulation continues from current position.
     */
    useEffect(() => {
        if (!svgRef.current || !containerRef.current) return;
        if (!simRef.current) return;

        const container = containerRef.current;
        const width = container.clientWidth;
        const height = container.clientHeight;
        const nodes = nodesRef.current;

        // Compute new positions based on layout
        for (let i = 0; i < nodes.length; i++) {
            if (layout === "circular") {
                const angle = (2 * Math.PI * i) / nodes.length;
                const radius = Math.min(width, height) * 0.35;
                nodes[i].x = width / 2 + radius * Math.cos(angle);
                nodes[i].y = height / 2 + radius * Math.sin(angle);
            } else if (layout === "grid") {
                const cols = Math.ceil(Math.sqrt(nodes.length));
                const cellW = width / (cols + 1);
                const cellH = height / (Math.ceil(nodes.length / cols) + 1);
                nodes[i].x = cellW * ((i % cols) + 1);
                nodes[i].y = cellH * (Math.floor(i / cols) + 1);
            } else if (layout === "tree") {
                const level = Math.floor(Math.log2(i + 1));
                const posInLevel = i - (Math.pow(2, level) - 1);
                const nodesInLevel = Math.pow(2, level);
                const levelWidth = width * 0.8;
                nodes[i].x = (width / 2) + (posInLevel - (nodesInLevel - 1) / 2) * (levelWidth / nodesInLevel);
                nodes[i].y = 60 + level * (height / (Math.floor(Math.log2(nodes.length)) + 2));
            }
            // For "force", keep current positions — forces will settle naturally
        }

        // Stop old simulation and create new one with layout-appropriate forces
        simRef.current.stop();
        let simulation: d3.Simulation<GraphNode, GraphLink>;
        if (layout === "force") {
            simulation = d3
                .forceSimulation(nodes)
                .force("charge", d3.forceManyBody().strength(-200))
                .force("center", d3.forceCenter(width / 2, height / 2))
                .force("collision", d3.forceCollide(30))
                .force("x", d3.forceX(width / 2).strength(0.05))
                .force("y", d3.forceY(height / 2).strength(0.05));
        } else {
            simulation = d3
                .forceSimulation(nodes)
                .force("collision", d3.forceCollide(25))
                .force("x", d3.forceX((d) => (d as GraphNode).x!).strength(0.8))
                .force("y", d3.forceY((d) => (d as GraphNode).y!).strength(0.8));
        }

        // Bind tick handler (same as init)
        const svg = d3.select(svgRef.current);
        const linkGroup = svg.select<SVGGElement>("g.links");
        const nodeGroup = svg.select<SVGGElement>("g.nodes");
        const labelGroup = svg.select<SVGGElement>("g.labels");

        simulation.on("tick", () => {
            const pos = new Map(nodesRef.current.map((n) => [n.id, n]));
            linkGroup
                .selectAll<SVGLineElement, GraphLink>("line.link-base")
                .attr("x1", (d) => ((d.source as GraphNode).x ?? 0))
                .attr("y1", (d) => ((d.source as GraphNode).y ?? 0))
                .attr("x2", (d) => ((d.target as GraphNode).x ?? 0))
                .attr("y2", (d) => ((d.target as GraphNode).y ?? 0));

            linkGroup
                .selectAll<SVGLineElement, PersistentTransfer>("line.dtn-link-transfer")
                .attr("x1", (d) => pos.get(d.from)?.x ?? 0)
                .attr("y1", (d) => pos.get(d.from)?.y ?? 0)
                .attr("x2", (d) => pos.get(d.to)?.x ?? 0)
                .attr("y2", (d) => pos.get(d.to)?.y ?? 0);

            nodeGroup
                .selectAll<SVGCircleElement, GraphNode>("circle")
                .attr("cx", (d) => d.x ?? 0)
                .attr("cy", (d) => d.y ?? 0);

            labelGroup
                .selectAll<SVGTextElement, GraphNode>("text")
                .attr("x", (d) => d.x ?? 0)
                .attr("y", (d) => d.y ?? 0);

            const roleRingsGroup = svg.select<SVGGElement>("g.role-rings");
            roleRingsGroup
                .selectAll<SVGCircleElement, { nodeId: string; role: NodeRole | "compromised"; r: number; ringClass: string }>("circle.dtn-role-ring")
                .attr("cx", (d) => pos.get(d.nodeId)?.x ?? 0)
                .attr("cy", (d) => pos.get(d.nodeId)?.y ?? 0);

            const bundleGroup = svg.select<SVGGElement>("g.bundles");
            const bSel = bundleGroup
                .selectAll<SVGCircleElement, { id: string; x: number; y: number; color: string }>("circle")
                .data(bundleTransitsRef.current, (d) => d.id);
            bSel.exit().remove();
            bSel
                .enter()
                .append("circle")
                .attr("r", 5)
                .attr("fill", (d) => d.color)
                .merge(bSel)
                .attr("cx", (d) => d.x)
                .attr("cy", (d) => d.y);
        });

        simRef.current = simulation;
        renderGraph();
        const fitTimer = setTimeout(() => fitRef.current(), 900);
        return () => clearTimeout(fitTimer);
    }, [layout, renderGraph]);

    /**
     * Process a single simulation event, mutating refs for D3 updates.
     *
     * Event types handled:
     * - `CONTACT_START` — activate link, mark nodes as active
     * - `CONTACT_END` — deactivate link, revert node states
     * - `BUNDLE_CREATE` — increment source node buffer count
     * - `BUNDLE_TRANSFER` — create transfer line, animate dot, track for tooltip
     * - `BUNDLE_DELIVER` — flash destination node green, increment deliver count
     *
     * @param evt - The simulation event to process.
     */
    /**
     * Draw one persistent line per node pair that has carried a bundle.
     * Called once per batch of events (not per event) so cost stays linear.
     */
    const renderTransferLines = useCallback(() => {
        if (!svgRef.current) return;
        const pos = new Map(nodesRef.current.map((n) => [n.id, n]));
        const linkGroup = d3.select(svgRef.current).select<SVGGElement>("g.links");
        const sel = linkGroup
            .selectAll<SVGLineElement, PersistentTransfer>("line.dtn-link-transfer")
            .data(persistentTransfersRef.current, (d) => d.key);
        sel.exit().remove();
        sel.enter()
            .append("line")
            .attr("class", "dtn-link dtn-link-transfer")
            .attr("x1", (d) => pos.get(d.from)?.x ?? 0)
            .attr("y1", (d) => pos.get(d.from)?.y ?? 0)
            .attr("x2", (d) => pos.get(d.to)?.x ?? 0)
            .attr("y2", (d) => pos.get(d.to)?.y ?? 0);
    }, []);

    /**
     * Clear everything derived from the event stream, so a new run (or Reset)
     * starts from a clean graph even when the node count is unchanged.
     */
    const resetGraphState = useCallback(() => {
        activeContactsRef.current = new Set();
        linksRef.current.forEach((l) => {
            l.active = false;
        });
        for (const id of Object.keys(nodeStatesRef.current)) nodeStatesRef.current[id] = "idle";
        bundleTransitsRef.current = [];
        activeTransfersRef.current = [];
        persistentTransfersRef.current = [];
        transferPairsRef.current = new Set();
        previewsRef.current = new Map();
        nodeRolesRef.current = {};
        bufferCountsRef.current = {};
        deliverCountsRef.current = {};
        if (svgRef.current) {
            d3.select(svgRef.current).selectAll("line.dtn-link-transfer").remove();
        }
        renderRoleRings();
        renderGraph();
    }, [renderGraph, renderRoleRings]);

    const processEvent = useCallback(
        (evt: SimulationEvent) => {
            const nodes = nodesRef.current;
            const links = linksRef.current;
            const activeContacts = activeContactsRef.current;
            const nodeStates = nodeStatesRef.current;

            if (evt.type === "CONTACT_START") {
                const key = contactKey(evt.node_from, evt.node_to);
                activeContacts.add(key);
                const link = links.find((l) => {
                    const s = typeof l.source === "object" ? (l.source as GraphNode).id : String(l.source);
                    const t = typeof l.target === "object" ? (l.target as GraphNode).id : String(l.target);
                    return contactKey(s, t) === key;
                });
                if (link) link.active = true;
                nodeStates[evt.node_from] = "active";
                nodeStates[evt.node_to] = "active";
            } else if (evt.type === "CONTACT_END") {
                const key = contactKey(evt.node_from, evt.node_to);
                activeContacts.delete(key);
                const link = links.find((l) => {
                    const s = typeof l.source === "object" ? (l.source as GraphNode).id : String(l.source);
                    const t = typeof l.target === "object" ? (l.target as GraphNode).id : String(l.target);
                    return contactKey(s, t) === key;
                });
                if (link) link.active = false;
                [evt.node_from, evt.node_to].forEach((nid) => {
                    const hasContact = [...activeContacts].some((k) => contactInvolves(k, nid));
                    if (!hasContact) nodeStates[nid] = "idle";
                });
            } else if (evt.type === "BUNDLE_CREATE") {
                const created = evt.event_data?.plaintext_preview;
                if (typeof created === "string" && created) {
                    previewsRef.current.set(evt.bundle_id, created);
                }
                bufferCountsRef.current[evt.node_from] =
                    (bufferCountsRef.current[evt.node_from] || 0) + 1;
            } else if (evt.type === "BUNDLE_TRANSFER") {
                const src = nodes.find((n) => n.id === evt.node_from);
                const dst = nodes.find((n) => n.id === evt.node_to);
                if (src && dst && src.x != null && src.y != null && dst.x != null && dst.y != null) {
                    // One persistent line per node pair (drawn once per batch, see renderTransferLines)
                    const transferKey = `${evt.node_from}->${evt.node_to}`;
                    if (!transferPairsRef.current.has(transferKey)) {
                        transferPairsRef.current.add(transferKey);
                        persistentTransfersRef.current.push({
                            key: transferKey,
                            from: evt.node_from,
                            to: evt.node_to,
                        });
                    }

                    if (!skipDotsRef.current) {
                        // Track active transfer for tooltip
                        const preview = previewsRef.current.get(evt.bundle_id);
                        activeTransfersRef.current.push({
                            bundleId: evt.bundle_id,
                            from: evt.node_from,
                            to: evt.node_to,
                            payloadPreview: preview ? preview.slice(0, 100) : undefined,
                        });

                        // Animated dot
                        const dotId = evt.bundle_id + "-" + Math.random().toString(36).slice(2, 6);
                        const dot = { id: dotId, x: src.x, y: src.y, color: "var(--ot-warning)" };
                        bundleTransitsRef.current.push(dot);
                        const dur = Math.max(50, 400 / animationSpeed);
                        const startTime = performance.now();
                        const srcX = src.x, srcY = src.y, dstX = dst.x, dstY = dst.y;
                        const animate = (now: number) => {
                            const t = Math.min((now - startTime) / dur, 1);
                            dot.x = srcX + (dstX - srcX) * t;
                            dot.y = srcY + (dstY - srcY) * t;
                            if (t < 1) {
                                requestAnimationFrame(animate);
                            } else {
                                bundleTransitsRef.current = bundleTransitsRef.current.filter(
                                    (b) => b.id !== dotId,
                                );
                                activeTransfersRef.current = activeTransfersRef.current.filter(
                                    (tr: ActiveTransfer) => !(tr.bundleId === evt.bundle_id && tr.to === evt.node_to),
                                );
                            }
                        };
                        requestAnimationFrame(animate);
                    }
                }
                bufferCountsRef.current[evt.node_to] =
                    (bufferCountsRef.current[evt.node_to] || 0) + 1;
            } else if (evt.type === "BUNDLE_DELIVER") {
                deliverCountsRef.current[evt.node_to] =
                    (deliverCountsRef.current[evt.node_to] || 0) + 1;
                nodeStates[evt.node_to] = "delivering";
                const nodeId = evt.node_to;
                setTimeout(() => {
                    if (nodeStatesRef.current[nodeId] === "delivering") {
                        const hasContact = [...activeContactsRef.current].some((k) =>
                            contactInvolves(k, nodeId),
                        );
                        nodeStatesRef.current[nodeId] = hasContact ? "active" : "idle";
                        renderGraph();
                    }
                }, 600);
            }
        },
        [renderGraph, animationSpeed],
    );

    /**
     * Process newly arrived events since the last render.
     * The graph is reset when a new run starts (runId changes) or the event
     * list shrinks (Reset), even if the node count is unchanged. Node roles
     * are updated incrementally from the new events only.
     */
    useEffect(() => {
        if (runId !== runIdRef.current || events.length < processedRef.current) {
            runIdRef.current = runId;
            processedRef.current = 0;
            resetGraphState();
        }

        const start = processedRef.current;
        if (start >= events.length) return;

        const newEvents = events.slice(start);
        processedRef.current = events.length;

        // Jumping many events at once (replay scrubbing) must not spawn thousands of animations.
        skipDotsRef.current = newEvents.length > 60;
        for (const evt of newEvents) {
            processEvent(evt);
        }
        skipDotsRef.current = false;

        computeNodeRoles(newEvents, nodeRolesRef.current);
        renderTransferLines();
        renderRoleRings();
        renderGraph();
    }, [events, runId, renderGraph, processEvent, computeNodeRoles, renderRoleRings, renderTransferLines, resetGraphState]);

    /**
     * Draw highlighted path lines when a bundle is selected.
     * Lines are drawn with a gradient stroke and glow effect.
     */
    useEffect(() => {
        if (!svgRef.current) return;
        const svg = d3.select(svgRef.current);
        const linkGroup = svg.select<SVGGElement>("g.links");

        // Remove previous highlights
        linkGroup.selectAll("line.dtn-link-highlighted").remove();

        if (!highlightPath || highlightPath.length < 2) return;

        const nodes = nodesRef.current;
        for (let i = 0; i < highlightPath.length - 1; i++) {
            const srcId = highlightPath[i];
            const dstId = highlightPath[i + 1];
            const src = nodes.find((n) => n.id === srcId);
            const dst = nodes.find((n) => n.id === dstId);
            if (src && dst && src.x != null && src.y != null && dst.x != null && dst.y != null) {
                linkGroup
                    .append("line")
                    .attr("class", "dtn-link dtn-link-highlighted")
                    .attr("x1", src.x)
                    .attr("y1", src.y)
                    .attr("x2", dst.x)
                    .attr("y2", dst.y);
            }
        }
    }, [highlightPath]);

    return (
        <div className="relative h-full w-full" ref={containerRef}>
            <svg ref={svgRef} className="block h-full w-full" />
            <div
                ref={tooltipRef}
                className="pointer-events-none absolute z-[100] hidden max-w-[280px] rounded-ot-md border border-ot-border bg-ot-bg px-4 py-3 text-xs shadow-ot-lg"
                style={{ display: "none" }}
            />
            <div className="pointer-events-none absolute bottom-4 left-4 z-30 hidden gap-4 md:flex rounded-ot-md border border-ot-border bg-ot-bg px-4 py-3.5 text-[11px] shadow-ot-md">
                <div className="flex flex-col gap-1.5">
                    <div className="mb-0.5 text-[10px] font-bold uppercase tracking-wider text-ot-muted">Node Roles</div>
                    <div className="flex items-center gap-2 font-medium text-ot-text">
                        <span className="inline-block h-2.5 w-2.5 rounded-full border-[1.5px] border-navy"></span>
                        <span>Source</span>
                    </div>
                    <div className="flex items-center gap-2 font-medium text-ot-text">
                        <span className="inline-block h-2.5 w-2.5 rounded-full border-[1.5px] border-dashed border-navy"></span>
                        <span>Relay</span>
                    </div>
                    <div className="flex items-center gap-2 font-medium text-ot-text">
                        <span className="inline-block h-2.5 w-2.5 rounded-full border-[1.5px] border-success"></span>
                        <span>Destination</span>
                    </div>
                </div>
                <div className="flex flex-col gap-1.5">
                    <div className="mb-0.5 text-[10px] font-bold uppercase tracking-wider text-ot-muted">Connections</div>
                    <div className="flex items-center gap-2 font-medium text-ot-text">
                        <span className="inline-block h-[2.5px] w-5 bg-gradient-to-r from-navy to-info"></span>
                        <span>Active Contact</span>
                    </div>
                    <div className="flex items-center gap-2 font-medium text-ot-text">
                        <span className="inline-block h-0 w-5 border-t-[1.5px] border-dashed border-warning opacity-60"></span>
                        <span>Transfer</span>
                    </div>
                </div>
            </div>
        </div>
    );
}

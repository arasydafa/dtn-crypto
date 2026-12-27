import { useRef, useEffect } from "react";
import {
  Chart,
  LineController,
  LineElement,
  PointElement,
  LinearScale,
  CategoryScale,
  Filler,
  Tooltip,
} from "chart.js";
import type { SimulationEvent } from "../../types";
import { Card } from "@omega-os/ui";
import { chartTheme } from "./theme";

Chart.register(LineController, LineElement, PointElement, LinearScale, CategoryScale, Filler, Tooltip);

interface Props {
  events: SimulationEvent[];
}

export default function LatencyChart({ events }: Props) {
  const theme = chartTheme();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const chartRef = useRef<Chart | null>(null);
  const latenciesRef = useRef<number[]>([]);

  useEffect(() => {
    if (!canvasRef.current) return;
    const chart = new Chart(canvasRef.current, {
      type: "line",
      data: {
        labels: [] as string[],
        datasets: [
          {
            data: [],
            borderColor: "#4f8cff",
            borderWidth: 2,
            fill: false,
            tension: 0.3,
            pointRadius: 3,
            pointHoverRadius: 6,
            pointBackgroundColor: "#4f8cff",
            pointBorderColor: "#fff",
            pointBorderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: {
          mode: "index",
          intersect: false,
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            enabled: true,
            backgroundColor: theme.tooltipBg,
            titleColor: theme.tooltipTitle,
            bodyColor: theme.tooltipBody,
            borderColor: theme.tooltipBorder,
            borderWidth: 1,
            padding: 10,
            displayColors: false,
            callbacks: {
              title: (items) => `Delivered at t=${items[0].label}s`,
              label: (item) => `Latency: ${(item.parsed.y ?? 0).toFixed(2)}s`,
            },
          },
        },
        scales: {
          x: {
            display: true,
            title: { display: true, text: "Simulated time of delivery (s)", color: theme.tick, font: { size: 10 } },
            ticks: { color: theme.tick, font: { size: 10 }, maxTicksLimit: 10 },
            grid: { color: theme.grid },
          },
          y: {
            display: true,
            title: { display: true, text: "Seconds", color: theme.tick, font: { size: 10 } },
            ticks: { color: theme.tick, font: { size: 10 } },
            grid: { color: theme.grid },
          },
        },
      },
    });
    chartRef.current = chart;
    return () => { chart.destroy(); };
  // Built once per mount; MetricsPanel remounts the chart (via key) when the theme changes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;

    const deliveries = events.filter(
      (e) => e.type === "BUNDLE_DELIVER" && (e.latency != null || e.event_data?.latency != null),
    );
    const times = deliveries.map((e) => Math.round(e.time));
    const newLatencies = deliveries.map(
      (e) => (e.latency ?? e.event_data?.latency) as number,
    );

    if (newLatencies.length === latenciesRef.current.length) return;

    latenciesRef.current = newLatencies;
    const labels = times.map(String);
    const sliceStart = Math.max(0, newLatencies.length - 50);
    chart.data.labels = labels.slice(sliceStart);
    chart.data.datasets[0].data = newLatencies.slice(sliceStart);
    chart.update("none");
  }, [events]);

  return (
    <Card className="flex h-[210px] flex-col overflow-hidden !p-3.5">
      <h3 className="mb-1.5 text-[10px] uppercase tracking-wider text-ot-muted">Latency Over Time</h3>
      <div className="relative min-h-0 flex-1">
        <canvas ref={canvasRef} className="!h-full !w-full" />
      </div>
    </Card>
  );
}

import { useRef, useEffect } from "react";
import {
  Chart,
  BarController,
  BarElement,
  LinearScale,
  CategoryScale,
  Tooltip,
} from "chart.js";
import type { MetricsResponse } from "../../types";
import { Card } from "@omega-os/ui";
import { chartTheme } from "./theme";

Chart.register(BarController, BarElement, LinearScale, CategoryScale, Tooltip);

interface Props {
  metrics: MetricsResponse;
}

export default function HopDistributionChart({ metrics }: Props) {
  const theme = chartTheme();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const chartRef = useRef<Chart | null>(null);

  useEffect(() => {
    if (!canvasRef.current) return;
    const chart = new Chart(canvasRef.current, {
      type: "bar",
      data: {
        labels: [] as string[],
        datasets: [{
          data: [],
          backgroundColor: "#4f8cff",
          borderRadius: 4,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            enabled: true,
            backgroundColor: theme.tooltipBg,
            titleColor: theme.tooltipTitle,
            bodyColor: theme.tooltipBody,
            borderColor: theme.tooltipBorder,
            borderWidth: 1,
            callbacks: {
              label: (item) => `${item.parsed.y} bundles`,
            },
          },
        },
        scales: {
          x: {
            display: true,
            title: { display: true, text: "Hop Count", color: theme.tick, font: { size: 10 } },
            ticks: { color: theme.tick, font: { size: 10 } },
            grid: { display: false },
          },
          y: {
            display: true,
            title: { display: true, text: "Bundles", color: theme.tick, font: { size: 10 } },
            ticks: { color: theme.tick, font: { size: 10 }, stepSize: 1 },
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
    const dist = metrics.hop_count_distribution || {};
    const keys = Object.keys(dist).sort((a, b) => Number(a) - Number(b));
    chart.data.labels = keys.map((k) => `Hop ${k}`);
    chart.data.datasets[0].data = keys.map((k) => dist[k]);
    chart.update("none");
  }, [metrics]);

  return (
    <Card className="flex h-[210px] flex-col overflow-hidden !p-3.5">
      <h3 className="mb-1.5 text-[10px] uppercase tracking-wider text-ot-muted">Hop Count Distribution</h3>
      <div className="relative min-h-0 flex-1">
        <canvas ref={canvasRef} className="!h-full !w-full" />
      </div>
    </Card>
  );
}

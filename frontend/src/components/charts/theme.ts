/**
 * @module components/charts/theme
 * @description Theme-aware Chart.js colours (the charts used dark-theme hex values on both themes).
 */

export interface ChartTheme {
  grid: string;
  tick: string;
  tooltipBg: string;
  tooltipTitle: string;
  tooltipBody: string;
  tooltipBorder: string;
}

const dark: ChartTheme = {
  grid: "#2d3140",
  tick: "#8b90a0",
  tooltipBg: "rgba(18, 20, 28, 0.95)",
  tooltipTitle: "#e5e7f0",
  tooltipBody: "#8b8fa5",
  tooltipBorder: "#2a2d3e",
};

const light: ChartTheme = {
  grid: "#e5e7eb",
  tick: "#6b7280",
  tooltipBg: "rgba(255, 255, 255, 0.97)",
  tooltipTitle: "#111827",
  tooltipBody: "#4b5563",
  tooltipBorder: "#d1d5db",
};

/** Colours for the active theme (the app toggles `light-theme` on `<body>`). */
export function chartTheme(): ChartTheme {
  return typeof document !== "undefined" && document.body.classList.contains("light-theme") ? light : dark;
}

/** Name of the active theme; use it as a React `key` so charts are rebuilt when the theme changes. */
export function themeName(): "light" | "dark" {
  return chartTheme() === light ? "light" : "dark";
}

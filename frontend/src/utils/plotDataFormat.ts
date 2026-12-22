/**
 * Pure plot-data formatters and SVG export helpers for the five M3 plot series
 * (M3-T23): k-eff by batch, Shannon entropy by batch, radial and axial power
 * profiles, neutron flux energy spectrum, and control worth curves.
 *
 * Formatters turn backend plot payloads into renderer-independent chart models
 * (axes, series, 1-sigma error bars, annotations). The SVG helper serializes a
 * chart model to standalone SVG markup, which is also the source for PNG export.
 */

import type {
  ControlWorthSeries,
  FluxSpectrumSeries,
  KeffByBatchSeries,
  PlotDataPayload,
  PlotId,
  PowerProfilesSeries,
  ShannonEntropySeries,
} from "../api/runFeedbackClient";

export type AxisScale = "linear" | "log";

export interface ChartPoint {
  x: number;
  y: number;
  sigmaY?: number;
}

export interface ChartSeries {
  id: string;
  label: string;
  kind: "line" | "step" | "bar";
  points: ChartPoint[];
}

export interface ChartAnnotation {
  kind: "vertical_line" | "horizontal_line" | "band" | "note";
  label: string;
  value?: number;
  low?: number;
  high?: number;
}

export interface ChartModel {
  plotId: PlotId;
  title: string;
  available: boolean;
  unavailableReason?: string;
  xLabel: string;
  yLabel: string;
  xScale: AxisScale;
  series: ChartSeries[];
  annotations: ChartAnnotation[];
}

function unavailable(plotId: PlotId, title: string, reason: string | undefined): ChartModel {
  return {
    plotId,
    title,
    available: false,
    unavailableReason: reason ?? "plot data not available",
    xLabel: "",
    yLabel: "",
    xScale: "linear",
    series: [],
    annotations: [],
  };
}

export function formatKeffByBatch(series: KeffByBatchSeries | undefined): ChartModel {
  const title = "k-effective by batch";
  if (!series || !series.available || !series.points || series.points.length === 0) {
    return unavailable("keff_by_batch", title, series?.reason);
  }
  const generation: ChartPoint[] = [];
  const cumulative: ChartPoint[] = [];
  for (const p of series.points) {
    if (typeof p.k_generation === "number") {
      generation.push({ x: p.batch, y: p.k_generation });
    }
    if (typeof p.keff_mean === "number") {
      const point: ChartPoint = { x: p.batch, y: p.keff_mean };
      if (typeof p.keff_std_dev === "number") {
        point.sigmaY = p.keff_std_dev;
      }
      cumulative.push(point);
    }
  }
  const chartSeries: ChartSeries[] = [];
  if (generation.length > 0) {
    chartSeries.push({ id: "k_generation", label: "k per generation", kind: "line", points: generation });
  }
  if (cumulative.length > 0) {
    chartSeries.push({
      id: "keff_mean",
      label: "Cumulative k-effective (1 sigma)",
      kind: "line",
      points: cumulative,
    });
  }
  const annotations: ChartAnnotation[] = [];
  if (typeof series.inactive_batches === "number") {
    annotations.push({
      kind: "vertical_line",
      label: "End of inactive batches",
      value: series.inactive_batches,
    });
  }
  return {
    plotId: "keff_by_batch",
    title,
    available: chartSeries.length > 0,
    xLabel: series.x_label ?? "Batch",
    yLabel: series.y_label ?? "k-effective",
    xScale: "linear",
    series: chartSeries,
    annotations,
  };
}

export function formatShannonEntropy(series: ShannonEntropySeries | undefined): ChartModel {
  const title = "Shannon entropy by batch";
  if (
    !series ||
    !series.available ||
    !series.batches ||
    !series.entropy_float64 ||
    series.batches.length === 0
  ) {
    return unavailable("shannon_entropy_by_batch", title, series?.reason);
  }
  const n = Math.min(series.batches.length, series.entropy_float64.length);
  const points: ChartPoint[] = [];
  for (let i = 0; i < n; i += 1) {
    points.push({ x: series.batches[i], y: series.entropy_float64[i] });
  }
  const annotations: ChartAnnotation[] = [];
  if (typeof series.inactive_end_batch === "number") {
    annotations.push({
      kind: "vertical_line",
      label: "End of inactive batches",
      value: series.inactive_end_batch,
    });
  }
  if (series.source_converged === false || series.unconverged_source === true) {
    annotations.push({ kind: "note", label: "Source not converged (unconverged_source)" });
  } else if (series.source_converged === true) {
    annotations.push({ kind: "note", label: "Source converged" });
  }
  return {
    plotId: "shannon_entropy_by_batch",
    title,
    available: true,
    xLabel: series.x_label ?? "Batch",
    yLabel: series.y_label ?? "Shannon entropy",
    xScale: "linear",
    series: [{ id: "shannon_entropy", label: "Shannon entropy", kind: "line", points }],
    annotations,
  };
}

export interface PowerProfileCharts {
  radial: ChartModel;
  axial: ChartModel;
}

export function formatPowerProfiles(series: PowerProfilesSeries | undefined): PowerProfileCharts {
  const radialTitle = "Radial power profile";
  const axialTitle = "Axial power profile";
  let radial: ChartModel;
  if (series?.available && series.radial && series.radial.r_center_cm.length > 0) {
    const r = series.radial;
    const points: ChartPoint[] = r.r_center_cm.map((x, i) => {
      const point: ChartPoint = { x, y: r.relative_power[i] };
      if (typeof r.relative_std_dev[i] === "number") {
        point.sigmaY = r.relative_std_dev[i];
      }
      return point;
    });
    radial = {
      plotId: "power_profiles",
      title: radialTitle,
      available: true,
      xLabel: "Radius (cm)",
      yLabel: "Relative radial power",
      xScale: "linear",
      series: [{ id: "radial_relative_power", label: "Relative radial power (1 sigma)", kind: "bar", points }],
      annotations: [],
    };
  } else {
    radial = unavailable("power_profiles", radialTitle, series?.reason ?? "radial_power_profile not available");
  }

  let axial: ChartModel;
  const a = series?.axial;
  if (series?.available && a && a.z_centers_cm.length > 0 && a.relative_power) {
    const rel = a.relative_power;
    const sig = a.relative_std_dev;
    const points: ChartPoint[] = a.z_centers_cm.map((x, i) => {
      const point: ChartPoint = { x, y: rel[i] };
      if (sig && typeof sig[i] === "number") {
        point.sigmaY = sig[i];
      }
      return point;
    });
    axial = {
      plotId: "power_profiles",
      title: axialTitle,
      available: true,
      xLabel: "Axial position z (cm)",
      yLabel: "Relative axial power",
      xScale: "linear",
      series: [{ id: "axial_relative_power", label: "Relative axial power (1 sigma)", kind: "line", points }],
      annotations: [],
    };
  } else {
    axial = unavailable("power_profiles", axialTitle, series?.reason ?? "axial_power_profile not available");
  }
  return { radial, axial };
}

export function formatFluxSpectrum(series: FluxSpectrumSeries | undefined): ChartModel {
  const title = "Neutron flux energy spectrum";
  const edges = series?.energy_edges_eV;
  const lethargy = series?.flux_per_unit_lethargy;
  if (!series || !series.available || !edges || !lethargy || lethargy.length === 0) {
    return unavailable("flux_spectrum", title, series?.reason);
  }
  const sigma = series.flux_per_unit_lethargy_std_dev;
  // Step representation: each group contributes its lower and upper edge with the
  // same lethargy flux, so the SVG draws the histogram of E*phi(E).
  const points: ChartPoint[] = [];
  const groups = Math.min(lethargy.length, edges.length - 1);
  for (let g = 0; g < groups; g += 1) {
    const lo = edges[g] > 0 ? edges[g] : edges[g + 1];
    const hi = edges[g + 1];
    const lower: ChartPoint = { x: lo, y: lethargy[g] };
    const upper: ChartPoint = { x: hi, y: lethargy[g] };
    if (sigma && typeof sigma[g] === "number") {
      lower.sigmaY = sigma[g];
      upper.sigmaY = sigma[g];
    }
    points.push(lower, upper);
  }
  const annotations: ChartAnnotation[] = [];
  if (series.group_structure_name) {
    annotations.push({ kind: "note", label: "Group structure: " + series.group_structure_name });
  }
  return {
    plotId: "flux_spectrum",
    title,
    available: points.length > 0,
    xLabel: series.x_label ?? "Neutron energy (eV)",
    yLabel: series.y_label ?? "Lethargy flux E*phi(E) per unit lethargy",
    xScale: "log",
    series: [{ id: "lethargy_flux", label: "E*phi(E) (1 sigma)", kind: "step", points }],
    annotations,
  };
}

export interface ControlWorthCharts {
  integral: ChartModel;
  differential: ChartModel;
}

export function formatControlWorthCurves(series: ControlWorthSeries | undefined): ControlWorthCharts {
  const integralTitle = "Integral control worth";
  const differentialTitle = "Differential control worth";
  if (!series || !series.available || !series.curves || series.curves.length === 0) {
    const reason = series?.reason ?? "control worth curves not available";
    return {
      integral: unavailable("control_worth_curves", integralTitle, reason),
      differential: unavailable("control_worth_curves", differentialTitle, reason),
    };
  }
  const integral: ChartSeries[] = [];
  const differential: ChartSeries[] = [];
  for (const c of series.curves) {
    integral.push({
      id: c.curve_id + "_integral",
      label: c.curve_id + " integral worth",
      kind: "line",
      points: c.integral_worth.points.map((p) => ({ x: p.x, y: p.y, sigmaY: p.sigma_y })),
    });
    differential.push({
      id: c.curve_id + "_differential",
      label: c.curve_id + " differential worth",
      kind: "line",
      points: c.differential_worth.points.map((p) => ({ x: p.x, y: p.y, sigmaY: p.sigma_y })),
    });
  }
  const xLabel = series.curves[0].x_axis.label;
  const annotations: ChartAnnotation[] = [];
  const bar = series.k_range_bar;
  if (bar) {
    annotations.push({
      kind: "note",
      label:
        "k-range bar: " +
        bar.k_low.toFixed(5) +
        " to " +
        bar.k_high.toFixed(5) +
        (bar.criticality_bracketed ? " (k = 1 bracketed)" : " (k = 1 not bracketed)"),
    });
  }
  const sdm = series.shutdown_margin;
  if (sdm) {
    const value = pickNumber(sdm, ["shutdown_margin_dk_over_k"]);
    if (value !== undefined) {
      const sigma = pickNumber(sdm, ["sigma_shutdown_margin_dk_over_k"]);
      annotations.push({
        kind: "note",
        label:
          "N-1 shutdown margin: " +
          value.toFixed(5) +
          " dk/k" +
          (sigma !== undefined ? " (1 sigma " + sigma.toFixed(5) + ")" : ""),
      });
    }
  }
  return {
    integral: {
      plotId: "control_worth_curves",
      title: integralTitle,
      available: true,
      xLabel,
      yLabel: series.curves[0].integral_worth.y_label,
      xScale: "linear",
      series: integral,
      annotations,
    },
    differential: {
      plotId: "control_worth_curves",
      title: differentialTitle,
      available: true,
      xLabel,
      yLabel: series.curves[0].differential_worth.y_label,
      xScale: "linear",
      series: differential,
      annotations: [],
    },
  };
}

function pickNumber(obj: Record<string, unknown>, keys: string[]): number | undefined {
  for (const key of keys) {
    const v = obj[key];
    if (typeof v === "number") {
      return v;
    }
    if (v && typeof v === "object") {
      const inner = (v as Record<string, unknown>).value;
      if (typeof inner === "number") {
        return inner;
      }
    }
  }
  return undefined;
}

/** Format every available series of a plot-data payload into chart models. */
export function formatAllPlots(payload: PlotDataPayload): Record<string, ChartModel> {
  const power = formatPowerProfiles(payload.plots.power_profiles);
  const worth = formatControlWorthCurves(payload.plots.control_worth_curves);
  return {
    keff_by_batch: formatKeffByBatch(payload.plots.keff_by_batch),
    shannon_entropy_by_batch: formatShannonEntropy(payload.plots.shannon_entropy_by_batch),
    radial_power_profile: power.radial,
    axial_power_profile: power.axial,
    flux_spectrum: formatFluxSpectrum(payload.plots.flux_spectrum),
    control_worth_integral: worth.integral,
    control_worth_differential: worth.differential,
  };
}

// ---------------------------------------------------------------------------
// SVG export
// ---------------------------------------------------------------------------

export interface SvgExportOptions {
  width?: number;
  height?: number;
}

const SERIES_STROKES = ["#1f4e79", "#b03a2e", "#1e8449", "#7d3c98", "#b9770e", "#2e4053"];

export function escapeXml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function formatTick(value: number, log: boolean): string {
  if (log) {
    return value.toExponential(0);
  }
  const abs = Math.abs(value);
  if (abs !== 0 && (abs >= 1e5 || abs < 1e-3)) {
    return value.toExponential(2);
  }
  return Number(value.toPrecision(4)).toString();
}

/** Serialize a chart model to standalone SVG markup (export-ready for SVG and PNG). */
export function chartModelToSvg(chart: ChartModel, options: SvgExportOptions = {}): string {
  const width = options.width ?? 800;
  const height = options.height ?? 500;
  const left = 90;
  const right = 30;
  const top = 50;
  const bottom = 80;
  const plotW = width - left - right;
  const plotH = height - top - bottom;

  const parts: string[] = [];
  parts.push(
    '<svg xmlns="http://www.w3.org/2000/svg" width="' +
      width +
      '" height="' +
      height +
      '" viewBox="0 0 ' +
      width +
      " " +
      height +
      '" font-family="sans-serif">',
  );
  parts.push('<rect x="0" y="0" width="' + width + '" height="' + height + '" fill="#ffffff"/>');
  parts.push(
    '<text x="' + width / 2 + '" y="28" text-anchor="middle" font-size="18">' + escapeXml(chart.title) + "</text>",
  );

  if (!chart.available) {
    parts.push(
      '<text x="' +
        width / 2 +
        '" y="' +
        height / 2 +
        '" text-anchor="middle" font-size="14">' +
        escapeXml("Not available: " + (chart.unavailableReason ?? "plot data not available")) +
        "</text>",
    );
    parts.push("</svg>");
    return parts.join("\n");
  }

  const log = chart.xScale === "log";
  const tx = (x: number): number => (log ? Math.log10(x) : x);
  const xs: number[] = [];
  const ys: number[] = [];
  for (const s of chart.series) {
    for (const p of s.points) {
      if (log && !(p.x > 0)) {
        continue;
      }
      xs.push(tx(p.x));
      ys.push(p.y);
      if (typeof p.sigmaY === "number") {
        ys.push(p.y - p.sigmaY, p.y + p.sigmaY);
      }
    }
  }
  let xMin = Math.min(...xs);
  let xMax = Math.max(...xs);
  let yMin = Math.min(...ys);
  let yMax = Math.max(...ys);
  if (!Number.isFinite(xMin) || !Number.isFinite(xMax)) {
    xMin = 0;
    xMax = 1;
  }
  if (!Number.isFinite(yMin) || !Number.isFinite(yMax)) {
    yMin = 0;
    yMax = 1;
  }
  if (xMin === xMax) {
    xMin -= 0.5;
    xMax += 0.5;
  }
  if (yMin === yMax) {
    const pad = Math.abs(yMin) > 0 ? Math.abs(yMin) * 0.05 : 0.5;
    yMin -= pad;
    yMax += pad;
  } else {
    const pad = (yMax - yMin) * 0.05;
    yMin -= pad;
    yMax += pad;
  }
  const sx = (x: number): number => left + ((tx(x) - xMin) / (xMax - xMin)) * plotW;
  const sy = (y: number): number => top + plotH - ((y - yMin) / (yMax - yMin)) * plotH;

  parts.push(
    '<rect x="' + left + '" y="' + top + '" width="' + plotW + '" height="' + plotH + '" fill="none" stroke="#000000"/>',
  );
  const ticks = 5;
  for (let i = 0; i <= ticks; i += 1) {
    const xv = xMin + ((xMax - xMin) * i) / ticks;
    const px = left + (plotW * i) / ticks;
    const label = formatTick(log ? Math.pow(10, xv) : xv, log);
    parts.push('<line x1="' + px + '" y1="' + (top + plotH) + '" x2="' + px + '" y2="' + (top + plotH + 6) + '" stroke="#000000"/>');
    parts.push('<text x="' + px + '" y="' + (top + plotH + 22) + '" text-anchor="middle" font-size="12">' + label + "</text>");
    const yv = yMin + ((yMax - yMin) * i) / ticks;
    const py = top + plotH - (plotH * i) / ticks;
    parts.push('<line x1="' + (left - 6) + '" y1="' + py + '" x2="' + left + '" y2="' + py + '" stroke="#000000"/>');
    parts.push('<text x="' + (left - 10) + '" y="' + (py + 4) + '" text-anchor="end" font-size="12">' + formatTick(yv, false) + "</text>");
  }
  parts.push(
    '<text x="' + (left + plotW / 2) + '" y="' + (height - 30) + '" text-anchor="middle" font-size="14">' + escapeXml(chart.xLabel) + "</text>",
  );
  parts.push(
    '<text transform="translate(24 ' + (top + plotH / 2) + ') rotate(-90)" text-anchor="middle" font-size="14">' + escapeXml(chart.yLabel) + "</text>",
  );

  for (const a of chart.annotations) {
    if (a.kind === "vertical_line" && typeof a.value === "number" && (!log || a.value > 0)) {
      const px = sx(a.value);
      parts.push(
        '<line x1="' + px + '" y1="' + top + '" x2="' + px + '" y2="' + (top + plotH) + '" stroke="#555555" stroke-dasharray="6 4"/>',
      );
      parts.push('<text x="' + (px + 4) + '" y="' + (top + 14) + '" font-size="11">' + escapeXml(a.label) + "</text>");
    }
  }

  chart.series.forEach((s, idx) => {
    const stroke = SERIES_STROKES[idx % SERIES_STROKES.length];
    const pts = s.points.filter((p) => !log || p.x > 0);
    if (s.kind === "bar") {
      // Bars are centered on each point and span the gap to the neighbouring
      // points, clipped to the plot area.
      const baseY = sy(0) <= top + plotH && sy(0) >= top ? sy(0) : top + plotH;
      const px = pts.map((p) => sx(p.x));
      pts.forEach((p, i) => {
        const cx = px[i];
        const gapLeft = i > 0 ? cx - px[i - 1] : Number.POSITIVE_INFINITY;
        const gapRight = i < px.length - 1 ? px[i + 1] - cx : Number.POSITIVE_INFINITY;
        let gap = Math.min(gapLeft, gapRight);
        if (!Number.isFinite(gap)) {
          gap = plotW / Math.max(pts.length, 1);
        }
        const barW = Math.max(2, gap * 0.7);
        let x0 = Math.max(left, cx - barW / 2);
        const x1 = Math.min(left + plotW, cx + barW / 2);
        if (x1 <= x0) {
          x0 = cx;
        }
        const yTop = Math.min(sy(p.y), baseY);
        const h = Math.abs(baseY - sy(p.y));
        parts.push('<rect x="' + x0.toFixed(2) + '" y="' + yTop.toFixed(2) + '" width="' + Math.max(0, x1 - x0).toFixed(2) + '" height="' + h.toFixed(2) + '" fill="' + stroke + '" fill-opacity="0.6"/>');
      });    } else if (pts.length > 0) {
      const d = pts.map((p) => sx(p.x).toFixed(2) + "," + sy(p.y).toFixed(2)).join(" ");
      parts.push('<polyline fill="none" stroke="' + stroke + '" stroke-width="1.8" points="' + d + '"/>');
    }
    for (const p of pts) {
      if (typeof p.sigmaY === "number" && p.sigmaY > 0) {
        const px = sx(p.x);
        parts.push(
          '<line x1="' + px + '" y1="' + sy(p.y - p.sigmaY) + '" x2="' + px + '" y2="' + sy(p.y + p.sigmaY) + '" stroke="' + stroke + '" stroke-width="1"/>',
        );
      }
    }
  });

  let legendY = top + 14;
  chart.series.forEach((s, idx) => {
    const stroke = SERIES_STROKES[idx % SERIES_STROKES.length];
    const lx = left + plotW - 250;
    parts.push('<line x1="' + lx + '" y1="' + legendY + '" x2="' + (lx + 24) + '" y2="' + legendY + '" stroke="' + stroke + '" stroke-width="2"/>');
    parts.push('<text x="' + (lx + 30) + '" y="' + (legendY + 4) + '" font-size="12">' + escapeXml(s.label) + "</text>");
    legendY += 16;
  });
  for (const a of chart.annotations) {
    if (a.kind === "note") {
      parts.push('<text x="' + (left + 8) + '" y="' + legendY + '" font-size="12">' + escapeXml(a.label) + "</text>");
      legendY += 16;
    }
  }

  parts.push("</svg>");
  return parts.join("\n");
}

/** Suggested export file name for a plot of a run. */
export function plotExportFileName(runId: string, chart: ChartModel, extension: "svg" | "png"): string {
  const safeRun = runId.replace(/[^A-Za-z0-9_-]/g, "_");
  const safeTitle = chart.title.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
  return safeRun + "_" + safeTitle + "." + extension;
}

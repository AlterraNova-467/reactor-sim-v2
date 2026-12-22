import { describe, expect, it } from "vitest";
import type { PlotDataPayload } from "../api/runFeedbackClient";
import {
  chartModelToSvg,
  formatAllPlots,
  formatControlWorthCurves,
  formatFluxSpectrum,
  formatKeffByBatch,
  formatPowerProfiles,
  formatShannonEntropy,
  plotExportFileName,
} from "./plotDataFormat";

const payload: PlotDataPayload = {
  run_id: "run-1",
  status: "completed",
  export_formats: ["svg", "png"],
  plots: {
    keff_by_batch: {
      available: true,
      inactive_batches: 20,
      points: [
        { batch: 10, k_generation: 1.0211 },
        { batch: 40, k_generation: 1.0123, keff_mean: 1.0155, keff_std_dev: 0.0009 },
      ],
    },
    shannon_entropy_by_batch: {
      available: true,
      batches: [1, 2, 3, 4],
      entropy_float64: [7.1, 7.5, 7.8, 7.9],
      inactive_end_batch: 2,
      source_converged: true,
    },
    power_profiles: {
      available: true,
      radial: {
        r_center_cm: [25, 75],
        r_inner_cm: [0, 50],
        r_outer_cm: [50, 100],
        mean_bin_power: [12, 8],
        std_dev: [0.1, 0.1],
        relative_power: [1.2, 0.8],
        relative_std_dev: [0.01, 0.01],
      },
      axial: {
        z_centers_cm: [-50, 50],
        relative_power: [0.9, 1.1],
        relative_std_dev: [0.01, 0.01],
      },
    },
    flux_spectrum: {
      available: true,
      group_structure_name: "CASMO-70",
      energy_edges_eV: [0, 0.625, 2.0e7],
      flux_per_unit_lethargy: [0.3, 0.7],
      flux_per_unit_lethargy_std_dev: [0.003, 0.007],
    },
    control_worth_curves: {
      available: true,
      curves: [
        {
          curve_id: "all_banks",
          x_axis: { field: "insertion_fraction", unit: "fraction", label: "Insertion fraction (0 = ARO, 1 = ARI)" },
          integral_worth: {
            y_label: "Integral control worth (dk/k, relative to ARO)",
            points: [
              { x: 0, y: 0, sigma_y: 0 },
              { x: 1, y: -0.12, sigma_y: 0.001 },
            ],
          },
          differential_worth: {
            y_label: "Differential control worth",
            points: [{ x: 0.5, y: -0.12, sigma_y: 0.001 }],
          },
        },
      ],
      k_range_bar: { k_eff_aro: 1.1, k_eff_ari: 0.95, k_low: 0.95, k_high: 1.1, criticality_bracketed: true },
      shutdown_margin: { shutdown_margin_dk_over_k: 0.031, sigma_shutdown_margin_dk_over_k: 0.0004 },
    },
  },
};

describe("plotDataFormat (M3-T23)", () => {
  it("formats k-eff by batch with generation and cumulative series", () => {
    const chart = formatKeffByBatch(payload.plots.keff_by_batch);
    expect(chart.available).toBe(true);
    expect(chart.series.map((s) => s.id)).toEqual(["k_generation", "keff_mean"]);
    expect(chart.series[1].points[0].sigmaY).toBe(0.0009);
    expect(chart.annotations[0].value).toBe(20);
  });

  it("formats Shannon entropy by batch", () => {
    const chart = formatShannonEntropy(payload.plots.shannon_entropy_by_batch);
    expect(chart.series[0].points).toHaveLength(4);
    expect(chart.annotations.some((a) => a.label === "Source converged")).toBe(true);
  });

  it("formats radial and axial power profiles with 1-sigma bars", () => {
    const charts = formatPowerProfiles(payload.plots.power_profiles);
    expect(charts.radial.series[0].kind).toBe("bar");
    expect(charts.radial.series[0].points[0]).toEqual({ x: 25, y: 1.2, sigmaY: 0.01 });
    expect(charts.axial.series[0].points[1].y).toBe(1.1);
  });

  it("formats the flux spectrum as a log-energy lethargy step series", () => {
    const chart = formatFluxSpectrum(payload.plots.flux_spectrum);
    expect(chart.xScale).toBe("log");
    expect(chart.series[0].points).toHaveLength(4);
    expect(chart.series[0].points[0].x).toBe(0.625);
    expect(chart.series[0].points.every((p) => p.x > 0)).toBe(true);
  });

  it("formats control worth curves with k-range bar and N-1 shutdown margin notes", () => {
    const charts = formatControlWorthCurves(payload.plots.control_worth_curves);
    expect(charts.integral.series[0].points[1].y).toBe(-0.12);
    expect(charts.differential.series[0].points).toHaveLength(1);
    const labels = charts.integral.annotations.map((a) => a.label);
    expect(labels.some((l) => l.includes("k-range bar") && l.includes("bracketed"))).toBe(true);
    expect(labels.some((l) => l.includes("N-1 shutdown margin: 0.03100"))).toBe(true);
  });

  it("marks missing series unavailable without inventing data", () => {
    const chart = formatKeffByBatch({ available: false, reason: "no batch_update records" });
    expect(chart.available).toBe(false);
    expect(chart.series).toHaveLength(0);
    const svg = chartModelToSvg(chart);
    expect(svg).toContain("Not available: no batch_update records");
  });

  it("exports every plot type to standalone SVG", () => {
    const charts = formatAllPlots(payload);
    expect(Object.keys(charts)).toHaveLength(7);
    for (const chart of Object.values(charts)) {
      const svg = chartModelToSvg(chart);
      expect(svg.startsWith("<svg xmlns=\"http://www.w3.org/2000/svg\"")).toBe(true);
      expect(svg.endsWith("</svg>")).toBe(true);
      expect(svg.includes("<polyline") || svg.includes("<rect x=")).toBe(true);
      expect(svg).not.toMatch(/NaN/);
    }
    expect(plotExportFileName("run-1", charts.flux_spectrum, "png")).toBe(
      "run-1_neutron_flux_energy_spectrum.png",
    );
  });
});

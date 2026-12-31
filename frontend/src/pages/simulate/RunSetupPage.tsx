import React, { useEffect, useMemo, useState } from "react";
import {
  DesignLibraryError,
  preRunDiskCheck,
  type DiskSpaceCheckResult,
} from "../../api/designLibraryClient";
import {
  PreRunGateError,
  validatePreRunGate,
  type PreRunFinding,
  type PreRunGateClientOptions,
  type PreRunGateReport,
} from "../../api/prerunGateClient";
import type {
  PlotDataPayload,
  RunProgress,
  RunResultPayload,
} from "../../api/runFeedbackClient";
import { Button } from "../../design-system/Button";
import { useRouter } from "../../shell/router";
import { useArchetypeSession } from "../archetype/archetypeSession";
import { highlightCell, useAssemblySession } from "../assembly/assemblySession";
import { buildAssemblyDesignPayload } from "../assembly/designPayload";
import { GatedActionButton } from "../subparts/GatedActionButton";
import { DESIGN_NAME_FALLBACK } from "../subparts/subpartTypes";
import { readDesignName, useSubpartsSession } from "../subparts/subpartsSession";
import "../subparts/subparts.css";
import {
  buildGateRows,
  hardBlockFindings,
  quickFixTarget,
  runBlockedByGate,
  warningFindings,
  type GateCheckRow,
} from "./gateView";
import {
  cancelRun,
  listActiveRunIds,
  pauseRun,
  readRunPlots,
  readRunProgress,
  readRunRecord,
  readRunResult,
  resumeRun,
  startEigenvalueRun,
  startProbe,
  type RunControlClientOptions,
} from "./runControlClient";
import {
  parseCustomRunConfig,
  setActiveRun,
  setCustomBatchesText,
  setCustomInactiveText,
  setCustomParticlesText,
  setCustomSeedText,
  setExecutionMode,
  setNominalDisplayEnabled,
  setNominalDisplayMwtText,
  setPowerLimitMode,
  setQuickEditEnrichmentText,
  setQuickEditInsertionText,
  setReferenceControlState,
  setRunQuality,
  useRunSetupSession,
  type RunQualityId,
} from "./runSetupSession";
import "./runSetup.css";

const RUN_QUALITIES: { id: RunQualityId; label: string }[] = [
  { id: "quick", label: "Quick" },
  { id: "standard", label: "Standard" },
  { id: "high", label: "High" },
  { id: "custom", label: "Custom" },
];

const EMPTY_READOUT = "--";

const PARTICLES_UNAVAILABLE =
  "Particle and batch counts appear after a run starts and the worker records the resolved quality budget.";
const CUSTOM_COUNTS_REQUIRED =
  "Custom quality requires integer particles, inactive batches, and total batches greater than inactive.";
const EXPORT_UNAVAILABLE =
  "Package export from Run Setup is unavailable until a completed run exists. Publish is a separate backend path.";
const APPLY_RERUN_UNAVAILABLE =
  "Apply and re-run is unavailable: quick-edit drafts stay in app memory and the current start path cannot apply them to a full-core run.";
const RUN_BLOCKED = "Run is blocked until the pre-run gate passes.";
const RUN_NEEDS_DESIGN = "Enter a Step 9 lattice before starting a full-core run.";
const RUN_IN_PROGRESS = "An eigenvalue run is already active.";
const PROBE_OFFLINE = "Environment probe is unavailable because the backend is offline.";
const NO_ACTIVE_RUN = "No active run is available to control.";
const TELEMETRY_UNAVAILABLE = "No live run telemetry is available.";
const HEADLINE_UNAVAILABLE =
  "Headline values appear only when a run result payload provides them.";
const PLOT_UNAVAILABLE = "No batch k-eff series is available from the run plot payload.";
const INSERTION_SLIDER_UNAVAILABLE =
  "Enter Insertion / rotation to move the slider. No insertion value is assumed.";

type GateState =
  | { status: "idle" }
  | { status: "pending" }
  | { status: "offline" }
  | { status: "error"; message: string }
  | {
      status: "ready";
      report: PreRunGateReport;
      disk: DiskSpaceCheckResult | null;
    };

export interface RunSetupPageProps {
  gateOptions?: PreRunGateClientOptions;
  runOptions?: RunControlClientOptions;
}

function formatSeconds(value: number | undefined): string {
  if (value === undefined || !Number.isFinite(value)) {
    return EMPTY_READOUT;
  }
  const total = Math.max(0, Math.round(value));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return String(minutes).padStart(2, "0") + ":" + String(seconds).padStart(2, "0");
}

function readoutNumber(value: number | undefined, digits: number): string {
  if (value === undefined || !Number.isFinite(value)) {
    return EMPTY_READOUT;
  }
  return value.toFixed(digits);
}

function cpuPercent(progress: RunProgress | null): number | null {
  const usage = progress?.hardware_usage;
  if (!usage) {
    return null;
  }
  const value = usage.cpu_percent ?? usage.cpu_usage_percent;
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function ramGb(progress: RunProgress | null): number | null {
  const usage = progress?.hardware_usage;
  if (!usage) {
    return null;
  }
  if (typeof usage.memory_rss_mb === "number" && Number.isFinite(usage.memory_rss_mb)) {
    return usage.memory_rss_mb / 1024;
  }
  if (typeof usage.ram_used_mb === "number" && Number.isFinite(usage.ram_used_mb)) {
    return usage.ram_used_mb / 1024;
  }
  return null;
}

function ramPercent(progress: RunProgress | null): number | null {
  const value = progress?.hardware_usage?.memory_percent;
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export const RunSetupPage: React.FC<RunSetupPageProps> = ({
  gateOptions,
  runOptions,
}) => {
  const { navigate } = useRouter();
  const subparts = useSubpartsSession();
  const assembly = useAssemblySession();
  const archetype = useArchetypeSession();
  const setup = useRunSetupSession();
  const [gate, setGate] = useState<GateState>({ status: "idle" });
  const [progress, setProgress] = useState<RunProgress | null>(null);
  const [result, setResult] = useState<RunResultPayload | null>(null);
  const [plots, setPlots] = useState<PlotDataPayload | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [probeRunId, setProbeRunId] = useState<string | null>(null);
  const [probeStatus, setProbeStatus] = useState<string | null>(null);
  const [probeStage, setProbeStage] = useState<string | null>(null);

  const designName = readDesignName().trim() || DESIGN_NAME_FALLBACK;
  const payload = useMemo(
    () => buildAssemblyDesignPayload(subparts.parts, assembly, archetype.selected),
    [subparts.parts, assembly, archetype.selected]
  );
  const payloadKey = payload === null ? "" : JSON.stringify(payload);

  const selectedPart =
    subparts.parts.find((part) => part.id === subparts.selectedId) ??
    subparts.parts[0] ??
    null;

  useEffect(() => {
    if (setup.quickEditEnrichmentText === "" && selectedPart?.enrichmentWtPct) {
      setQuickEditEnrichmentText(selectedPart.enrichmentWtPct);
    }
  }, [selectedPart, setup.quickEditEnrichmentText]);

  useEffect(() => {
    if (!payloadKey) {
      setGate({ status: "idle" });
      return;
    }
    const snapshot = JSON.parse(payloadKey) as Record<string, unknown>;
    let cancelled = false;
    setGate({ status: "pending" });
    void (async () => {
      try {
        const report = await validatePreRunGate(snapshot, gateOptions ?? {});
        let disk: DiskSpaceCheckResult | null = null;
        try {
          disk = await preRunDiskCheck({ preset: setup.runQuality });
        } catch (diskErr: unknown) {
          if (
            diskErr instanceof DesignLibraryError &&
            (diskErr.code === "transport_error" || diskErr.httpStatus === null)
          ) {
            if (!cancelled) {
              setGate({ status: "offline" });
            }
            return;
          }
        }
        if (!cancelled) {
          setGate({ status: "ready", report, disk });
        }
      } catch (err: unknown) {
        if (cancelled) {
          return;
        }
        if (err instanceof PreRunGateError && err.code === "transport_error") {
          setGate({ status: "offline" });
          return;
        }
        if (err instanceof PreRunGateError && err.httpStatus === null) {
          setGate({ status: "offline" });
          return;
        }
        const message = err instanceof Error ? err.message : "Pre-run checks failed.";
        setGate({ status: "error", message });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [payloadKey, gateOptions, setup.runQuality]);

  useEffect(() => {
    let cancelled = false;
    void listActiveRunIds(runOptions ?? {})
      .then(async (ids) => {
        if (cancelled || ids.length === 0 || setup.activeRunId) {
          return;
        }
        const runId = ids[0];
        if (!runId) {
          return;
        }
        try {
          const record = await readRunRecord(runId, runOptions ?? {});
          if (!cancelled) {
            setActiveRun(record.run_id, record.mode);
          }
        } catch {
          if (!cancelled) {
            setActiveRun(runId, null);
          }
        }
      })
      .catch(() => {
        // Active-run listing is IPC-only. Browser preview keeps the in-memory id.
      });
    return () => {
      cancelled = true;
    };
  }, [runOptions, setup.activeRunId]);

  useEffect(() => {
    const runId = setup.activeRunId;
    if (!runId) {
      setProgress(null);
      setResult(null);
      setPlots(null);
      return;
    }
    let cancelled = false;
    const tick = () => {
      void readRunProgress(runId, runOptions ?? {})
        .then((next) => {
          if (!cancelled) {
            setProgress(next);
          }
        })
        .catch(() => {
          if (!cancelled) {
            setProgress(null);
          }
        });
      void readRunResult(runId, runOptions ?? {})
        .then((next) => {
          if (!cancelled) {
            setResult(next);
          }
        })
        .catch(() => {
          if (!cancelled) {
            setResult(null);
          }
        });
      void readRunPlots(runId, runOptions ?? {})
        .then((next) => {
          if (!cancelled) {
            setPlots(next);
          }
        })
        .catch(() => {
          if (!cancelled) {
            setPlots(null);
          }
        });
    };
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [setup.activeRunId, runOptions]);

  useEffect(() => {
    if (!probeRunId) {
      return;
    }
    let cancelled = false;
    const tick = () => {
      void readRunProgress(probeRunId, runOptions ?? {})
        .then((next) => {
          if (!cancelled) {
            setProbeStatus(next.status ?? null);
            setProbeStage(next.current_stage ?? null);
          }
        })
        .catch(() => {
          if (!cancelled) {
            setProbeStatus(null);
            setProbeStage(null);
          }
        });
    };
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [probeRunId, runOptions]);

  const rows: GateCheckRow[] =
    gate.status === "ready" ? buildGateRows(gate.report, gate.disk) : [];
  const warnings = gate.status === "ready" ? warningFindings(gate.report) : [];
  const hardBlocks = gate.status === "ready" ? hardBlockFindings(gate.report) : [];
  const blocked =
    gate.status === "ready" ? runBlockedByGate(gate.report, gate.disk) : true;
  const backendOffline = gate.status === "offline";

  const eigenvalueActive = setup.activeRunMode === "eigenvalue" && Boolean(setup.activeRunId);
  const running = progress?.status === "running";
  const paused = progress?.status === "paused";
  const canPause = eigenvalueActive && running;
  const canResume = eigenvalueActive && paused;
  const canCancel =
    eigenvalueActive &&
    (progress?.status === "running" || progress?.status === "paused" || progress?.status === "queued");
  const customConfig = setup.runQuality === "custom" ? parseCustomRunConfig(setup) : null;
  const customReady = setup.runQuality !== "custom" || customConfig !== null;
  const canRun =
    !backendOffline &&
    gate.status === "ready" &&
    !blocked &&
    payload !== null &&
    customReady &&
    !eigenvalueActive;

  const cpu = cpuPercent(progress);
  const ram = ramGb(progress);
  const ramPct = ramPercent(progress);
  const keffSeries = plots?.plots.keff_by_batch;
  const keffPoints = keffSeries?.available ? keffSeries.points ?? [] : [];
  const insertionValue = Number(setup.quickEditInsertionText);
  const insertionSliderReady =
    setup.quickEditInsertionText.trim() !== "" &&
    Number.isFinite(insertionValue) &&
    insertionValue >= 0 &&
    insertionValue <= 100;

  const liveKeff = progress?.current_k_eff?.value;
  const liveSigma = progress?.current_k_eff?.std_dev;
  const liveEstimator = progress?.current_k_eff?.estimator;
  const finalKeff = result?.k_eff_display?.k_eff;
  const finalSigma = result?.k_eff_display?.sigma_k;
  const runCompleted = progress?.status === "completed" || result?.status === "completed";
  const headlineKeff = runCompleted ? finalKeff : (finalKeff ?? liveKeff);
  const headlineSigma = runCompleted ? finalSigma : (finalSigma ?? liveSigma);
  const liveEstimateLabel = liveEstimator
    ? "Live estimate of " + liveEstimator
    : "Live estimate";

  const maxOperating =
    result?.max_operating_mwt ??
    (typeof result?.mwt_bounds?.max_operating_mwt === "number"
      ? (result.mwt_bounds.max_operating_mwt as number)
      : undefined);
  const netMwe = result?.net_MWe;
  const thermalMargin =
    typeof result?.margins?.thermal_margin_pct === "number"
      ? (result.margins.thermal_margin_pct as number)
      : undefined;

  const onQuickFix = (finding: PreRunFinding) => {
    const target = quickFixTarget(finding);
    if (target.locateCell) {
      highlightCell(target.locateCell);
    }
    navigate(target.path);
  };

  const onRun = () => {
    if (!canRun || payload === null) {
      return;
    }
    setRunError(null);
    const runConfig =
      setup.runQuality === "custom" && customConfig
        ? {
            particles: customConfig.particles,
            inactive: customConfig.inactive,
            batches: customConfig.batches,
            ...(customConfig.seed !== undefined ? { seed: customConfig.seed } : {}),
          }
        : undefined;
    void startEigenvalueRun(
      {
        quality: setup.runQuality,
        input_design: payload,
        run_config: runConfig,
      },
      runOptions ?? {}
    )
      .then((record) => {
        setActiveRun(record.run_id, record.mode || "eigenvalue");
      })
      .catch((err: unknown) => {
        const message = err instanceof Error ? err.message : "Eigenvalue run failed to start.";
        setRunError(message);
      });
  };

  const onCheckEnvironment = () => {
    if (backendOffline) {
      return;
    }
    setRunError(null);
    void startProbe(runOptions ?? {})
      .then((record) => {
        setProbeRunId(record.run_id);
        setProbeStatus(record.status ?? null);
        setProbeStage(null);
      })
      .catch((err: unknown) => {
        const message = err instanceof Error ? err.message : "Environment probe failed.";
        setRunError(message);
      });
  };

  const onPause = () => {
    if (!setup.activeRunId) {
      return;
    }
    void pauseRun(setup.activeRunId, runOptions ?? {}).catch((err: unknown) => {
      setRunError(err instanceof Error ? err.message : "Pause failed.");
    });
  };

  const onResume = () => {
    if (!setup.activeRunId) {
      return;
    }
    void resumeRun(setup.activeRunId, runOptions ?? {}).catch((err: unknown) => {
      setRunError(err instanceof Error ? err.message : "Resume failed.");
    });
  };

  const onCancel = () => {
    if (!setup.activeRunId) {
      return;
    }
    void cancelRun(setup.activeRunId, runOptions ?? {})
      .then(() => {
        setActiveRun(null, null);
      })
      .catch((err: unknown) => {
        setRunError(err instanceof Error ? err.message : "Cancel failed.");
      });
  };

  const progressPct =
    typeof progress?.progress_pct === "number" && Number.isFinite(progress.progress_pct)
      ? progress.progress_pct
      : null;
  const batchLabel =
    progress?.current_batch !== undefined && progress?.total_batches !== undefined
      ? "Batch " + String(progress.current_batch) + "/" + String(progress.total_batches)
      : EMPTY_READOUT;

  return (
    <section
      className="rs-simulate-page"
      data-testid="simulate-setup-page"
      data-built="true"
      data-route-id="simulate-setup"
    >
      <div className="rs-simulate-lead">
        <span className="rs-simulate-lead-mark" aria-hidden="true" />
        <strong>Run Setup</strong>
        <span className="rs-simulate-lead-copy">
          Choose the run settings, check the validation gate, then start and monitor the run here.
        </span>
        <span className="rs-simulate-design" data-testid="simulate-design-name">
          {designName}
        </span>
        <div className="rs-simulate-controls" data-testid="run-control-strip">
          <label className="rs-simulate-quality-label">
            Run Quality
            <select
              value={setup.runQuality}
              onChange={(event) => setRunQuality(event.target.value as RunQualityId)}
              data-testid="run-quality-select"
            >
              {RUN_QUALITIES.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          {canRun ? (
            <Button onClick={onRun} data-testid="run-button">
              Run
            </Button>
          ) : (
            <GatedActionButton
              label="Run"
              title={
                backendOffline
                  ? "Checks unavailable (backend offline)"
                  : payload === null
                    ? RUN_NEEDS_DESIGN
                    : eigenvalueActive
                      ? RUN_IN_PROGRESS
                      : !customReady
                        ? CUSTOM_COUNTS_REQUIRED
                        : RUN_BLOCKED
              }
              testId="run-button"
            />
          )}
          {backendOffline ? (
            <GatedActionButton
              label="Check Environment"
              title={PROBE_OFFLINE}
              testId="check-environment"
            />
          ) : (
            <Button onClick={onCheckEnvironment} data-testid="check-environment">
              Check Environment
            </Button>
          )}
          {canPause ? (
            <Button onClick={onPause} data-testid="pause-button">
              Pause
            </Button>
          ) : (
            <GatedActionButton
              label="Pause"
              title={setup.activeRunId ? "Pause is available while a run is running." : NO_ACTIVE_RUN}
              testId="pause-button"
            />
          )}
          {canResume ? (
            <Button onClick={onResume} data-testid="resume-button">
              Resume
            </Button>
          ) : (
            <GatedActionButton
              label="Resume"
              title={setup.activeRunId ? "Resume is available while a run is paused." : NO_ACTIVE_RUN}
              testId="resume-button"
            />
          )}
          {canCancel ? (
            <Button onClick={onCancel} data-testid="cancel-button">
              Cancel
            </Button>
          ) : (
            <GatedActionButton
              label="Cancel"
              title={setup.activeRunId ? "Cancel is available for an active run." : NO_ACTIVE_RUN}
              testId="cancel-button"
            />
          )}
          <div
            className="rs-simulate-progress"
            data-testid="run-progress-readout"
            title={progressPct === null ? TELEMETRY_UNAVAILABLE : undefined}
          >
            <span className="rs-simulate-progress-track" aria-hidden="true">
              <span
                className="rs-simulate-progress-fill"
                style={{ width: progressPct === null ? "0%" : String(progressPct) + "%" }}
              />
            </span>
            <span className="rs-simulate-progress-pct">
              {progressPct === null ? EMPTY_READOUT : String(Math.round(progressPct)) + "%"}
            </span>
            <span className="rs-simulate-progress-batch">
              {progress?.status ? progress.status + " · " + batchLabel : EMPTY_READOUT}
            </span>
          </div>
          <span className="rs-simulate-probe-readout" data-testid="probe-readout">
            {probeStatus
              ? "Probe " + probeStatus + (probeStage ? " · " + probeStage : "")
              : EMPTY_READOUT}
          </span>
        </div>
      </div>

      {runError ? (
        <p className="rs-simulate-run-error" data-testid="run-error">
          {runError}
        </p>
      ) : null}

      <div className="rs-simulate-body">
        <aside className="rs-simulate-left">
          <header className="rs-simulate-panel-header">
            <span>RUN CONFIGURATION</span>
            <span>Full 3D core</span>
          </header>
          <div className="rs-simulate-panel-body">
            <h3 className="rs-simulate-section" data-testid="run-quality-heading">
              RUN QUALITY
            </h3>
            <div className="rs-simulate-quality-row" role="group" aria-label="Run Quality">
              {RUN_QUALITIES.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={
                    "rs-simulate-quality-btn" +
                    (setup.runQuality === item.id ? " is-selected" : "")
                  }
                  onClick={() => setRunQuality(item.id)}
                  data-testid={"run-quality-" + item.id}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <div className="rs-simulate-kv">
              <span>Particles / batch</span>
              <span title={PARTICLES_UNAVAILABLE} data-testid="particles-readout">
                {EMPTY_READOUT}
              </span>
            </div>
            <div className="rs-simulate-kv">
              <span>Inactive / active batches</span>
              <span title={PARTICLES_UNAVAILABLE} data-testid="batches-readout">
                {EMPTY_READOUT}
              </span>
            </div>
            {setup.runQuality === "custom" ? (
              <div className="rs-simulate-custom-counts" data-testid="custom-run-config">
                <label>
                  Particles / batch
                  <input
                    value={setup.customParticlesText}
                    onChange={(event) => setCustomParticlesText(event.target.value)}
                    data-testid="custom-particles"
                    inputMode="numeric"
                    placeholder={EMPTY_READOUT}
                  />
                </label>
                <label>
                  Inactive batches
                  <input
                    value={setup.customInactiveText}
                    onChange={(event) => setCustomInactiveText(event.target.value)}
                    data-testid="custom-inactive"
                    inputMode="numeric"
                    placeholder={EMPTY_READOUT}
                  />
                </label>
                <label>
                  Total batches
                  <input
                    value={setup.customBatchesText}
                    onChange={(event) => setCustomBatchesText(event.target.value)}
                    data-testid="custom-batches"
                    inputMode="numeric"
                    placeholder={EMPTY_READOUT}
                  />
                </label>
                <label>
                  Seed
                  <input
                    value={setup.customSeedText}
                    onChange={(event) => setCustomSeedText(event.target.value)}
                    data-testid="custom-seed"
                    inputMode="numeric"
                    placeholder={EMPTY_READOUT}
                  />
                </label>
              </div>
            ) : null}

            <h3 className="rs-simulate-section">POWER LIMIT MODE</h3>
            <button
              type="button"
              className={
                "rs-simulate-choice" +
                (setup.powerLimitMode === "max_operating" ? " is-selected" : "")
              }
              onClick={() => setPowerLimitMode("max_operating")}
              data-testid="power-limit-operating"
            >
              <span>Max Operating MWt</span>
              <span>100% rated</span>
            </button>
            <button
              type="button"
              className={
                "rs-simulate-choice" +
                (setup.powerLimitMode === "max_safe" ? " is-selected" : "")
              }
              onClick={() => setPowerLimitMode("max_safe")}
              data-testid="power-limit-safe"
            >
              <span>Max Safe MWt</span>
            </button>
            <label className="rs-simulate-nominal">
              <input
                type="checkbox"
                checked={setup.nominalDisplayEnabled}
                onChange={(event) => setNominalDisplayEnabled(event.target.checked)}
                data-testid="nominal-display-toggle"
              />
              Nominal Display MWt (optional)
            </label>
            <div className="rs-simulate-nominal-row">
              <input
                value={setup.nominalDisplayMwtText}
                onChange={(event) => setNominalDisplayMwtText(event.target.value)}
                disabled={!setup.nominalDisplayEnabled}
                data-testid="nominal-display-input"
                inputMode="decimal"
                placeholder={EMPTY_READOUT}
              />
              <span>MWt</span>
            </div>
            <p className="rs-simulate-muted">
              Display only; capped at Max Operating{" "}
              {maxOperating === undefined ? EMPTY_READOUT : readoutNumber(maxOperating, 1)} MWt
            </p>

            <h3 className="rs-simulate-section">REFERENCE CONTROL STATE</h3>
            <button
              type="button"
              className={
                "rs-simulate-choice" +
                (setup.referenceControlState === "all_out" ? " is-selected" : "")
              }
              onClick={() => setReferenceControlState("all_out")}
              data-testid="control-all-out"
            >
              <span>All control elements out</span>
            </button>
            <button
              type="button"
              className={
                "rs-simulate-choice" +
                (setup.referenceControlState === "nominal_insertion" ? " is-selected" : "")
              }
              onClick={() => setReferenceControlState("nominal_insertion")}
              data-testid="control-nominal"
            >
              <span>Nominal insertion</span>
              <span>Follows device</span>
            </button>

            <h3 className="rs-simulate-section">EXECUTION</h3>
            <div className="rs-simulate-quality-row">
              <button
                type="button"
                className={
                  "rs-simulate-quality-btn" +
                  (setup.executionMode === "local" ? " is-selected" : "")
                }
                onClick={() => setExecutionMode("local")}
                data-testid="execution-local"
              >
                Run Locally
              </button>
              <GatedActionButton
                label="Export Package"
                title={EXPORT_UNAVAILABLE}
                testId="execution-export"
              />
            </div>
            <div className="rs-simulate-kv">
              <span>Scope</span>
              <span>Full plant</span>
            </div>
            <GatedActionButton
              label="Export Package for Later"
              title={EXPORT_UNAVAILABLE}
              testId="export-package"
            />
            <GatedActionButton
              label="Sector Symmetry (1/N) · Post-v2.0"
              title="Sector Symmetry is Post-v2.0. v2.0 runs the full 3D core."
              testId="sector-symmetry-slot"
            />
          </div>
        </aside>

        <div className="rs-simulate-center">
          <section className="rs-simulate-gate" data-testid="prerun-gate">
            <header className="rs-simulate-panel-header">
              <span>PRE-RUN VALIDATION GATE</span>
              <span data-testid="gate-summary">
                {gate.status === "ready" && !blocked
                  ? "Hard-block checks passed"
                  : gate.status === "ready" && blocked
                    ? "Hard-block checks failed"
                    : gate.status === "offline"
                      ? "Checks unavailable (backend offline)"
                      : gate.status === "pending"
                        ? "Running pre-run checks"
                        : "Waiting for a Step 9 lattice"}
              </span>
            </header>
            {gate.status === "offline" ? (
              <p className="rs-simulate-offline" data-testid="checks-offline">
                Checks unavailable (backend offline)
              </p>
            ) : null}
            {gate.status === "error" ? (
              <p className="rs-simulate-offline" data-testid="checks-error">
                {gate.message}
              </p>
            ) : null}
            {gate.status === "idle" ? (
              <p className="rs-simulate-muted" data-testid="checks-idle">
                Enter a Step 9 lattice to run the pre-run gate on the in-memory design.
              </p>
            ) : null}
            {gate.status === "pending" ? (
              <p className="rs-simulate-muted">Running pre-run checks.</p>
            ) : null}
            {gate.status === "ready" ? (
              <table className="rs-simulate-gate-table" data-testid="gate-table">
                <thead>
                  <tr>
                    <th>CHECK</th>
                    <th>RESULT</th>
                    <th>STATUS</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id} data-testid={"gate-row-" + row.id}>
                      <td>{row.check}</td>
                      <td>{row.result}</td>
                      <td>
                        <span className={"rs-simulate-status is-" + row.status}>
                          {row.statusLabel}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
            {warnings.map((finding, index) => (
              <div
                key={finding.rule_id + "-warn-" + index}
                className="rs-simulate-warning"
                data-testid={"gate-warning-" + index}
              >
                {finding.message} — does not block
              </div>
            ))}
            {hardBlocks.map((finding, index) => (
              <div
                key={finding.rule_id + "-block-" + index}
                className="rs-simulate-block"
                data-testid={"gate-block-" + index}
              >
                <div>
                  <strong>{finding.message}</strong>
                  <p>{finding.location || finding.path}</p>
                </div>
                <Button
                  onClick={() => onQuickFix(finding)}
                  data-testid={"quick-fix-" + index}
                >
                  Quick-Fix
                </Button>
                <span className="rs-simulate-status is-hard_block">Run blocked</span>
              </div>
            ))}
            {gate.status === "ready" && gate.disk?.blocked ? (
              <div className="rs-simulate-block" data-testid="gate-block-disk">
                <div>
                  <strong>Disk space is below the required run space.</strong>
                </div>
                <span className="rs-simulate-status is-hard_block">Run blocked</span>
              </div>
            ) : null}
          </section>

          <section className="rs-simulate-telemetry" data-testid="live-telemetry">
            <header className="rs-simulate-panel-header">
              <span>LIVE RUN TELEMETRY</span>
              <span>OpenMC · Local run</span>
            </header>
            <div className="rs-simulate-telemetry-body">
              <div className="rs-simulate-batch-line">
                <span>
                  {progress?.current_batch !== undefined &&
                  progress?.total_batches !== undefined
                    ? "OpenMC Active Batches " +
                      String(progress.current_batch) +
                      "/" +
                      String(progress.total_batches)
                    : "OpenMC Active Batches " + EMPTY_READOUT}
                </span>
                <span>
                  {progressPct === null ? EMPTY_READOUT : String(Math.round(progressPct)) + "%"}
                </span>
              </div>
              <div className="rs-simulate-metrics">
                <div>
                  <span>ELAPSED</span>
                  <strong data-testid="telemetry-elapsed">
                    {formatSeconds(progress?.elapsed_s)}
                  </strong>
                </div>
                <div>
                  <span>ETA</span>
                  <strong data-testid="telemetry-eta">{formatSeconds(progress?.eta_s)}</strong>
                </div>
                <div>
                  <span>LIVE K-EFF</span>
                  <strong data-testid="telemetry-keff" title={liveEstimateLabel}>
                    {liveKeff === undefined
                      ? EMPTY_READOUT
                      : readoutNumber(liveKeff, 4) +
                        (liveSigma === undefined ? "" : " ± " + readoutNumber(liveSigma, 4))}
                  </strong>
                </div>
                <div>
                  <span>STAGE</span>
                  <strong data-testid="telemetry-stage">
                    {progress?.current_stage ?? EMPTY_READOUT}
                  </strong>
                </div>
              </div>
              <div
                className="rs-simulate-plot"
                data-testid="keff-plot"
                title={keffPoints.length === 0 ? PLOT_UNAVAILABLE : undefined}
              >
                {keffPoints.length === 0 ? (
                  <p className="rs-simulate-muted">{PLOT_UNAVAILABLE}</p>
                ) : (
                  <KeffPlot points={keffPoints} />
                )}
              </div>
              <div className="rs-simulate-hw">
                <span>CPU</span>
                <span className="rs-simulate-hw-track" aria-hidden="true">
                  <span
                    className="rs-simulate-hw-fill"
                    style={{ width: cpu === null ? "0%" : String(cpu) + "%" }}
                  />
                </span>
                <span data-testid="telemetry-cpu">
                  {cpu === null ? EMPTY_READOUT : String(Math.round(cpu)) + "%"}
                </span>
                <span>RAM</span>
                <span className="rs-simulate-hw-track" aria-hidden="true">
                  <span
                    className="rs-simulate-hw-fill"
                    style={{
                      width: ramPct === null ? "0%" : String(ramPct) + "%",
                    }}
                  />
                </span>
                <span data-testid="telemetry-ram">
                  {ram === null ? EMPTY_READOUT : ram.toFixed(1) + " GB"}
                </span>
              </div>
            </div>
          </section>
        </div>

        <aside className="rs-simulate-right">
          <section className="rs-simulate-headline" data-testid="headline-readout">
            <header className="rs-simulate-panel-header">
              <span>HEADLINE READOUT</span>
              <span>
                {runCompleted ? "Final" : progress?.status === "running" ? "Live" : EMPTY_READOUT}
              </span>
            </header>
            <div className="rs-simulate-keff-card" title={HEADLINE_UNAVAILABLE}>
              <span>k-eff</span>
              <div className="rs-simulate-keff-value">
                <strong data-testid="headline-keff">
                  {headlineKeff === undefined ? EMPTY_READOUT : readoutNumber(headlineKeff, 4)}
                </strong>
                <span data-testid="headline-sigma">
                  {headlineSigma === undefined ? EMPTY_READOUT : "± " + readoutNumber(headlineSigma, 4)}
                </span>
              </div>
              <span data-testid="headline-keff-label">
                {runCompleted && finalKeff !== undefined
                  ? "Final combined k-effective from result_summary"
                  : liveKeff === undefined
                    ? "Live estimate"
                    : liveEstimateLabel}
              </span>
            </div>
            <div className="rs-simulate-headline-row">
              <span>Max Operating</span>
              <strong data-testid="headline-mwt">
                {maxOperating === undefined ? EMPTY_READOUT : readoutNumber(maxOperating, 1)}
              </strong>
              <span>MWt</span>
            </div>
            <div className="rs-simulate-headline-row">
              <span>Net Output</span>
              <strong data-testid="headline-mwe">
                {netMwe === undefined ? EMPTY_READOUT : readoutNumber(netMwe, 1)}
              </strong>
              <span>MWe</span>
            </div>
            <div className="rs-simulate-headline-row">
              <span>Thermal Margin</span>
              <strong data-testid="headline-margin">
                {thermalMargin === undefined ? EMPTY_READOUT : readoutNumber(thermalMargin, 1)}
              </strong>
              <span>%</span>
            </div>
            <p className="rs-simulate-muted">Margins provisional until converged</p>
          </section>

          <section className="rs-simulate-quick" data-testid="quick-edits">
            <header className="rs-simulate-panel-header">QUICK EDITS</header>
            <div className="rs-simulate-quick-body">
              <div className="rs-simulate-kv">
                <span>Selected</span>
                <strong data-testid="quick-selected">
                  {selectedPart ? selectedPart.name : EMPTY_READOUT}
                </strong>
              </div>
              <label>
                Enrichment
                <span className="rs-simulate-unit-input">
                  <input
                    value={setup.quickEditEnrichmentText}
                    onChange={(event) => setQuickEditEnrichmentText(event.target.value)}
                    data-testid="quick-enrichment"
                    inputMode="decimal"
                    placeholder={EMPTY_READOUT}
                  />
                  <span>wt% U-235</span>
                </span>
              </label>
              <label>
                Insertion / rotation
                <span className="rs-simulate-unit-input">
                  <input
                    value={setup.quickEditInsertionText}
                    onChange={(event) => setQuickEditInsertionText(event.target.value)}
                    data-testid="quick-insertion"
                    inputMode="decimal"
                    placeholder={EMPTY_READOUT}
                  />
                  <span>% inserted</span>
                </span>
              </label>
              <input
                className="rs-simulate-insert-slider"
                type="range"
                min={0}
                max={100}
                step={1}
                value={insertionSliderReady ? insertionValue : 0}
                disabled={!insertionSliderReady}
                title={
                  insertionSliderReady
                    ? "Insertion / rotation"
                    : INSERTION_SLIDER_UNAVAILABLE
                }
                data-testid="quick-insertion-slider"
                onChange={(event) => setQuickEditInsertionText(event.target.value)}
              />
              <div className="rs-simulate-insert-scale">
                <span>Withdrawn</span>
                <span>Fully inserted</span>
              </div>
              <GatedActionButton
                label="Apply & Re-run"
                title={APPLY_RERUN_UNAVAILABLE}
                testId="apply-rerun"
              />
              <p className="rs-simulate-other">Other changes</p>
              <p className="rs-simulate-muted">Edit geometry and materials in</p>
              <div className="rs-simulate-quick-nav">
                <Button onClick={() => navigate("/subparts")} data-testid="quick-subparts">
                  Sub-parts
                </Button>
                <Button onClick={() => navigate("/assembly")} data-testid="quick-assembly">
                  Assembly
                </Button>
              </div>
            </div>
          </section>
        </aside>
      </div>
    </section>
  );
};

const KeffPlot: React.FC<{
  points: { batch: number; k_generation?: number; keff_mean?: number }[];
}> = ({ points }) => {
  const values = points
    .map((point) => point.keff_mean ?? point.k_generation)
    .filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  if (values.length === 0) {
    return <p className="rs-simulate-muted">{PLOT_UNAVAILABLE}</p>;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const width = 640;
  const height = 160;
  const coords = points
    .map((point, index) => {
      const value = point.keff_mean ?? point.k_generation;
      if (typeof value !== "number") {
        return null;
      }
      const x = (index / Math.max(points.length - 1, 1)) * (width - 16) + 8;
      const y = height - 8 - ((value - min) / span) * (height - 16);
      return x.toFixed(1) + "," + y.toFixed(1);
    })
    .filter((item): item is string => item !== null)
    .join(" ");
  return (
    <svg viewBox={"0 0 " + width + " " + height} className="rs-simulate-plot-svg" role="img">
      <polyline fill="none" stroke="#1b4875" strokeWidth="1.5" points={coords} />
    </svg>
  );
};

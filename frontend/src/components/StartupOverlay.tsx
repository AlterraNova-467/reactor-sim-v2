import React from "react";
import type { StartupProgress } from "../backendClient";

export interface StartupOverlayProps {
  startup: StartupProgress;
  slowLaunch?: boolean;
  onRetry: () => void;
  onContinueOffline: () => void;
}

const STAGE_STEPS: { key: StartupProgress["stage"]; label: string }[] = [
  { key: "initializing", label: "Initialize shell" },
  { key: "probing_ipc", label: "Probe Tauri IPC" },
  { key: "probing_http", label: "Verify localhost API" },
  { key: "ready", label: "Load workspace" },
];

export const StartupOverlay: React.FC<StartupOverlayProps> = ({
  startup,
  slowLaunch = false,
  onRetry,
  onContinueOffline,
}) => {
  if (startup.stage === "ready") {
    return null;
  }

  const isDegraded = startup.stage === "degraded";
  const clampedPct = Math.max(0, Math.min(100, startup.progressPct));

  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="startup-overlay"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/95 p-6"
    >
      <div className="w-full max-w-md rounded border border-slate-800 bg-slate-900 p-6 shadow-xl">
        <div className="flex items-baseline justify-between">
          <h1 className="text-sm font-semibold uppercase tracking-wider text-slate-100">
            Reactor Sim v2
          </h1>
          <span className="font-mono text-xs text-slate-400">
            {clampedPct}%
          </span>
        </div>

        <p className="mt-2 text-xs text-slate-300">{startup.message}</p>

        {slowLaunch && !isDegraded ? (
          <p
            data-testid="slow-launch-notice"
            className="mt-1.5 text-[11px] text-sky-300"
          >
            Backend initialization is taking longer than usual. The workspace will load once health checks pass.
          </p>
        ) : null}

        <div
          role="progressbar"
          aria-label="Startup progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={clampedPct}
          className="mt-4 h-1.5 w-full overflow-hidden rounded bg-slate-800"
        >
          <div
            className={
              isDegraded
                ? "h-full bg-amber-500 transition-all duration-200"
                : "h-full bg-sky-500 transition-all duration-200"
            }
            style={{ width: String(clampedPct) + "%" }}
          />
        </div>

        <ol className="mt-3 grid grid-cols-2 gap-1.5 font-mono text-[10px] text-slate-400">
          {STAGE_STEPS.map((step) => {
            const active = startup.stage === step.key;
            return (
              <li
                key={step.key}
                className={active ? "text-sky-300 font-semibold" : "text-slate-500"}
              >
                {active ? "[*]" : "[ ]"} {step.label}
              </li>
            );
          })}
        </ol>

        {startup.error ? (
          <p className="mt-3 font-mono text-xs text-amber-400">
            Detail: {startup.error}
          </p>
        ) : null}

        {isDegraded ? (
          <div className="mt-4 flex items-center gap-2">
            <button
              type="button"
              onClick={onRetry}
              className="rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700"
            >
              Retry connection
            </button>
            <button
              type="button"
              onClick={onContinueOffline}
              className="rounded border border-slate-800 bg-transparent px-3 py-1.5 text-xs font-medium text-slate-400 hover:text-slate-200"
            >
              Open shell without backend
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
};

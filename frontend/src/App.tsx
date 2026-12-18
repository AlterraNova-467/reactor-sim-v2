import React, { useCallback, useEffect, useState } from "react";
import {
  DEFAULT_LOCALHOST_API_BASE,
  probeBackendHealth,
  type StartupProgress,
} from "./backendClient";
import { StartupOverlay } from "./components/StartupOverlay";
import { ViewportHost } from "./components/ViewportHost";

const INITIAL_STARTUP: StartupProgress = {
  stage: "initializing",
  progressPct: 5,
  message: "Preparing application shell",
  health: null,
  error: null,
};

export interface AppProps {
  initialStartup?: StartupProgress;
  autoProbe?: boolean;
}

export const App: React.FC<AppProps> = ({
  initialStartup = INITIAL_STARTUP,
  autoProbe = true,
}) => {
  const [startup, setStartup] = useState<StartupProgress>(initialStartup);
  const [dismissedDegraded, setDismissedDegraded] = useState<boolean>(false);

  const runProbe = useCallback(() => {
    setDismissedDegraded(false);
    void probeBackendHealth((progress) => {
      setStartup(progress);
    });
  }, []);

  useEffect(() => {
    if (!autoProbe) {
      return;
    }
    runProbe();
  }, [autoProbe, runProbe]);

  const workspaceVisible = startup.stage === "ready" || dismissedDegraded;

  return (
    <div className="flex h-screen w-screen flex-col bg-slate-950 text-slate-100">
      {!dismissedDegraded ? (
        <StartupOverlay
          startup={startup}
          onRetry={runProbe}
          onContinueOffline={() => setDismissedDegraded(true)}
        />
      ) : null}

      <header className="flex h-10 shrink-0 items-center justify-between border-b border-slate-800 bg-slate-900 px-4">
        <div className="flex items-center gap-3">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-100">
            Reactor Sim v2
          </span>
          <span className="font-mono text-[11px] text-slate-500">
            {startup.health ? `v${startup.health.version}` : "v0.1.0"}
          </span>
        </div>

        <div className="flex items-center gap-4 font-mono text-[11px]">
          <span className="text-slate-400">
            API: {startup.health?.api_bind ?? DEFAULT_LOCALHOST_API_BASE.replace("http://", "")}
          </span>
          <span
            data-testid="backend-status-badge"
            className={
              startup.stage === "ready"
                ? "text-emerald-400"
                : startup.stage === "degraded"
                  ? "text-amber-400"
                  : "text-sky-400"
            }
          >
            {startup.stage === "ready"
              ? `READY (${startup.health?.transport ?? "unknown"})`
              : startup.stage === "degraded"
                ? "BACKEND OFFLINE"
                : "STARTING"}
          </span>
        </div>
      </header>

      <main className="flex min-h-0 flex-1">
        <aside className="flex w-64 shrink-0 flex-col border-r border-slate-800 bg-slate-900/60 p-3">
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Design Workspace
          </h2>
          <p className="mt-2 text-xs text-slate-500">
            No reactor design loaded. Create or import a validated design JSON document to populate parameters.
          </p>
        </aside>

        <section className="relative min-w-0 flex-1">
          <ViewportHost ready={workspaceVisible} />
        </section>

        <aside className="flex w-72 shrink-0 flex-col border-l border-slate-800 bg-slate-900/60 p-3">
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Run Telemetry
          </h2>
          <p className="mt-2 text-xs text-slate-500">
            No active simulation run. Structured events from events.jsonl will stream here during execution.
          </p>
        </aside>
      </main>
    </div>
  );
};

export default App;

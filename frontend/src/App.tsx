import React, { useCallback, useEffect, useState } from "react";
import {
  DEFAULT_LOCALHOST_API_BASE,
  probeBackendHealth,
  type StartupProgress,
} from "./backendClient";
import { CloseConfirmModal } from "./components/CloseConfirmModal";
import { CrashNotice, type CrashNoticeData } from "./components/CrashNotice";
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
  initialClosePromptRuns?: string[];
  initialSlowLaunch?: boolean;
  initialCrashNotice?: CrashNoticeData | null;
  onConfirmExit?: () => void;
}

export const App: React.FC<AppProps> = ({
  initialStartup = INITIAL_STARTUP,
  autoProbe = true,
  initialClosePromptRuns = [],
  initialSlowLaunch = false,
  initialCrashNotice = null,
  onConfirmExit,
}) => {
  const [startup, setStartup] = useState<StartupProgress>(initialStartup);
  const [dismissedDegraded, setDismissedDegraded] = useState<boolean>(false);
  const [slowLaunch, setSlowLaunch] = useState<boolean>(initialSlowLaunch);
  const [closePromptRuns, setClosePromptRuns] = useState<string[]>(
    initialClosePromptRuns
  );
  const [crashNotice, setCrashNotice] = useState<CrashNoticeData | null>(
    initialCrashNotice
  );

  const runProbe = useCallback(() => {
    setDismissedDegraded(false);
    void probeBackendHealth((progress) => {
      setStartup(progress);
      if (progress.stage === "ready") {
        setSlowLaunch(false);
      }
    });
  }, []);

  useEffect(() => {
    if (!autoProbe) {
      return;
    }
    const timer = window.setTimeout(() => {
      setSlowLaunch(true);
    }, 1500);
    runProbe();
    return () => window.clearTimeout(timer);
  }, [autoProbe, runProbe]);

  useEffect(() => {
    if (
      typeof window === "undefined" ||
      !("__TAURI_INTERNALS__" in window)
    ) {
      return;
    }
    let unlisten: (() => void) | undefined;
    void (async () => {
      try {
        const { listen } = await import("@tauri-apps/api/event");
        unlisten = await listen<{ active_run_ids?: string[] }>(
          "confirm_close_active_run",
          (ev) => {
            const ids = ev.payload?.active_run_ids ?? [];
            if (ids.length > 0) {
              setClosePromptRuns(ids);
            }
          }
        );
      } catch {
        // Running outside Tauri event runtime
      }
    })();
    return () => {
      if (unlisten) {
        unlisten();
      }
    };
  }, []);

  const handleConfirmExit = useCallback(() => {
    if (onConfirmExit) {
      onConfirmExit();
      return;
    }
    void (async () => {
      try {
        const { invoke } = await import("@tauri-apps/api/core");
        await invoke("confirm_close_and_exit");
      } catch {
        setClosePromptRuns([]);
      }
    })();
  }, [onConfirmExit]);

  const workspaceVisible = startup.stage === "ready" || dismissedDegraded;
  const versionLabel = startup.health ? "v" + startup.health.version : "v0.1.0";
  const statusLabel =
    startup.stage === "ready"
      ? "READY (" + (startup.health?.transport ?? "unknown") + ")"
      : startup.stage === "degraded"
        ? "BACKEND OFFLINE"
        : "STARTING";

  return (
    <div className="flex h-screen w-screen flex-col bg-slate-950 text-slate-100">
      {!dismissedDegraded ? (
        <StartupOverlay
          startup={startup}
          slowLaunch={slowLaunch}
          onRetry={runProbe}
          onContinueOffline={() => setDismissedDegraded(true)}
        />
      ) : null}

      <CloseConfirmModal
        activeRunIds={closePromptRuns}
        onConfirmExit={handleConfirmExit}
        onCancelClose={() => setClosePromptRuns([])}
      />

      <header className="flex h-10 shrink-0 items-center justify-between border-b border-slate-800 bg-slate-900 px-4">
        <div className="flex items-center gap-3">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-100">
            Reactor Sim v2
          </span>
          <span className="font-mono text-[11px] text-slate-500">
            {versionLabel}
          </span>
        </div>

        <div className="flex items-center gap-4 font-mono text-[11px]">
          <span className="text-slate-400">
            API:{" "}
            {startup.health?.api_bind ??
              DEFAULT_LOCALHOST_API_BASE.replace("http://", "")}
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
            {statusLabel}
          </span>
        </div>
      </header>

      <CrashNotice
        notice={crashNotice}
        onDismiss={() => setCrashNotice(null)}
      />

      <main className="flex min-h-0 flex-1">
        <aside className="flex w-64 shrink-0 flex-col border-r border-slate-800 bg-slate-900/60 p-3">
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Design Workspace
          </h2>
          <p className="mt-2 text-xs text-slate-500">
            No reactor design loaded. Create or import a validated design JSON
            document to populate parameters.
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
            No active simulation run. Structured events from events.jsonl will
            stream here during execution.
          </p>
        </aside>
      </main>
    </div>
  );
};

export default App;

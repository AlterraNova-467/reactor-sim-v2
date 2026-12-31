import React, { useCallback, useEffect, useState } from "react";
import {
  probeBackendHealth,
  type StartupProgress,
} from "./backendClient";
import { CloseConfirmModal } from "./components/CloseConfirmModal";
import { CrashNotice, type CrashNoticeData } from "./components/CrashNotice";
import { StartupOverlay } from "./components/StartupOverlay";
import { AudioProvider } from "./audio/AudioProvider";
import { AppShell } from "./shell/AppShell";
import { RouterProvider } from "./shell/router";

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
  initialPath?: string;
  forcedWidth?: number;
}

export const App: React.FC<AppProps> = ({
  initialStartup = INITIAL_STARTUP,
  autoProbe = true,
  initialClosePromptRuns = [],
  initialSlowLaunch = false,
  initialCrashNotice = null,
  onConfirmExit,
  initialPath,
  forcedWidth,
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

  return (
    <AudioProvider>
      <RouterProvider initialPath={initialPath}>
        <div className="rs-app-root">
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

          <CrashNotice
            notice={crashNotice}
            onDismiss={() => setCrashNotice(null)}
          />

          <AppShell
            startup={startup}
            workspaceVisible={workspaceVisible}
            forcedWidth={forcedWidth}
          />
        </div>
      </RouterProvider>
    </AudioProvider>
  );
};

export default App;

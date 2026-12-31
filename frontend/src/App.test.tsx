import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { probeBackendHealth, type StartupProgress } from "./backendClient";

describe("Reactor Sim v2 frontend shell", () => {
  it("renders startup overlay before backend is ready and keeps zero placeholder designs", () => {
    const html = renderToStaticMarkup(<App autoProbe={false} />);
    expect(html).toContain("startup-overlay");
    expect(html).toContain("Reactor Sim v2");
    expect(html).toContain("New Design");
    expect(html).toContain("Open Library");
  });

  it("hides startup overlay and displays ready status once backend health succeeds", () => {
    const readyState: StartupProgress = {
      stage: "ready",
      progressPct: 100,
      message: "Backend ready via localhost API",
      health: {
        status: "ok",
        service: "reactor-sim-v2",
        version: "0.1.0",
        api_bind: "127.0.0.1:18420",
        transport: "http-localhost",
      },
      error: null,
    };
    const html = renderToStaticMarkup(
      <App initialStartup={readyState} autoProbe={false} />
    );
    expect(html).not.toContain("startup-overlay");
    expect(html).toContain("READY (http-localhost)");
    expect(html).toContain("127.0.0.1:18420");
  });

  it("renders slow-launch progress bar and notice while backend startup is in progress", () => {
    const slowState: StartupProgress = {
      stage: "probing_http",
      progressPct: 45,
      message: "Probing localhost API",
      health: null,
      error: null,
    };
    const html = renderToStaticMarkup(
      <App initialStartup={slowState} initialSlowLaunch={true} autoProbe={false} />
    );
    expect(html).toContain("startup-overlay");
    expect(html).toContain("slow-launch-notice");
    expect(html).toContain('role="progressbar"');
    expect(html).toContain('aria-valuenow="45"');
  });

  it("renders active-run close confirmation modal when close is requested during active runs", () => {
    const readyState: StartupProgress = {
      stage: "ready",
      progressPct: 100,
      message: "Backend ready",
      health: {
        status: "ok",
        service: "reactor-sim-v2",
        version: "0.1.0",
        api_bind: "127.0.0.1:18420",
        transport: "tauri-ipc",
      },
      error: null,
    };
    const html = renderToStaticMarkup(
      <App
        initialStartup={readyState}
        initialClosePromptRuns={["run-active-42"]}
        autoProbe={false}
      />
    );
    expect(html).toContain("close-confirm-modal");
    expect(html).toContain("run-active-42");
    expect(html).toContain("Terminate runs and exit");
    expect(html).toContain("Keep running");
  });

  it("renders CrashNotice with primary failure reason and expandable diagnostic log details", () => {
    const readyState: StartupProgress = {
      stage: "ready",
      progressPct: 100,
      message: "Backend ready",
      health: {
        status: "ok",
        service: "reactor-sim-v2",
        version: "0.1.0",
        api_bind: "127.0.0.1:18420",
        transport: "tauri-ipc",
      },
      error: null,
    };
    const html = renderToStaticMarkup(
      <App
        initialStartup={readyState}
        initialCrashNotice={{
          runId: "run-crash-99",
          primaryReason: "Worker exited with signal 11",
          restartCount: 2,
          maxRestarts: 2,
          isTerminal: true,
          diagnosticLog: "Traceback: SIGSEGV in transport step",
        }}
        autoProbe={false}
      />
    );
    expect(html).toContain("crash-notice");
    expect(html).toContain("crash-primary-reason");
    expect(html).toContain("Worker exited with signal 11");
    expect(html).toContain("restart limit 2/2 reached");
    expect(html).toContain("crash-diagnostic-details");
    expect(html).toContain("Diagnostic log");
    expect(html).toContain("SIGSEGV in transport step");
  });

  it("probes localhost HTTP health endpoint and reports progress stages", async () => {
    const stages: StartupProgress["stage"][] = [];
    const mockFetch: typeof fetch = async () =>
      new Response(
        JSON.stringify({
          status: "ok",
          service: "reactor-sim-v2",
          version: "0.1.0",
          api_bind: "127.0.0.1:18420",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );

    const finalState = await probeBackendHealth(
      (s) => stages.push(s.stage),
      "http://127.0.0.1:18420",
      mockFetch
    );

    expect(stages).toEqual(["initializing", "probing_http", "ready"]);
    expect(finalState.progressPct).toBe(100);
    expect(finalState.health?.transport).toBe("http-localhost");
  });

  it("transitions to degraded state on backend connection failure", async () => {
    const mockFetch: typeof fetch = async () => {
      throw new Error("ECONNREFUSED");
    };

    const finalState = await probeBackendHealth(
      undefined,
      "http://127.0.0.1:18420",
      mockFetch
    );

    expect(finalState.stage).toBe("degraded");
    expect(finalState.error).toContain("ECONNREFUSED");
  });
});

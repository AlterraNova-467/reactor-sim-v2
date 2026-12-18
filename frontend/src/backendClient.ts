export interface BackendHealth {
  status: string;
  service: string;
  version: string;
  api_bind: string;
  transport: "tauri-ipc" | "http-localhost";
}

export interface StartupProgress {
  stage: "initializing" | "probing_ipc" | "probing_http" | "ready" | "degraded";
  progressPct: number;
  message: string;
  health: BackendHealth | null;
  error: string | null;
}

export const DEFAULT_LOCALHOST_API_BASE = "http://127.0.0.1:18420";

export function isTauriRuntime(): boolean {
  return (
    typeof window !== "undefined" &&
    "__TAURI_INTERNALS__" in (window as unknown as Record<string, unknown>)
  );
}

export async function probeBackendHealth(
  onProgress?: (state: StartupProgress) => void,
  apiBase: string = DEFAULT_LOCALHOST_API_BASE,
  fetchImpl: typeof fetch = fetch
): Promise<StartupProgress> {
  const report = (state: StartupProgress): StartupProgress => {
    onProgress?.(state);
    return state;
  };

  report({
    stage: "initializing",
    progressPct: 15,
    message: "Initializing workspace runtime",
    health: null,
    error: null,
  });

  if (isTauriRuntime()) {
    report({
      stage: "probing_ipc",
      progressPct: 45,
      message: "Checking desktop IPC backend",
      health: null,
      error: null,
    });
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const raw = await invoke<Omit<BackendHealth, "transport">>("health_check");
      const health: BackendHealth = {
        ...raw,
        transport: "tauri-ipc",
      };
      return report({
        stage: "ready",
        progressPct: 100,
        message: "Backend ready via Tauri IPC",
        health,
        error: null,
      });
    } catch {
      // Fall through to localhost HTTP health probe
    }
  }

  report({
    stage: "probing_http",
    progressPct: 70,
    message: `Checking localhost API at ${apiBase}`,
    health: null,
    error: null,
  });

  try {
    const response = await fetchImpl(`${apiBase}/api/v1/health`, {
      method: "GET",
      headers: { Accept: "application/json" },
    });
    if (!response.ok) {
      return report({
        stage: "degraded",
        progressPct: 100,
        message: `Backend returned HTTP ${response.status}`,
        health: null,
        error: `HTTP ${response.status}`,
      });
    }
    const data = (await response.json()) as Omit<BackendHealth, "transport">;
    const health: BackendHealth = {
      ...data,
      transport: "http-localhost",
    };
    return report({
      stage: "ready",
      progressPct: 100,
      message: "Backend ready via localhost API",
      health,
      error: null,
    });
  } catch (err) {
    const reason = err instanceof Error ? err.message : "Connection failed";
    return report({
      stage: "degraded",
      progressPct: 100,
      message: "Backend unavailable; waiting for local server",
      health: null,
      error: reason,
    });
  }
}

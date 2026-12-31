import React from "react";
import { DEFAULT_LOCALHOST_API_BASE } from "../backendClient";
import type { StartupProgress } from "../backendClient";
import { TitleBar } from "./TitleBar";
import { Toolbar } from "./Toolbar";
import { StatusBar } from "./StatusBar";
import { WorkspaceFrame } from "./WorkspaceFrame";
import { layoutForWidth } from "./responsive";
import { SetupRouteView, useRouter } from "./router";
import { useViewportWidth } from "./useViewportWidth";
import { matchRoute } from "./routes";

export interface AppShellProps {
  startup: StartupProgress;
  workspaceVisible: boolean;
  forcedWidth?: number;
}

export const AppShell: React.FC<AppShellProps> = ({
  startup,
  workspaceVisible,
  forcedWidth,
}) => {
  const { path, route, error } = useRouter();
  const width = useViewportWidth(forcedWidth);
  const layout = layoutForWidth(width);
  const active = route ?? matchRoute("/start");
  const versionLabel = startup.health ? "v" + startup.health.version : "v0.1.0";
  const statusLabel =
    startup.stage === "ready"
      ? "READY (" + (startup.health?.transport ?? "unknown") + ")"
      : startup.stage === "degraded"
        ? "BACKEND OFFLINE"
        : "STARTING";
  const apiBind =
    startup.health?.api_bind ??
    DEFAULT_LOCALHOST_API_BASE.replace("http://", "");

  return (
    <div
      className="rs-shell"
      data-testid="app-shell"
      data-layout-width={String(width)}
      data-compact={layout.compact ? "true" : "false"}
      data-rail={layout.rail ? "true" : "false"}
      data-drawer={layout.collapseHeadlineDrawer ? "true" : "false"}
    >
      <TitleBar
        stepLabel={
          active ? "Step " + active.step + " / " + active.title : "Start Menu"
        }
        designName={null}
        versionLabel={versionLabel}
        backendStatus={statusLabel}
        apiBind={apiBind}
      />
      <Toolbar layout={layout} />
      {error ? (
        <div className="rs-route-error" role="alert" data-testid="route-error">
          {error}
        </div>
      ) : null}
      <main className="rs-shell-main">
        {active && active.chrome === "workspace" ? (
          <WorkspaceFrame
            route={active}
            layout={layout}
            viewportReady={workspaceVisible}
          />
        ) : active?.id === "start" ? (
          <div className="rs-setup-host rs-start-host">
            <SetupRouteView route={active} versionLabel={versionLabel} />
          </div>
        ) : (
          <div className="rs-setup-host">
            <div className="rs-setup-slab rs-p4">
              {active ? <SetupRouteView route={active} /> : null}
            </div>
          </div>
        )}
      </main>
      <StatusBar />
      <span className="rs-visually-hidden" data-route-path={path}>
        {path}
      </span>
    </div>
  );
};

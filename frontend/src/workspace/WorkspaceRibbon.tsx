import React from "react";
import { Button } from "../design-system/Button";
import { useRouter } from "../shell/router";
import "./workspace.css";

const WORKSPACE_MODES = [
  { id: "subparts", path: "/subparts", label: "Sub-parts" },
  { id: "assembly", path: "/assembly", label: "Assembly" },
  { id: "simulate", path: "/simulate/setup", label: "Simulate" },
] as const;

const SIMULATE_SUBTABS = [
  { id: "simulate-setup", path: "/simulate/setup", label: "Run Setup" },
  { id: "simulate-results", path: "/simulate/results", label: "Results" },
  { id: "simulate-trade", path: "/simulate/trade", label: "Trade Studies" },
  { id: "results-3d", path: "/results-3d", label: "3D Results" },
] as const;

function simulateActive(path: string): boolean {
  return path.startsWith("/simulate") || path === "/results-3d";
}

export const WorkspaceRibbon: React.FC = () => {
  const { path, pendingNavId, pendingPath, navigate } = useRouter();
  const showSimulateTabs = simulateActive(path);

  return (
    <div className="rs-workspace-ribbon" data-testid="workspace-ribbon">
      <div className="rs-workspace-ribbon-modes" role="tablist" aria-label="Workspace modes">
        {WORKSPACE_MODES.map((item) => {
          const active =
            item.id === "simulate" ? simulateActive(path) : path === item.path;
          const pending = pendingNavId === item.id;
          return (
            <Button
              key={item.id}
              latched={pending || (active && !pendingPath)}
              onClick={() => navigate(item.path, item.id)}
              data-nav-id={item.id}
              data-testid={"workspace-mode-" + item.id}
            >
              {item.label}
            </Button>
          );
        })}
      </div>
      {showSimulateTabs ? (
        <div
          className="rs-workspace-ribbon-subtabs"
          role="tablist"
          aria-label="Simulate tabs"
          data-testid="simulate-subtabs"
        >
          {SIMULATE_SUBTABS.map((item) => {
            const active = path === item.path;
            return (
              <Button
                key={item.id}
                latched={active}
                onClick={() => navigate(item.path, item.id)}
                data-testid={"simulate-subtab-" + item.id}
              >
                {item.label}
              </Button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
};

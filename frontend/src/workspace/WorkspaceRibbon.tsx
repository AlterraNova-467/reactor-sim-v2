import React from "react";
import { Button } from "../design-system/Button";
import { useRouter } from "../shell/router";
import "./workspace.css";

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
  const { path, navigate } = useRouter();
  if (!simulateActive(path)) {
    return null;
  }

  return (
    <div className="rs-workspace-ribbon" data-testid="workspace-ribbon">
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
    </div>
  );
};

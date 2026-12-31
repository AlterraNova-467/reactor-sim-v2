import React, { useEffect, useState } from "react";
import { Button } from "../design-system/Button";
import { ViewportHost } from "../components/ViewportHost";
import type { LayoutState } from "./responsive";
import type { AppRoute } from "./routes";
import { WorkspaceRibbon } from "../workspace/WorkspaceRibbon";
import { WorkspaceRouteView } from "./router";

export interface WorkspaceFrameProps {
  route: AppRoute;
  layout: LayoutState;
  viewportReady: boolean;
}

export const WorkspaceFrame: React.FC<WorkspaceFrameProps> = ({
  route,
  layout,
  viewportReady,
}) => {
  const [leftOpen, setLeftOpen] = useState(false);
  const [rightOpen, setRightOpen] = useState(false);

  useEffect(() => {
    if (!layout.rail) {
      setLeftOpen(false);
    }
    if (!layout.collapseHeadlineDrawer && !layout.rail) {
      setRightOpen(false);
    }
  }, [layout.rail, layout.collapseHeadlineDrawer]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setLeftOpen(false);
        setRightOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const subpartsHost = route.id === "subparts";
  const assemblyHost = route.id === "assembly";
  const simulateHost = route.id === "simulate-setup";
  const pageHost = subpartsHost || assemblyHost || simulateHost;
  const showRightDock = !pageHost && !layout.collapseHeadlineDrawer && !layout.rail;
  const showLeftDock = !pageHost && !layout.rail;
  const leftTreeLabel =
    route.id === "pfd"
      ? "Plant Tree"
      : route.id === "subparts"
        ? "Sub-parts Tree"
        : "Assembly Tree";

  return (
    <div
      className="rs-workspace"
      data-testid="workspace-frame"
      data-rail={layout.rail ? "true" : "false"}
      data-compact={layout.compact ? "true" : "false"}
      data-right-drawer={layout.collapseHeadlineDrawer ? "true" : "false"}
      data-subparts-host={subpartsHost ? "true" : "false"}
      data-assembly-host={assemblyHost ? "true" : "false"}
      data-simulate-host={simulateHost ? "true" : "false"}
      style={{
        padding: pageHost ? 0 : layout.panelPaddingPx,
        gap: pageHost ? 0 : layout.panelGapPx,
        flexDirection: "column",
      }}
    >
      <WorkspaceRibbon />
      <div className="rs-workspace-body">
      {layout.rail && !pageHost ? (
        <nav
          className="rs-rail"
          data-testid="left-rail"
          aria-label="Collapsed docks"
        >
          <button
            type="button"
            className="rs-rail-button"
            aria-expanded={leftOpen}
            onClick={() => {
              setRightOpen(false);
              setLeftOpen((open) => !open);
            }}
          >
            Tree
          </button>
          <button
            type="button"
            className="rs-rail-button"
            aria-expanded={leftOpen}
            onClick={() => {
              setRightOpen(false);
              setLeftOpen((open) => !open);
            }}
          >
            Toolbox
          </button>
        </nav>
      ) : null}

      {showLeftDock ? (
        <aside
          className="rs-dock rs-dock-left rs-p4"
          data-testid="left-dock"
          style={{ width: layout.leftDockPx }}
        >
          <h2 className="rs-dock-title">{leftTreeLabel}</h2>
          <p className="rs-dock-empty">No reactor design loaded.</p>
        </aside>
      ) : null}

      {layout.rail && leftOpen && !pageHost ? (
        <aside
          className="rs-slideover rs-slideover-left rs-p4"
          data-testid="left-slideover"
          style={{ width: layout.leftSlideOverPx }}
        >
          <div className="rs-drawer-header">
            <h2 className="rs-dock-title">{leftTreeLabel}</h2>
            <Button onClick={() => setLeftOpen(false)}>Close</Button>
          </div>
          <p className="rs-dock-empty">No reactor design loaded.</p>
        </aside>
      ) : null}

      <section className="rs-workspace-center">
        <WorkspaceRouteView route={route} />
        {route.id === "results-3d" ? (
          <div className="rs-viewport-slot" data-testid="viewport-slot">
            <ViewportHost ready={viewportReady} />
          </div>
        ) : null}
        {layout.splitToggle && !pageHost ? (
          <div className="rs-view-toggle" data-testid="view-toggle">
            <span>3D</span>
            <span>2D</span>
            <span>Split</span>
          </div>
        ) : null}
      </section>

      {showRightDock ? (
        <aside
          className="rs-dock rs-dock-right rs-p4"
          data-testid="right-inspector"
          style={{ width: layout.rightInspectorPx }}
        >
          <h2 className="rs-dock-title">Inspector</h2>
          <p className="rs-dock-empty">No selection.</p>
        </aside>
      ) : !pageHost ? (
        <div className="rs-right-drawer-host">
          <Button
            latched={rightOpen}
            onClick={() => {
              setLeftOpen(false);
              setRightOpen((open) => !open);
            }}
            data-testid="inspector-toggle"
          >
            Inspector
          </Button>
        </div>
      ) : null}

      {(layout.collapseHeadlineDrawer || layout.rail) && rightOpen && !pageHost ? (
        <aside
          className="rs-slideover rs-slideover-right rs-p4"
          data-testid="right-drawer"
          style={{ width: layout.rightDrawerPx }}
        >
          <div className="rs-drawer-header">
            <h2 className="rs-dock-title">Inspector</h2>
            <Button onClick={() => setRightOpen(false)}>Close</Button>
          </div>
          <p className="rs-dock-empty">No selection.</p>
        </aside>
      ) : null}

      {(leftOpen || rightOpen) && !pageHost && (layout.rail || layout.collapseHeadlineDrawer) ? (
        <button
          type="button"
          className="rs-drawer-scrim"
          aria-label="Close overlay"
          onClick={() => {
            setLeftOpen(false);
            setRightOpen(false);
          }}
        />
      ) : null}
      </div>
    </div>
  );
};

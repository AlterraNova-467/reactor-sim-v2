import React from "react";
import { Button } from "../../design-system/Button";
import { useRouter } from "../../shell/router";
import {
  HEAT_REJECTION,
  HX_STAGES,
  POWER_CYCLES,
  THERMAL_STORAGE_LABEL,
  footerSummary,
  previewHeaderSummary,
} from "./cycleCatalog";
import {
  setHeatRejection,
  setHxStage,
  setPowerCycle,
  useCycleSession,
} from "./cycleSession";
import {
  ContinueArrowIcon,
  CycleDiagramIcon,
  FooterInfoIcon,
  HeatRejectionIcon,
} from "./CycleIcons";
import { PlantPreview } from "./PlantPreview";
import "./cycle.css";

export const CyclePage: React.FC = () => {
  const { navigate, pendingNavId } = useRouter();
  const session = useCycleSession();

  return (
    <section
      className="rs-cycle-page"
      data-testid="cycle-page"
      data-built="true"
      data-route-id="cycle"
    >
      <div className="rs-cycle-body">
        <div className="rs-well rs-cycle-config" data-testid="cycle-config-panel">
          <div className="rs-cycle-panel">
            <header className="rs-cycle-panel-header">
              <h2 className="rs-cycle-panel-title">
                <span className="rs-cycle-accent" aria-hidden="true" />
                CYCLE CONFIGURATION
              </h2>
              <span className="rs-cycle-panel-meta">Engineering setup</span>
            </header>

            <div className="rs-cycle-group" data-testid="power-cycle-group">
              <div className="rs-cycle-group-label">
                <span className="rs-cycle-group-bar" aria-hidden="true" />
                POWER CYCLE
                <span className="rs-cycle-group-rule" aria-hidden="true" />
              </div>
              {POWER_CYCLES.map((cycle) => {
                const selected = session.cycle === cycle.id;
                return (
                  <button
                    key={cycle.id}
                    type="button"
                    className={"rs-cycle-choice" + (selected ? " is-selected" : "")}
                    data-testid={"cycle-" + cycle.id}
                    data-available="true"
                    aria-pressed={selected}
                    onClick={() => setPowerCycle(cycle.id)}
                  >
                    <span className="rs-cycle-choice-icon">
                      <CycleDiagramIcon cycle={cycle.id} />
                    </span>
                    <span className="rs-cycle-choice-label">{cycle.label}</span>
                    <span className="rs-cycle-choice-fluids">{cycle.fluids}</span>
                  </button>
                );
              })}
            </div>

            <div className="rs-cycle-group rs-cycle-group-row" data-testid="hx-stages-group">
              <div className="rs-cycle-group-label">
                <span className="rs-cycle-group-bar" aria-hidden="true" />
                HX STAGES
                <span className="rs-cycle-group-rule" aria-hidden="true" />
              </div>
              <div className="rs-cycle-hx-row">
                {HX_STAGES.map((stage) => {
                  const selected = session.hx === stage.id;
                  return (
                    <button
                      key={stage.id}
                      type="button"
                      className={
                        "rs-cycle-seg" +
                        (selected ? " is-selected" : "") +
                        " rs-cycle-hx-" +
                        String(stage.id)
                      }
                      data-testid={"hx-" + String(stage.id)}
                      aria-pressed={selected}
                      onClick={() => setHxStage(stage.id)}
                    >
                      {stage.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div
              className="rs-cycle-group rs-cycle-storage"
              data-testid="thermal-storage-row"
              aria-disabled="true"
            >
              <div className="rs-cycle-group-label is-future">
                <span className="rs-cycle-group-bar is-future" aria-hidden="true" />
                THERMAL STORAGE
                <span className="rs-cycle-group-rule" aria-hidden="true" />
              </div>
              <div className="rs-cycle-storage-body">
                <span>{THERMAL_STORAGE_LABEL}</span>
                <span className="rs-cycle-post-tag">Post-v2.0</span>
              </div>
            </div>

            <div className="rs-cycle-group rs-cycle-group-row" data-testid="heat-rejection-group">
              <div className="rs-cycle-group-label">
                <span className="rs-cycle-group-bar" aria-hidden="true" />
                HEAT REJECTION
                <span className="rs-cycle-group-rule" aria-hidden="true" />
              </div>
              <div className="rs-cycle-heat-row">
                {HEAT_REJECTION.map((heat) => {
                  const selected = session.heatRejection === heat.id;
                  return (
                    <button
                      key={heat.id}
                      type="button"
                      className={"rs-cycle-heat" + (selected ? " is-selected" : "")}
                      data-testid={"heat-" + heat.id}
                      aria-pressed={selected}
                      onClick={() => setHeatRejection(heat.id)}
                    >
                      <HeatRejectionIcon heat={heat.id} />
                      <span>{heat.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </div>

        <div className="rs-well rs-cycle-preview" data-testid="cycle-preview-panel">
          <div className="rs-cycle-panel">
            <header className="rs-cycle-panel-header">
              <h2 className="rs-cycle-panel-title">
                <span className="rs-cycle-accent" aria-hidden="true" />
                GENERALIZED PLANT LOOP PREVIEW
              </h2>
              <span className="rs-cycle-panel-meta" data-testid="preview-header-summary">
                {previewHeaderSummary(session.cycle, session.hx)}
              </span>
            </header>
            <div className="rs-cycle-preview-canvas">
              <PlantPreview
                cycle={session.cycle}
                hx={session.hx}
                heatRejection={session.heatRejection}
              />
            </div>
          </div>
        </div>
      </div>

      <footer className="rs-cycle-footer">
        <p className="rs-cycle-footer-note">
          <FooterInfoIcon />
          Working fluid, pressures, and sizing are configured in Plant PFD.
        </p>
        <div className="rs-cycle-footer-actions">
          <div className="rs-cycle-summary" data-testid="cycle-footer-summary">
            {footerSummary(session.cycle, session.hx)}
          </div>
          <Button
            className="rs-cycle-continue"
            latched={pendingNavId === "cycle-continue"}
            data-testid="cycle-continue"
            onClick={() => navigate("/library", "cycle-continue")}
          >
            Continue
            <ContinueArrowIcon />
          </Button>
        </div>
      </footer>
    </section>
  );
};

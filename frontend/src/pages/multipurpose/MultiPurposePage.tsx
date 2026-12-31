import React, { useState } from "react";
import { Button } from "../../design-system/Button";
import { PadlockIcon } from "../../design-system/PadlockIcon";
import { useRouter } from "../../shell/router";
import {
  canContinueMultiPurpose,
  multiPurposeGateReason,
  setPrimary,
  toggleSecondary,
  useSetupSession,
  type ActivePurposeId,
} from "../../state/setupSession";
import { MULTI_PURPOSE_ROWS } from "../purpose/purposeCatalog";
import { PurposeIcon } from "../purpose/PurposeIcon";
import { SpaceMissionModal } from "../purpose/SpaceMissionModal";
import "../purpose/purpose.css";
import "./multipurpose.css";

function isActivePurpose(id: string): id is ActivePurposeId {
  return id === "power_plant" || id === "transmutation";
}

export const MultiPurposePage: React.FC = () => {
  const { navigate, pendingNavId } = useRouter();
  const session = useSetupSession();
  const [spaceModalOpen, setSpaceModalOpen] = useState(false);
  const gated = !canContinueMultiPurpose(session);
  const gateReason = multiPurposeGateReason(session);

  return (
    <section
      className="rs-multipurpose-page"
      data-testid="multipurpose-page"
      data-built="true"
      data-route-id="multipurpose"
    >
      <div className="rs-multipurpose-wells">
        <div className="rs-well rs-multipurpose-well" data-testid="primary-well">
          <div className="rs-multipurpose-well-header">
            <h2 className="rs-multipurpose-well-title">
              <span className="rs-multipurpose-accent" aria-hidden="true" />
              PRIMARY
            </h2>
            <span className="rs-multipurpose-well-hint">Choose one</span>
          </div>
          {MULTI_PURPOSE_ROWS.map((purpose) => {
            const future = !purpose.availableInV2;
            const selected = session.primary === purpose.id;
            return (
              <button
                key={"primary-" + purpose.id}
                type="button"
                className={
                  "rs-purpose-row" +
                  (future ? " is-future" : "") +
                  (selected ? " is-primary" : "")
                }
                data-testid={"primary-row-" + purpose.id}
                data-available={purpose.availableInV2 ? "true" : "false"}
                aria-disabled={future ? true : undefined}
                aria-pressed={selected}
                onClick={() => {
                  if (purpose.id === "space_based") {
                    setSpaceModalOpen(true);
                    return;
                  }
                  if (future || !isActivePurpose(purpose.id)) {
                    return;
                  }
                  setPrimary(purpose.id);
                }}
              >
                <PurposeIcon svg={purpose.iconSvg} title={purpose.label} />
                <span className="rs-purpose-row-divider" aria-hidden="true" />
                <span className="rs-purpose-row-copy">
                  <span className="rs-purpose-row-label">{purpose.label}</span>
                  <span className="rs-purpose-row-desc">{purpose.description}</span>
                </span>
                <span className="rs-purpose-row-meta">
                  {future ? "Post-v2.0" : selected ? "Primary" : null}
                  <input
                    type="radio"
                    name="primary-purpose"
                    checked={selected}
                    readOnly
                    tabIndex={-1}
                    aria-hidden="true"
                  />
                </span>
              </button>
            );
          })}
        </div>

        <div className="rs-multipurpose-arrow" aria-hidden="true">
          &gt;
        </div>

        <div
          className="rs-well rs-multipurpose-well"
          data-testid="secondary-well"
        >
          <div className="rs-multipurpose-well-header">
            <h2 className="rs-multipurpose-well-title">
              <span className="rs-multipurpose-accent is-secondary" aria-hidden="true" />
              SECONDARY
            </h2>
            <span className="rs-multipurpose-well-hint">Choose at least one</span>
          </div>
          {MULTI_PURPOSE_ROWS.map((purpose) => {
            const future = !purpose.availableInV2;
            const lockedAsPrimary = session.primary === purpose.id;
            const selected = session.secondaries.includes(
              purpose.id as ActivePurposeId
            );
            const unavailable = future || lockedAsPrimary;
            return (
              <button
                key={"secondary-" + purpose.id}
                type="button"
                className={
                  "rs-purpose-row" +
                  (future ? " is-future" : "") +
                  (lockedAsPrimary ? " is-locked" : "") +
                  (selected ? " is-secondary" : "")
                }
                data-testid={"secondary-row-" + purpose.id}
                data-available={purpose.availableInV2 ? "true" : "false"}
                aria-disabled={unavailable ? true : undefined}
                aria-pressed={selected}
                onClick={() => {
                  if (purpose.id === "space_based") {
                    setSpaceModalOpen(true);
                    return;
                  }
                  if (unavailable || !isActivePurpose(purpose.id)) {
                    return;
                  }
                  toggleSecondary(purpose.id);
                }}
              >
                <PurposeIcon svg={purpose.iconSvg} title={purpose.label} />
                <span className="rs-purpose-row-divider" aria-hidden="true" />
                <span className="rs-purpose-row-copy">
                  <span className="rs-purpose-row-label">{purpose.label}</span>
                  <span className="rs-purpose-row-desc">{purpose.description}</span>
                </span>
                <span className="rs-purpose-row-meta">
                  {future
                    ? "Post-v2.0"
                    : lockedAsPrimary
                      ? "Selected as Primary"
                      : selected
                        ? "Secondary"
                        : null}
                  {lockedAsPrimary ? (
                    <PadlockIcon />
                  ) : (
                    <input
                      type="checkbox"
                      checked={selected}
                      readOnly
                      tabIndex={-1}
                      aria-hidden="true"
                      disabled={future}
                    />
                  )}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <footer className="rs-multipurpose-footer">
        <p className="rs-multipurpose-note" data-testid="multipurpose-gate-reason">
          <span className="rs-multipurpose-note-icon" aria-hidden="true" />
          {gateReason ?? "Primary purpose wins goal conflicts"}
        </p>
        <Button
          className="rs-multipurpose-continue"
          gated={gated}
          gatedReason={gateReason ?? undefined}
          latched={pendingNavId === "multipurpose-continue"}
          data-testid="multipurpose-continue"
          onClick={() => navigate("/cycle", "multipurpose-continue")}
        >
          Continue →
        </Button>
      </footer>

      <SpaceMissionModal
        open={spaceModalOpen}
        onCancel={() => setSpaceModalOpen(false)}
      />
    </section>
  );
};

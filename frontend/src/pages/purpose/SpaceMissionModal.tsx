import React, { useMemo, useState } from "react";
import { Button } from "../../design-system/Button";
import { SPACE_MISSION_ROLES } from "./purposeCatalog";
import { PurposeIcon } from "./PurposeIcon";
import { purposeById } from "./purposeCatalog";
import type { SpaceMissionRoleId } from "../../state/setupSession";

export interface SpaceMissionModalProps {
  open: boolean;
  disabledRoleIds?: SpaceMissionRoleId[];
  onCancel: () => void;
}

export const SpaceMissionModal: React.FC<SpaceMissionModalProps> = ({
  open,
  disabledRoleIds = [],
  onCancel,
}) => {
  const [selected, setSelected] = useState<SpaceMissionRoleId[]>([]);
  const spaceIcon = purposeById("space_based").iconSvg;

  const confirmReason = useMemo(() => {
    if (selected.length < 1) {
      return "Choose at least one space mission role before continuing.";
    }
    return "Space-based is Post-v2.0 and cannot be selected in v2.0.";
  }, [selected.length]);

  if (!open) {
    return null;
  }

  const toggle = (id: SpaceMissionRoleId) => {
    if (disabledRoleIds.includes(id)) {
      return;
    }
    setSelected((current) =>
      current.includes(id)
        ? current.filter((item) => item !== id)
        : [...current, id]
    );
  };

  return (
    <div className="rs-modal-scrim" data-testid="space-mission-modal">
      <div
        className="rs-modal rs-p4"
        role="dialog"
        aria-modal="true"
        aria-labelledby="space-mission-title"
      >
        <header className="rs-modal-header">
          <div className="rs-modal-title">
            <PurposeIcon svg={spaceIcon} title="Space-based" />
            <h2 id="space-mission-title">Space-based — Select Mission Type</h2>
          </div>
          <button
            type="button"
            className="rs-modal-close"
            aria-label="Close"
            onClick={onCancel}
          >
            ×
          </button>
        </header>
        <p className="rs-modal-lead">
          Choose at least one space mission role before continuing.
        </p>
        <div className="rs-well rs-modal-well">
          {SPACE_MISSION_ROLES.map((role) => {
            const checked = selected.includes(role.id);
            const disabled = disabledRoleIds.includes(role.id);
            return (
              <label
                key={role.id}
                className={
                  "rs-mission-row" +
                  (checked ? " is-selected" : "") +
                  (disabled ? " is-disabled" : "")
                }
              >
                <PurposeIcon svg={spaceIcon} title={role.label} />
                <span className="rs-mission-copy">
                  <span className="rs-mission-label">{role.label}</span>
                  <span className="rs-mission-desc">{role.description}</span>
                </span>
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={disabled}
                  onChange={() => toggle(role.id)}
                  aria-label={role.label}
                />
              </label>
            );
          })}
        </div>
        <p className="rs-modal-note">
          Selecting multiple roles opens Primary / Secondary priority next.
        </p>
        <footer className="rs-modal-footer">
          <Button onClick={onCancel}>× Cancel</Button>
          <Button gated gatedReason={confirmReason}>
            Confirm →
          </Button>
        </footer>
      </div>
    </div>
  );
};

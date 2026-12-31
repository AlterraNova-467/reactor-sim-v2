import React, { useState } from "react";
import { useRouter } from "../../shell/router";
import { setPurpose } from "../../state/setupSession";
import { PURPOSE_CATALOG } from "./purposeCatalog";
import { PurposeIcon } from "./PurposeIcon";
import { SpaceMissionModal } from "./SpaceMissionModal";
import "./purpose.css";

export const ReactorPurposePage: React.FC = () => {
  const { navigate } = useRouter();
  const [spaceModalOpen, setSpaceModalOpen] = useState(false);

  return (
    <section
      className="rs-purpose-page"
      data-testid="purpose-page"
      data-built="true"
      data-route-id="purpose"
    >
      <div className="rs-purpose-grid">
        {PURPOSE_CATALOG.map((purpose) => {
          const future = !purpose.availableInV2;
          return (
            <button
              key={purpose.id}
              type="button"
              className={"rs-purpose-tile" + (future ? " is-future" : "")}
              data-testid={"purpose-card-" + purpose.id}
              data-available={purpose.availableInV2 ? "true" : "false"}
              aria-disabled={future ? true : undefined}
              onClick={() => {
                if (purpose.id === "space_based") {
                  setSpaceModalOpen(true);
                  return;
                }
                if (future) {
                  return;
                }
                if (purpose.id === "multi_purpose") {
                  setPurpose("multi_purpose");
                  navigate("/purpose/multi", "purpose-multi");
                  return;
                }
                if (
                  purpose.id === "power_plant" ||
                  purpose.id === "transmutation"
                ) {
                  setPurpose(purpose.id);
                  navigate("/cycle", "purpose-" + purpose.id);
                }
              }}
            >
              {future ? (
                <span className="rs-purpose-future-tag">Post-v2.0</span>
              ) : null}
              <span className="rs-purpose-tile-body">
                <PurposeIcon svg={purpose.iconSvg} title={purpose.label} />
                <span className="rs-purpose-tile-label">{purpose.label}</span>
              </span>
              {purpose.description ? (
                <span className="rs-purpose-tile-caption">
                  <span className="rs-purpose-tile-label">{purpose.label}</span>
                  <span className="rs-purpose-tile-desc">{purpose.description}</span>
                </span>
              ) : null}
            </button>
          );
        })}
        <div className="rs-purpose-tile is-future" aria-hidden="true" />
      </div>
      <SpaceMissionModal
        open={spaceModalOpen}
        onCancel={() => setSpaceModalOpen(false)}
      />
    </section>
  );
};

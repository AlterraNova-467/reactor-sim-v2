import React from "react";
import { Button } from "../../design-system/Button";
import { useRouter } from "../../shell/router";
import { ArchetypeCrossSection } from "./ArchetypeCrossSection";
import {
  ARCHETYPE_CATALOG,
  ARCHETYPE_CONTEXT_CHIP,
  ARCHETYPE_FOOTER_NOTE,
  ARCHETYPE_GATE_REASON,
  ARCHETYPE_GROUPS,
  ARCHETYPE_HEADER_LEAD,
  ARCHETYPE_HEADER_TITLE,
  ARCHETYPE_OPEN_LABEL,
} from "./archetypeCatalog";
import {
  canOpenReactorWorkspace,
  setSelectedArchetype,
  useArchetypeSession,
} from "./archetypeSession";
import "./archetype.css";

function RadioMark({ selected }: { selected: boolean }): React.ReactElement {
  return (
    <svg
      className="rs-archetype-radio"
      width="15"
      height="15"
      viewBox="0 0 15 15"
      aria-hidden="true"
      focusable="false"
    >
      <circle
        cx="7.5"
        cy="7.5"
        r="6.2"
        fill="#F7F9FB"
        stroke={selected ? "#52769B" : "#97A3B1"}
        strokeWidth="1.2"
      />
      {selected ? <circle cx="7.5" cy="7.5" r="3.2" fill="#1B4875" /> : null}
    </svg>
  );
}

export const CoreArchetypePage: React.FC = () => {
  const { navigate, pendingNavId } = useRouter();
  const session = useArchetypeSession();
  const gated = !canOpenReactorWorkspace(session);

  return (
    <section
      className="rs-archetype-page"
      data-testid="archetype-page"
      data-built="true"
      data-route-id="archetype"
      data-selected={session.selected ?? ""}
    >
      <div className="rs-archetype-accent" aria-hidden="true" />
      <header className="rs-archetype-header">
        <div className="rs-archetype-header-copy">
          <h1 className="rs-archetype-title">{ARCHETYPE_HEADER_TITLE}</h1>
          <p className="rs-archetype-lead">{ARCHETYPE_HEADER_LEAD}</p>
        </div>
        <p className="rs-archetype-chip">{ARCHETYPE_CONTEXT_CHIP}</p>
      </header>

      <div
        className="rs-archetype-body"
        data-testid="archetype-body"
        role="radiogroup"
        aria-label={ARCHETYPE_HEADER_TITLE}
      >
        {ARCHETYPE_GROUPS.map((group) => (
          <div
            key={group.id}
            className="rs-archetype-column"
            data-testid={"archetype-group-" + group.id}
          >
            <h2 className="rs-archetype-group-heading">
              <span className="rs-archetype-group-bar" aria-hidden="true" />
              {group.heading}
            </h2>
            {ARCHETYPE_CATALOG.filter((item) => item.group === group.id).map(
              (item) => {
                const selected = session.selected === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="radio"
                    className={
                      "rs-archetype-tile" + (selected ? " is-selected" : "")
                    }
                    data-testid={"archetype-tile-" + item.id}
                    data-selected={selected ? "true" : "false"}
                    aria-checked={selected}
                    onClick={() => setSelectedArchetype(item.id)}
                  >
                    <span className="rs-archetype-draw">
                      <ArchetypeCrossSection id={item.id} />
                    </span>
                    <span className="rs-archetype-tile-row">
                      <span className="rs-archetype-tile-name">{item.name}</span>
                      <RadioMark selected={selected} />
                    </span>
                    <span className="rs-archetype-tile-desc">
                      {item.description}
                    </span>
                  </button>
                );
              }
            )}
          </div>
        ))}
      </div>

      <footer className="rs-archetype-footer">
        <p
          className="rs-archetype-note"
          data-testid="archetype-gate-reason"
          id="archetype-gate-reason"
        >
          <svg
            className="rs-archetype-note-icon"
            width="12"
            height="12"
            viewBox="0 0 12 12"
            aria-hidden="true"
            focusable="false"
          >
            <circle
              cx="6"
              cy="6"
              r="4.65"
              fill="none"
              stroke="#4E5B69"
              strokeWidth="1.35"
            />
            <path
              d="M6 5.4V8.475M6 3.45V3.9"
              fill="none"
              stroke="#4E5B69"
              strokeWidth="1.35"
            />
          </svg>
          {ARCHETYPE_FOOTER_NOTE}
        </p>
        <Button
          className="rs-archetype-open"
          gated={gated}
          gatedReason={gated ? ARCHETYPE_GATE_REASON : undefined}
          latched={pendingNavId === "archetype-open"}
          aria-describedby="archetype-gate-reason"
          data-testid="archetype-open"
          onClick={() => navigate("/subparts", "archetype-open")}
        >
          {ARCHETYPE_OPEN_LABEL}
          {gated ? null : (
            <svg
              className="rs-archetype-open-arrow"
              width="13"
              height="13"
              viewBox="0 0 13 13"
              aria-hidden="true"
              focusable="false"
            >
              <path
                d="M1.44444 6.5H11.5556M7.58333 10.4722L11.5556 6.5L7.58333 2.52778"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
              />
            </svg>
          )}
        </Button>
      </footer>
    </section>
  );
};

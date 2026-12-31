import React, { useState } from "react";
import { Button } from "../../design-system/Button";
import { playLogoSound } from "../../audio/uiAudio";
import logoL85 from "../../assets/logos/logo_L85_wide.svg";
import { useRouter } from "../../shell/router";
import { resetSetupSession } from "../../state/setupSession";
import "./start.css";

const CONFETTI_COLORS = [
  "#1B4875",
  "#203D5B",
  "#7A899B",
  "#D2DCE7",
  "#8C97A4",
  "#1B4875",
  "#203D5B",
  "#7A899B",
  "#D2DCE7",
  "#8C97A4",
  "#1B4875",
  "#203D5B",
  "#7A899B",
  "#D2DCE7",
  "#8C97A4",
  "#1B4875",
];

function NewDesignIcon() {
  return (
    <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
      <path
        d="M5 3.5 H13 L17 7.5 V18.5 H5 Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.4"
      />
      <path d="M13 3.5 V7.5 H17" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <path d="M11 11 V16 M8.5 13.5 H13.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
    </svg>
  );
}

function OpenLibraryIcon() {
  return (
    <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
      <path
        d="M3.5 7 H9 L10.5 9 H18.5 V17.5 H3.5 Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.4"
      />
    </svg>
  );
}

export const StartMenuPage: React.FC = () => {
  const { navigate, pendingNavId } = useRouter();
  const [latched, setLatched] = useState(false);
  const [confetti, setConfetti] = useState(false);

  const fireEasterEgg = () => {
    if (latched) {
      return;
    }
    setLatched(true);
    setConfetti(true);
    playLogoSound();
  };

  return (
    <section
      className="rs-start-page"
      data-testid="start-page"
      data-built="true"
      data-route-id="start"
    >
      {confetti ? (
        <div className="rs-confetti-layer" data-testid="start-confetti" aria-hidden="true">
          {CONFETTI_COLORS.map((color, index) => (
            <span
              key={index}
              className="rs-confetti-piece"
              style={
                {
                  background: color,
                  "--dx": ((index % 8) - 3.5) * 22 + "px",
                  animationDelay: index * 30 + "ms",
                } as React.CSSProperties
              }
            />
          ))}
        </div>
      ) : null}

      <button
        type="button"
        className={"rs-start-logo" + (latched ? " is-latched" : "")}
        data-testid="l85-logo"
        data-latched={latched ? "true" : "false"}
        aria-pressed={latched}
        aria-label="RSim"
        onClick={fireEasterEgg}
      >
        <img src={logoL85} alt="" width={184} height={76} />
      </button>
      <p className="rs-start-version">v0.1.0</p>

      <div className="rs-start-actions rs-p4">
        <Button
          className="rs-start-action"
          icon={<NewDesignIcon />}
          latched={pendingNavId === "new-design"}
          data-testid="new-design"
          onClick={() => {
            resetSetupSession();
            navigate("/purpose", "new-design");
          }}
        >
          New Design
        </Button>
        <Button
          className="rs-start-action"
          icon={<OpenLibraryIcon />}
          latched={pendingNavId === "open-library"}
          data-testid="open-library"
          onClick={() => navigate("/library", "open-library")}
        >
          Open Library
        </Button>
      </div>
    </section>
  );
};

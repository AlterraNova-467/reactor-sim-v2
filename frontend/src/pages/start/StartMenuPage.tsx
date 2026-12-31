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
    <svg width="24" height="24" viewBox="0 0 36 36" aria-hidden="true">
      <path
        d="M8 5 H21 L28 12 V31 H8 Z"
        fill="currentColor"
      />
      <path d="M21 5 V12 H28" fill="#D2DCE7" />
      <path d="M18 17 V27 M13 22 H23" fill="none" stroke="#F4F6F9" strokeWidth="2" />
    </svg>
  );
}

function OpenLibraryIcon() {
  return (
    <svg width="24" height="24" viewBox="0 0 36 36" aria-hidden="true">
      <path
        d="M5 12 H15 L18 16 H31 V29 H5 Z"
        fill="currentColor"
      />
    </svg>
  );
}

export const StartMenuPage: React.FC<{ versionLabel?: string }> = ({
  versionLabel = "v0.1.0",
}) => {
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
      <p className="rs-start-version" data-testid="start-version">
        {versionLabel}
      </p>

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
          New Design...
        </Button>
        <Button
          className="rs-start-action"
          icon={<OpenLibraryIcon />}
          latched={pendingNavId === "open-library"}
          data-testid="open-library"
          onClick={() => navigate("/library", "open-library")}
        >
          Open Library...
        </Button>
      </div>
    </section>
  );
};

import React from "react";
import { useRouter } from "../../shell/router";
import { DesignGoalsPanel } from "./DesignGoalsPanel";
import "./goals.css";

export const DesignGoalsPage: React.FC = () => {
  const { navigate, pendingNavId } = useRouter();

  return (
    <div
      className="rs-goals-page"
      data-testid="goals-page"
      data-built="true"
      data-route-id="goals"
    >
      <DesignGoalsPanel
        skipLatched={pendingNavId === "goals-skip"}
        continueLatched={pendingNavId === "goals-continue"}
        onSkip={() => navigate("/pfd", "goals-skip")}
        onContinue={() => navigate("/pfd", "goals-continue")}
      />
    </div>
  );
};

import React from "react";
import type { AppRoute } from "./routes";

export const PlaceholderRoute: React.FC<{ route: AppRoute }> = ({ route }) => {
  return (
    <section
      className="rs-placeholder"
      data-testid="route-placeholder"
      data-route-id={route.id}
      data-route-path={route.path}
      data-built="false"
    >
      <h1 className="rs-placeholder-title">
        Step {route.step}: {route.title}
      </h1>
      <p className="rs-placeholder-status">This screen is not yet built.</p>
      <p className="rs-placeholder-note">
        No design data is loaded. Later tickets supply this screen. No
        placeholder physics values are shown.
      </p>
      {route.id === "start" ? (
        <p className="rs-placeholder-note">No reactor design loaded.</p>
      ) : null}
      {route.chrome === "workspace" ? (
        <p className="rs-future-note">Containment: Post-v2.0</p>
      ) : null}
    </section>
  );
};

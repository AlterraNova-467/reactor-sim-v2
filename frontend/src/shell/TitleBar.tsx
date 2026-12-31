import React from "react";
import logoL81 from "../assets/logos/logo_L81_square.svg";

export interface TitleBarProps {
  stepLabel: string;
  designName: string | null;
  versionLabel: string;
  backendStatus: string;
  apiBind: string;
}

export const TitleBar: React.FC<TitleBarProps> = ({
  stepLabel,
  designName,
  versionLabel,
  backendStatus,
  apiBind,
}) => {
  return (
    <header className="rs-titlebar" data-testid="title-bar">
      <div className="rs-titlebar-left">
        <img
          className="rs-titlebar-logo"
          src={logoL81}
          alt="RSim"
          width={18}
          height={18}
        />
        <span className="rs-titlebar-product">Reactor Sim v2</span>
        <span className="rs-titlebar-step">{stepLabel}</span>
        {designName ? (
          <span className="rs-titlebar-design" title={designName}>
            {designName}
          </span>
        ) : null}
      </div>
      <div className="rs-titlebar-right">
        <span className="rs-titlebar-meta">{versionLabel}</span>
        <span className="rs-titlebar-meta">{apiBind}</span>
        <span className="rs-titlebar-meta" data-testid="backend-status-badge">
          {backendStatus}
        </span>
      </div>
    </header>
  );
};

import React from "react";

export const StatusBar: React.FC = () => {
  return (
    <footer className="rs-statusbar" data-testid="status-bar">
      <span className="rs-statusbar-local">Runs on this device</span>
    </footer>
  );
};

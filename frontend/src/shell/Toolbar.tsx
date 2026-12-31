import React, { useEffect, useRef, useState } from "react";
import { Button } from "../design-system/Button";
import { useAudioPreferences } from "../audio/AudioProvider";
import { AUDIO_ASSET_TODO, AUDIO_ASSETS_AVAILABLE } from "../audio/uiAudio";
import type { LayoutState } from "./responsive";
import { matchRoute, previousRoute, WORKSPACE_NAV } from "./routes";
import { useRouter } from "./router";

export interface ToolbarProps {
  layout: LayoutState;
}

const SETUP_DISCLAIMER =
  "Educational nuclear simulator: not official or licensed software.";

function breadcrumbFor(path: string): string[] | null {
  if (path === "/purpose") {
    return ["Start", "New Design", "Reactor Purpose"];
  }
  if (path === "/purpose/multi") {
    return ["Start", "New Design", "Reactor Purpose", "Multi-purpose"];
  }
  return null;
}

export const Toolbar: React.FC<ToolbarProps> = ({ layout }) => {
  const { path, pendingNavId, pendingPath, navigate } = useRouter();
  const { prefs, setMuted, setVolume } = useAudioPreferences();
  const [searchOpen, setSearchOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [infoOpen, setInfoOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const searchButtonRef = useRef<HTMLButtonElement | null>(null);
  const route = matchRoute(path);
  const setupChrome = route?.chrome !== "workspace";
  const startMenu = path === "/start";
  const back = previousRoute(path);
  const crumbs = breadcrumbFor(path);

  useEffect(() => {
    if (!searchOpen) {
      return;
    }
    searchRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSearchOpen(false);
        searchButtonRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [searchOpen]);

  const backLabel =
    path === "/purpose" ? "< Back to Start" : layout.shortenSecondaryLabels ? "< Back" : "< Back";
  const searchPlaceholder = layout.searchMode === "short" ? "Search" : "Search commands...";

  return (
    <div
      className="rs-toolbar"
      data-testid="toolbar"
      data-search-mode={layout.searchMode}
      data-truncation-step={String(layout.truncationStep)}
      data-chrome={setupChrome ? "setup" : "workspace"}
      style={{ gap: layout.toolbarGapPx }}
    >
      <div className="rs-toolbar-group">
        <Button
          onClick={() => {
            setMenuOpen(false);
            setInfoOpen(false);
            setSettingsOpen((open) => !open);
          }}
          aria-expanded={settingsOpen}
          aria-haspopup="true"
          data-testid="settings-button"
        >
          Settings
        </Button>
        <Button
          onClick={() => {
            setSettingsOpen(false);
            setInfoOpen(false);
            setMenuOpen((open) => !open);
          }}
          aria-expanded={menuOpen}
          aria-haspopup="true"
        >
          Menu
        </Button>
        {startMenu ? (
          <span className="rs-toolbar-disclaimer" data-testid="start-disclaimer">
            {SETUP_DISCLAIMER}
          </span>
        ) : null}
        {!startMenu && setupChrome ? (
          back ? (
            <Button
              latched={pendingNavId === "back"}
              onClick={() => navigate(back.path, "back")}
              title="Back"
            >
              {backLabel}
            </Button>
          ) : (
            <Button gated gatedReason="No previous step is available.">
              {backLabel}
            </Button>
          )
        ) : null}
        {!setupChrome ? (
          back ? (
            <Button
              latched={pendingNavId === "back"}
              onClick={() => navigate(back.path, "back")}
              title="Back"
            >
              {backLabel}
            </Button>
          ) : (
            <Button gated gatedReason="No previous step is available.">
              {backLabel}
            </Button>
          )
        ) : null}
      </div>

      {crumbs ? (
        <nav className="rs-breadcrumb" data-testid="setup-breadcrumb" aria-label="Setup path">
          {crumbs.map((crumb, index) => (
            <span key={crumb} className="rs-breadcrumb-item">
              {index > 0 ? <span className="rs-breadcrumb-sep"> / </span> : null}
              <span
                className={
                  index === crumbs.length - 1
                    ? "rs-breadcrumb-current"
                    : "rs-breadcrumb-prior"
                }
              >
                {crumb}
              </span>
            </span>
          ))}
        </nav>
      ) : null}

      {!setupChrome ? (
        <div className="rs-toolbar-group rs-toolbar-nav">
          {WORKSPACE_NAV.map((item) => {
            const active =
              item.id === "simulate"
                ? path.startsWith("/simulate")
                : path === item.path;
            const pending = pendingNavId === item.id;
            return (
              <Button
                key={item.id}
                latched={pending || (active && !pendingPath)}
                onClick={() => navigate(item.path, item.id)}
                data-nav-id={item.id}
              >
                {item.label}
              </Button>
            );
          })}
        </div>
      ) : null}

      <div className="rs-toolbar-spacer" />

      {layout.searchMode === "icon" ? (
        <div className="rs-toolbar-search-anchor">
          <button
            ref={searchButtonRef}
            type="button"
            className="rs-button rs-search-icon"
            aria-label="Search commands"
            title="Search commands"
            data-testid="search-icon-button"
            onClick={() => setSearchOpen((open) => !open)}
          >
            <span className="rs-button-label" aria-hidden="true">
              <svg width="12" height="12" viewBox="0 0 12 12" focusable="false">
                <circle
                  cx="5"
                  cy="5"
                  r="3.2"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.2"
                />
                <path
                  d="M7.4 7.4 L10.4 10.4"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.2"
                />
              </svg>
            </span>
          </button>
          {searchOpen ? (
            <input
              ref={searchRef}
              className="rs-search-popover"
              type="search"
              placeholder="Search commands..."
              aria-label="Search commands"
              data-testid="search-popover"
            />
          ) : null}
        </div>
      ) : (
        <input
          className="rs-search-input"
          type="search"
          placeholder={searchPlaceholder}
          aria-label="Search commands"
          data-testid="search-input"
          style={{ width: layout.searchWidthPx ?? 224 }}
        />
      )}

      {!setupChrome ? (
        <div className="rs-toolbar-audio" data-testid="audio-controls">
          <label className="rs-audio-label">
            <input
              type="checkbox"
              checked={prefs.muted}
              onChange={(event) => setMuted(event.target.checked)}
              data-testid="audio-mute"
            />
            Mute UI audio
          </label>
          <label className="rs-audio-label">
            Volume
            <input
              type="range"
              min={0}
              max={1}
              step={0.01}
              value={prefs.volume}
              onChange={(event) => setVolume(Number(event.target.value))}
              data-testid="audio-volume"
              aria-label="UI audio volume"
            />
          </label>
          {!AUDIO_ASSETS_AVAILABLE ? (
            <span className="rs-audio-todo" title={AUDIO_ASSET_TODO}>
              UI sounds unavailable
            </span>
          ) : null}
        </div>
      ) : null}

      <Button
        onClick={() => {
          setSettingsOpen(false);
          setMenuOpen(false);
          setInfoOpen((open) => !open);
        }}
        aria-expanded={infoOpen}
        aria-haspopup="true"
        data-testid="info-button"
      >
        Info
      </Button>

      {settingsOpen ? (
        <div
          className="rs-menu-popover rs-settings-popover"
          data-testid="settings-popover"
          role="dialog"
          aria-label="Settings"
        >
          <label className="rs-audio-label">
            <input
              type="checkbox"
              checked={prefs.muted}
              onChange={(event) => setMuted(event.target.checked)}
              data-testid="settings-mute"
            />
            Mute UI audio
          </label>
          <label className="rs-audio-label">
            Volume
            <input
              type="range"
              min={0}
              max={1}
              step={0.01}
              value={prefs.volume}
              onChange={(event) => setVolume(Number(event.target.value))}
              data-testid="settings-volume"
              aria-label="UI audio volume"
            />
          </label>
        </div>
      ) : null}

      {menuOpen ? (
        <div className="rs-menu-popover" data-testid="menu-popover" role="menu">
          <p>Shared shell commands. Screen menus are not yet built.</p>
        </div>
      ) : null}

      {infoOpen ? (
        <div
          className="rs-menu-popover rs-info-popover"
          data-testid="info-popover"
          role="menu"
        />
      ) : null}
    </div>
  );
};

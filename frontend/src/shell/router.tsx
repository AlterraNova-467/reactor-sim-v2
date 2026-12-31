import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { CoreArchetypePage } from "../pages/archetype/CoreArchetypePage";
import { CyclePage } from "../pages/cycle/CyclePage";
import { DesignGoalsPage } from "../pages/goals/DesignGoalsPage";
import { MultiPurposePage } from "../pages/multipurpose/MultiPurposePage";
import { ReactorPurposePage } from "../pages/purpose/ReactorPurposePage";
import { StartMenuPage } from "../pages/start/StartMenuPage";
import { AssemblyPage } from "../pages/assembly/AssemblyPage";
import { RunSetupPage } from "../pages/simulate/RunSetupPage";
import { SubpartsPage } from "../pages/subparts/SubpartsPage";
import { PlaceholderRoute } from "./PlaceholderRoute";
import {
  DEFAULT_ROUTE_PATH,
  matchRoute,
  normalizePath,
  type AppRoute,
} from "./routes";

export interface RouterState {
  path: string;
  route: AppRoute | null;
  pendingPath: string | null;
  pendingNavId: string | null;
  error: string | null;
}

interface RouterContextValue extends RouterState {
  navigate: (path: string, navId?: string) => void;
}

const RouterContext = createContext<RouterContextValue | null>(null);

function readHashPath(): string {
  if (typeof window === "undefined") {
    return DEFAULT_ROUTE_PATH;
  }
  const hash = window.location.hash.replace(/^#/, "");
  return normalizePath(hash || DEFAULT_ROUTE_PATH);
}

function writeHashPath(path: string): void {
  if (typeof window === "undefined") {
    return;
  }
  const next = "#" + normalizePath(path);
  if (window.location.hash !== next) {
    window.location.hash = next;
  }
}

export const RouterProvider: React.FC<{
  children: React.ReactNode;
  initialPath?: string;
}> = ({ children, initialPath }) => {
  const [path, setPath] = useState<string>(() =>
    normalizePath(initialPath ?? readHashPath())
  );
  const [pendingPath, setPendingPath] = useState<string | null>(null);
  const [pendingNavId, setPendingNavId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }
    if (!window.location.hash) {
      writeHashPath(path);
    }
    const onHash = () => {
      const next = readHashPath();
      setPath(next);
      setPendingPath(null);
      setPendingNavId(null);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [path]);

  const navigate = useCallback(
    (nextPath: string, navId?: string) => {
      if (pendingPath) {
        return;
      }
      const normalized = normalizePath(nextPath);
      const route = matchRoute(normalized);
      if (!route) {
        setPendingPath(null);
        setPendingNavId(null);
        setError("Route is not registered: " + normalized);
        return;
      }
      if (normalized === path) {
        setError(null);
        return;
      }
      setError(null);
      setPendingPath(normalized);
      setPendingNavId(navId ?? route.id);
      writeHashPath(normalized);
      window.setTimeout(() => {
        setPath(normalized);
        setPendingPath(null);
        setPendingNavId(null);
      }, 0);
    },
    [path, pendingPath]
  );

  const value = useMemo<RouterContextValue>(
    () => ({
      path,
      route: matchRoute(path),
      pendingPath,
      pendingNavId,
      error,
      navigate,
    }),
    [path, pendingPath, pendingNavId, error, navigate]
  );

  return (
    <RouterContext.Provider value={value}>{children}</RouterContext.Provider>
  );
};

export function useRouter(): RouterContextValue {
  const ctx = useContext(RouterContext);
  if (!ctx) {
    throw new Error("useRouter requires RouterProvider");
  }
  return ctx;
}

export function SetupRouteView({
  route,
  versionLabel,
}: {
  route: AppRoute;
  versionLabel?: string;
}): React.ReactElement {
  if (route.id === "start") {
    return <StartMenuPage versionLabel={versionLabel} />;
  }
  if (route.id === "purpose") {
    return <ReactorPurposePage />;
  }
  if (route.id === "multipurpose") {
    return <MultiPurposePage />;
  }
  if (route.id === "cycle") {
    return <CyclePage />;
  }
  if (route.id === "archetype") {
    return <CoreArchetypePage />;
  }
  if (route.id === "goals") {
    return <DesignGoalsPage />;
  }
  return <PlaceholderRoute route={route} />;
}

export function WorkspaceRouteView({
  route,
}: {
  route: AppRoute;
}): React.ReactElement {
  if (route.id === "subparts") {
    return <SubpartsPage />;
  }
  if (route.id === "assembly") {
    return <AssemblyPage />;
  }
  if (route.id === "simulate-setup") {
    return <RunSetupPage />;
  }
  return <PlaceholderRoute route={route} />;
}

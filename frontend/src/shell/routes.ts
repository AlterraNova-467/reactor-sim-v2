export type RouteChrome = "setup" | "workspace";

export interface AppRoute {
  id: string;
  path: string;
  step: string;
  title: string;
  chrome: RouteChrome;
  order: number;
}

/**
 * Proposed route map for V2 UX Designer review.
 * Screens themselves are later tickets; these routes host marked placeholders.
 * No Example Designs, presets, or templates.
 */
export const APP_ROUTES: AppRoute[] = [
  {
    id: "start",
    path: "/start",
    step: "1",
    title: "Start Menu",
    chrome: "setup",
    order: 1,
  },
  {
    id: "purpose",
    path: "/purpose",
    step: "2",
    title: "Reactor Purpose",
    chrome: "setup",
    order: 2,
  },
  {
    id: "multipurpose",
    path: "/purpose/multi",
    step: "3A",
    title: "Multi-purpose",
    chrome: "setup",
    order: 3,
  },
  {
    id: "cycle",
    path: "/cycle",
    step: "3B",
    title: "Thermodynamic Cycle",
    chrome: "setup",
    order: 4,
  },
  {
    id: "library",
    path: "/library",
    step: "4",
    title: "Design Library",
    chrome: "setup",
    order: 5,
  },
  {
    id: "goals",
    path: "/goals",
    step: "5",
    title: "Design Goals",
    chrome: "setup",
    order: 6,
  },
  {
    id: "pfd",
    path: "/pfd",
    step: "6",
    title: "Plant PFD",
    chrome: "workspace",
    order: 7,
  },
  {
    id: "archetype",
    path: "/archetype",
    step: "7",
    title: "Core Archetype",
    chrome: "setup",
    order: 8,
  },
  {
    id: "subparts",
    path: "/subparts",
    step: "8",
    title: "Sub-parts",
    chrome: "workspace",
    order: 9,
  },
  {
    id: "assembly",
    path: "/assembly",
    step: "9",
    title: "Assembly",
    chrome: "workspace",
    order: 10,
  },
  {
    id: "bop",
    path: "/bop",
    step: "10",
    title: "Balance of Plant",
    chrome: "workspace",
    order: 11,
  },
  {
    id: "simulate-setup",
    path: "/simulate/setup",
    step: "11",
    title: "Simulate / Run Setup",
    chrome: "workspace",
    order: 12,
  },
  {
    id: "simulate-results",
    path: "/simulate/results",
    step: "11",
    title: "Simulate / Results and Plots",
    chrome: "workspace",
    order: 13,
  },
  {
    id: "simulate-trade",
    path: "/simulate/trade",
    step: "11",
    title: "Simulate / Trade Studies",
    chrome: "workspace",
    order: 14,
  },
  {
    id: "results-3d",
    path: "/results-3d",
    step: "12",
    title: "3D Results",
    chrome: "workspace",
    order: 15,
  },
];

export const DEFAULT_ROUTE_PATH = "/start";

export const WORKSPACE_NAV = [
  { id: "subparts", path: "/subparts", label: "Sub-parts" },
  { id: "assembly", path: "/assembly", label: "Assembly" },
  { id: "simulate", path: "/simulate/setup", label: "Simulate" },
] as const;

export function normalizePath(path: string): string {
  if (!path || path === "/") {
    return DEFAULT_ROUTE_PATH;
  }
  const trimmed = path.startsWith("/") ? path : "/" + path;
  if (trimmed === "/simulate") {
    return "/simulate/setup";
  }
  return trimmed;
}

export function matchRoute(path: string): AppRoute | null {
  const normalized = normalizePath(path);
  return APP_ROUTES.find((route) => route.path === normalized) ?? null;
}

export function previousRoute(path: string): AppRoute | null {
  const current = matchRoute(path);
  if (!current) {
    return matchRoute(DEFAULT_ROUTE_PATH);
  }
  const earlier = APP_ROUTES.filter((route) => route.order < current.order);
  return earlier.length > 0 ? earlier[earlier.length - 1] : null;
}

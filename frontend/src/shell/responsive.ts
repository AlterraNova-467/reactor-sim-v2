export const MIN_WINDOW_WIDTH = 1024;
export const MIN_WINDOW_HEIGHT = 768;
export const COMPACT_WIDTH = 1400;
export const DRAWER_WIDTH = 1180;
export const RAIL_WIDTH = 1120;

export type SearchMode = "full" | "short" | "icon";
export type TruncationStep = 0 | 1 | 2 | 3 | 4 | 5;

export interface LayoutState {
  width: number;
  compact: boolean;
  collapseHeadlineDrawer: boolean;
  rail: boolean;
  leftDockPx: number;
  rightInspectorPx: number;
  leftSlideOverPx: number;
  rightDrawerPx: number;
  searchMode: SearchMode;
  searchWidthPx: number | null;
  panelPaddingPx: number;
  panelGapPx: number;
  tableRowPx: number;
  toolbarGapPx: number;
  truncationStep: TruncationStep;
  hideDesignNameInToolbar: boolean;
  shortenSecondaryLabels: boolean;
  splitToggle: boolean;
}

export function layoutForWidth(width: number): LayoutState {
  const compact = width < COMPACT_WIDTH;
  const collapseHeadlineDrawer = width <= DRAWER_WIDTH;
  const rail = width <= RAIL_WIDTH;

  let truncationStep: TruncationStep = 0;
  if (compact) {
    truncationStep = 3;
  }
  if (rail) {
    truncationStep = 4;
  }

  return {
    width,
    compact,
    collapseHeadlineDrawer,
    rail,
    leftDockPx: rail ? 32 : compact ? 196 : 220,
    rightInspectorPx: compact ? 236 : 264,
    leftSlideOverPx: 236,
    rightDrawerPx: 270,
    searchMode: rail ? "icon" : compact ? "short" : "full",
    searchWidthPx: rail ? null : compact ? 148 : 224,
    panelPaddingPx: compact ? 7 : 10,
    panelGapPx: compact ? 5 : 8,
    tableRowPx: compact ? 22 : 24,
    toolbarGapPx: rail ? 4 : compact ? 5 : 8,
    truncationStep,
    hideDesignNameInToolbar: compact,
    shortenSecondaryLabels: compact,
    splitToggle: rail,
  };
}

export function readViewportWidth(
  fallback: number = MIN_WINDOW_WIDTH
): number {
  if (typeof window === "undefined") {
    return fallback;
  }
  return window.innerWidth || fallback;
}

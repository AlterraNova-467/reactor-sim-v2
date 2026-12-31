/**
 * App-memory Step 9 assembly session for v2.0.
 * Lattice size, pitch, and cell placements stay in app memory only (OQ-4).
 * This store does not write the design schema.
 */

import { useSyncExternalStore } from "react";

export type ViewerTab = "cutaway" | "exploded";
export type ViewPreset = "iso" | "front" | "top" | "right";

export interface CellRef {
  row: number;
  col: number;
}

export interface AssemblySessionState {
  rowsText: string;
  colsText: string;
  pitchMmText: string;
  map: string[][];
  selectedPartId: string | null;
  selectedCell: CellRef | null;
  highlightedCell: CellRef | null;
  viewerTab: ViewerTab;
  viewPreset: ViewPreset;
  fitSerial: number;
}

const EMPTY: AssemblySessionState = {
  rowsText: "",
  colsText: "",
  pitchMmText: "",
  map: [],
  selectedPartId: null,
  selectedCell: null,
  highlightedCell: null,
  viewerTab: "cutaway",
  viewPreset: "iso",
  fitSerial: 0,
};

let state: AssemblySessionState = { ...EMPTY, map: [] };
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

function setState(next: AssemblySessionState): void {
  state = next;
  emit();
}

export function parsePositiveInt(raw: string): number | null {
  const trimmed = raw.trim();
  if (!/^[1-9][0-9]*$/.test(trimmed)) {
    return null;
  }
  return Number(trimmed);
}

export function parsePositiveNumber(raw: string): number | null {
  const value = Number(raw.trim());
  if (!Number.isFinite(value) || value <= 0) {
    return null;
  }
  return value;
}

function rebuildMap(rows: number, cols: number, previous: string[][]): string[][] {
  const next: string[][] = [];
  for (let r = 0; r < rows; r += 1) {
    const row: string[] = [];
    for (let c = 0; c < cols; c += 1) {
      row.push(previous[r]?.[c] ?? "");
    }
    next.push(row);
  }
  return next;
}

function syncMap(next: AssemblySessionState): AssemblySessionState {
  const rows = parsePositiveInt(next.rowsText);
  const cols = parsePositiveInt(next.colsText);
  if (rows === null || cols === null) {
    return { ...next, map: [] };
  }
  return { ...next, map: rebuildMap(rows, cols, next.map) };
}

export function getAssemblySession(): AssemblySessionState {
  return state;
}

export function subscribeAssemblySession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetAssemblySession(): void {
  setState({ ...EMPTY, map: [] });
}

export function setLatticeRowsText(rowsText: string): void {
  setState(syncMap({ ...state, rowsText, highlightedCell: null }));
}

export function setLatticeColsText(colsText: string): void {
  setState(syncMap({ ...state, colsText, highlightedCell: null }));
}

export function setPitchMmText(pitchMmText: string): void {
  setState({ ...state, pitchMmText });
}

export function selectToolboxPart(selectedPartId: string | null): void {
  setState({ ...state, selectedPartId });
}

export function placeSelectedPart(row: number, col: number): void {
  if (!state.selectedPartId) {
    setState({ ...state, selectedCell: { row, col } });
    return;
  }
  if (!state.map[row] || state.map[row][col] === undefined) {
    return;
  }
  const map = state.map.map((line, r) =>
    line.map((cell, c) => (r === row && c === col ? state.selectedPartId ?? "" : cell))
  );
  setState({
    ...state,
    map,
    selectedCell: { row, col },
    highlightedCell: null,
  });
}

export function clearCell(row: number, col: number): void {
  if (!state.map[row] || state.map[row][col] === undefined) {
    return;
  }
  const map = state.map.map((line, r) =>
    line.map((cell, c) => (r === row && c === col ? "" : cell))
  );
  setState({ ...state, map, selectedCell: { row, col } });
}

export function highlightCell(cell: CellRef | null): void {
  setState({ ...state, highlightedCell: cell, selectedCell: cell ?? state.selectedCell });
}

export function setViewerTab(viewerTab: ViewerTab): void {
  setState({ ...state, viewerTab });
}

export function setViewPreset(viewPreset: ViewPreset): void {
  setState({ ...state, viewPreset, fitSerial: state.fitSerial + 1 });
}

export function requestFit(): void {
  setState({ ...state, fitSerial: state.fitSerial + 1 });
}

export function latticeSize(snapshot: AssemblySessionState = state): {
  rows: number;
  cols: number;
  pitchMm: number;
} | null {
  const rows = parsePositiveInt(snapshot.rowsText);
  const cols = parsePositiveInt(snapshot.colsText);
  const pitchMm = parsePositiveNumber(snapshot.pitchMmText);
  if (rows === null || cols === null || pitchMm === null) {
    return null;
  }
  return { rows, cols, pitchMm };
}

export function useAssemblySession(): AssemblySessionState {
  return useSyncExternalStore(
    subscribeAssemblySession,
    getAssemblySession,
    getAssemblySession
  );
}

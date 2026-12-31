/**
 * Map T43 pre-run findings and the M5-T02 disk-space check onto the
 * Step 11 validation table. Values come only from those payloads.
 */

import type { DiskSpaceCheckResult } from "../../api/designLibraryClient";
import type { PreRunFinding, PreRunGateReport } from "../../api/prerunGateClient";
import { parseFindingCell } from "../assembly/designPayload";

export type GateRowStatus = "pass" | "hard_block" | "warning" | "unavailable";

export interface GateCheckRow {
  id: string;
  check: string;
  result: string;
  status: GateRowStatus;
  statusLabel: string;
}

export interface QuickFixTarget {
  path: string;
  locateCell: { row: number; col: number } | null;
}

const BYTES_PER_GIB = 1024 * 1024 * 1024;

export function formatFreeGib(freeBytes: number): string {
  return (freeBytes / BYTES_PER_GIB).toFixed(1) + " GB free";
}

function findingsFor(
  report: PreRunGateReport,
  ruleIds: string[]
): PreRunFinding[] {
  return report.findings.filter((finding) => ruleIds.includes(finding.rule_id));
}

function rowFromFindings(
  id: string,
  check: string,
  findings: PreRunFinding[],
  passResult: string
): GateCheckRow {
  const hard = findings.filter((finding) => finding.severity === "hard_block");
  if (hard.length > 0) {
    return {
      id,
      check,
      result: hard.map((finding) => finding.message).join(" "),
      status: "hard_block",
      statusLabel: "Run blocked",
    };
  }
  const warnings = findings.filter((finding) => finding.severity === "warning");
  if (warnings.length > 0) {
    return {
      id,
      check,
      result: warnings.map((finding) => finding.message).join(" "),
      status: "warning",
      statusLabel: "Warning",
    };
  }
  return {
    id,
    check,
    result: passResult,
    status: "pass",
    statusLabel: "Pass",
  };
}

export function buildGateRows(
  report: PreRunGateReport,
  disk: DiskSpaceCheckResult | null
): GateCheckRow[] {
  const rows: GateCheckRow[] = [
    rowFromFindings(
      "geometry",
      "Geometry overlaps",
      findingsFor(report, ["geometry_overlaps_and_regions"]),
      "No geometry-overlap findings from the pre-run gate"
    ),
    rowFromFindings(
      "unfilled",
      "Unfilled cells",
      findingsFor(report, ["blank_cells"]),
      "No blank-cell findings from the pre-run gate"
    ),
    rowFromFindings(
      "materials",
      "Materials & thermal scattering",
      findingsFor(report, ["missing_materials", "thermal_scattering_sab"]),
      "No material or thermal-scattering findings from the pre-run gate"
    ),
  ];
  if (disk) {
    rows.push({
      id: "disk",
      check: "Disk space",
      result: formatFreeGib(disk.free_bytes),
      status: disk.blocked ? "hard_block" : disk.low_space_warning ? "warning" : "pass",
      statusLabel: disk.blocked ? "Run blocked" : disk.low_space_warning ? "Warning" : "Pass",
    });
  } else {
    rows.push({
      id: "disk",
      check: "Disk space",
      result: "Disk-space check unavailable",
      status: "unavailable",
      statusLabel: "--",
    });
  }
  return rows;
}

export function warningFindings(report: PreRunGateReport): PreRunFinding[] {
  return report.findings.filter((finding) => finding.severity === "warning");
}

export function hardBlockFindings(report: PreRunGateReport): PreRunFinding[] {
  return report.findings.filter((finding) => finding.severity === "hard_block");
}

export function quickFixTarget(finding: PreRunFinding): QuickFixTarget {
  const location = finding.location || finding.path || "";
  const cell = parseFindingCell(location);
  if (finding.rule_id === "blank_cells" || cell) {
    return { path: "/assembly", locateCell: cell };
  }
  if (
    finding.rule_id === "missing_materials" ||
    finding.rule_id === "thermal_scattering_sab"
  ) {
    return { path: "/subparts", locateCell: null };
  }
  if (finding.rule_id === "geometry_overlaps_and_regions") {
    return { path: "/assembly", locateCell: cell };
  }
  return { path: "/assembly", locateCell: cell };
}

export function runBlockedByGate(
  report: PreRunGateReport | null,
  disk: DiskSpaceCheckResult | null
): boolean {
  if (report?.run_blocked) {
    return true;
  }
  if (disk?.blocked) {
    return true;
  }
  return false;
}

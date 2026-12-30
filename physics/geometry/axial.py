"""Axial features and contiguous axial stack builder (Section 2.3, M2-T05).

Supports:
- enrichment_zone (enrichment in wt% only, Section 2.1)
- axial_blanket
- gas_plenum
- spacer_grid
- end_cap
- upper_reflector
- lower_reflector

Every layer enforces z_top_cm > z_bottom_cm and contiguous stacking without gaps
or overlaps in both validation and OpenMC ZPlane construction.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import openmc

from physics.geometry.archetypes.base import GeometryIssue


class AxialFeatureKind(StrEnum):
    ENRICHMENT_ZONE = "enrichment_zone"
    AXIAL_BLANKET = "axial_blanket"
    GAS_PLENUM = "gas_plenum"
    SPACER_GRID = "spacer_grid"
    END_CAP = "end_cap"
    UPPER_REFLECTOR = "upper_reflector"
    LOWER_REFLECTOR = "lower_reflector"


@dataclass(frozen=True)
class AxialLayer:
    layer_id: str
    feature: AxialFeatureKind
    z_bottom_cm: float
    z_top_cm: float
    material_id: str | None = None
    enrichment_wt_pct: float | None = None
    lattice_id: str | None = None

    def __post_init__(self) -> None:
        if not self.layer_id or not self.layer_id.strip():
            raise ValueError("AxialLayer layer_id must be non-empty")
        if not isinstance(self.feature, AxialFeatureKind):
            object.__setattr__(self, "feature", AxialFeatureKind(self.feature))
        zb = float(self.z_bottom_cm)
        zt = float(self.z_top_cm)
        if not (math.isfinite(zb) and math.isfinite(zt)):
            raise ValueError("AxialLayer z bounds must be finite numbers in cm")
        if zt <= zb:
            raise ValueError(
                f"AxialLayer {self.layer_id!r}: z_top_cm ({zt}) must be > z_bottom_cm ({zb})"
            )
        if self.enrichment_wt_pct is not None and (
            isinstance(self.enrichment_wt_pct, bool)
            or not (0.0 <= float(self.enrichment_wt_pct) <= 100.0)
        ):
                raise ValueError(
                    f"AxialLayer {self.layer_id!r}: enrichment_wt_pct must be in [0, 100] wt%, "
                    f"got {self.enrichment_wt_pct!r}"
                )

    @property
    def height_cm(self) -> float:
        return float(self.z_top_cm) - float(self.z_bottom_cm)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "layer_id": self.layer_id,
            "feature": self.feature.value,
            "z_bottom_cm": float(self.z_bottom_cm),
            "z_top_cm": float(self.z_top_cm),
        }
        if self.material_id is not None:
            out["material_id"] = self.material_id
        if self.enrichment_wt_pct is not None:
            out["enrichment_wt_pct"] = float(self.enrichment_wt_pct)
        if self.lattice_id is not None:
            out["lattice_id"] = self.lattice_id
        return out


@dataclass(frozen=True)
class AxialStack:
    layers: tuple[AxialLayer, ...]
    tolerance_cm: float = 1e-6

    @property
    def z_min_cm(self) -> float:
        if not self.layers:
            raise ValueError("AxialStack has no layers")
        return min(layer.z_bottom_cm for layer in self.layers)

    @property
    def z_max_cm(self) -> float:
        if not self.layers:
            raise ValueError("AxialStack has no layers")
        return max(layer.z_top_cm for layer in self.layers)

    @property
    def total_height_cm(self) -> float:
        return self.z_max_cm - self.z_min_cm

    def validate(self) -> list[GeometryIssue]:
        issues: list[GeometryIssue] = []
        if not self.layers:
            issues.append(GeometryIssue("EMPTY_AXIAL_STACK", "error", "AxialStack must contain at least one layer"))
            return issues

        seen_ids: set[str] = set()
        for layer in self.layers:
            if layer.layer_id in seen_ids:
                issues.append(
                    GeometryIssue("DUPLICATE_AXIAL_LAYER", "error", f"Duplicate axial layer_id {layer.layer_id!r}", layer.layer_id)
                )
            seen_ids.add(layer.layer_id)
            if layer.feature == AxialFeatureKind.ENRICHMENT_ZONE and layer.enrichment_wt_pct is None:
                issues.append(
                    GeometryIssue(
                        "MISSING_ENRICHMENT_WT_PCT",
                        "error",
                        f"Enrichment zone {layer.layer_id!r} must specify enrichment_wt_pct in wt% (Section 2.1)",
                        layer.layer_id,
                    )
                )

        ordered = sorted(self.layers, key=lambda x: (x.z_bottom_cm, x.z_top_cm))
        for prev, cur in itertools.pairwise(ordered):
            delta = cur.z_bottom_cm - prev.z_top_cm
            if delta < -self.tolerance_cm:
                issues.append(
                    GeometryIssue(
                        "AXIAL_OVERLAP",
                        "error",
                        f"Axial overlap of {-delta:.6f} cm between {prev.layer_id!r} (top={prev.z_top_cm}) "
                        f"and {cur.layer_id!r} (bottom={cur.z_bottom_cm})",
                        f"{prev.layer_id}->{cur.layer_id}",
                        suggested_fix=f"Set {cur.layer_id}.z_bottom_cm = {prev.z_top_cm}",
                    )
                )
            elif delta > self.tolerance_cm:
                issues.append(
                    GeometryIssue(
                        "AXIAL_GAP",
                        "error",
                        f"Axial gap of {delta:.6f} cm between {prev.layer_id!r} (top={prev.z_top_cm}) "
                        f"and {cur.layer_id!r} (bottom={cur.z_bottom_cm})",
                        f"{prev.layer_id}->{cur.layer_id}",
                        suggested_fix=f"Close gap by setting {cur.layer_id}.z_bottom_cm = {prev.z_top_cm} or inserting a layer",
                    )
                )
        return issues

    def translated(self, delta_z_cm: float) -> AxialStack:
        """Return a rigid z translation of every layer. Relative thicknesses stay unchanged."""
        dz = float(delta_z_cm)
        if not math.isfinite(dz):
            raise ValueError(f"AxialStack translation must be finite, got {delta_z_cm!r}")
        if dz == 0.0:
            return self
        shifted = tuple(
            AxialLayer(
                layer_id=layer.layer_id,
                feature=layer.feature,
                z_bottom_cm=float(layer.z_bottom_cm) + dz,
                z_top_cm=float(layer.z_top_cm) + dz,
                material_id=layer.material_id,
                enrichment_wt_pct=layer.enrichment_wt_pct,
                lattice_id=layer.lattice_id,
            )
            for layer in self.layers
        )
        return AxialStack(layers=shifted, tolerance_cm=self.tolerance_cm)

    def build_openmc_axial_cells(
        self,
        radial_region: openmc.Region,
        layer_fills: dict[str, openmc.Material | openmc.Universe | None],
        z_boundary_type: str = "vacuum",
    ) -> list[openmc.Cell]:
        """Build contiguous OpenMC cells using shared ZPlanes (no axial gaps or overlaps)."""
        issues = self.validate()
        if issues:
            raise ValueError("; ".join(i.message for i in issues))

        ordered = sorted(self.layers, key=lambda x: x.z_bottom_cm)
        planes: list[openmc.ZPlane] = []
        for idx, layer in enumerate(ordered):
            btype = z_boundary_type if idx == 0 else "transmission"
            planes.append(openmc.ZPlane(z0=float(layer.z_bottom_cm), boundary_type=btype))
        planes.append(openmc.ZPlane(z0=float(ordered[-1].z_top_cm), boundary_type=z_boundary_type))

        cells: list[openmc.Cell] = []
        for idx, layer in enumerate(ordered):
            fill = layer_fills.get(layer.layer_id)
            region = radial_region & +planes[idx] & -planes[idx + 1]
            cells.append(
                openmc.Cell(
                    name=f"axial_{layer.feature.value}_{layer.layer_id}",
                    fill=fill,
                    region=region,
                )
            )
        return cells

"""Shared modular shape interface for user-defined sub-parts (Section 2.3).

Covers circular, annular, square, hexagonal, plate, and TRISO channels, plus
an extensible user-defined shape carrying optional CAD/STEP/DAGMC hooks for v2.1.
All dimensions are stored in cm (Nuclear-SI).
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import openmc


def _require_positive(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{name} must be a positive number in cm, got {value!r}")
    val = float(value)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"{name} must be > 0 cm, got {value!r}")
    return val


def _apply_z_bounds(
    region: openmc.Region, z_bounds: tuple[float, float] | None
) -> openmc.Region:
    if z_bounds is None:
        return region
    z_bot, z_top = float(z_bounds[0]), float(z_bounds[1])
    if z_top <= z_bot:
        raise ValueError(f"Axial z_top_cm ({z_top}) must be > z_bottom_cm ({z_bot})")
    return region & +openmc.ZPlane(z0=z_bot) & -openmc.ZPlane(z0=z_top)


class ShapeInterface(ABC):
    """Common interface implemented by every modular sub-part shape."""

    shape_kind: str

    @abstractmethod
    def validate(self) -> None:
        """Validate all geometric dimensions in cm."""

    @abstractmethod
    def bounding_radius_cm(self) -> float:
        """Outer circumradius in the XY plane (cm)."""

    @abstractmethod
    def cross_sectional_area_cm2(self) -> float:
        """2D XY cross-sectional area (cm^2)."""

    @abstractmethod
    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        """Construct an OpenMC Region for this shape at center_xy."""

    @abstractmethod
    def to_dict(self) -> dict[str, Any]:
        """Serialize geometry parameters to design.schema.json format (cm)."""


@dataclass(frozen=True)
class CircularShape(ShapeInterface):
    outer_radius_cm: float
    shape_kind: str = field(default="circular", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _require_positive("outer_radius_cm", self.outer_radius_cm)

    def bounding_radius_cm(self) -> float:
        return float(self.outer_radius_cm)

    def cross_sectional_area_cm2(self) -> float:
        return math.pi * float(self.outer_radius_cm) ** 2

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        cyl = openmc.ZCylinder(x0=x0, y0=y0, r=float(self.outer_radius_cm))
        return _apply_z_bounds(-cyl, z_bounds)

    def to_dict(self) -> dict[str, Any]:
        return {"outer_radius_cm": float(self.outer_radius_cm)}


@dataclass(frozen=True)
class AnnularShape(ShapeInterface):
    inner_radius_cm: float
    outer_radius_cm: float
    shape_kind: str = field(default="annular", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        r_in = _require_positive("inner_radius_cm", self.inner_radius_cm)
        r_out = _require_positive("outer_radius_cm", self.outer_radius_cm)
        if r_in >= r_out:
            raise ValueError(
                f"Annular inner_radius_cm ({r_in}) must be < outer_radius_cm ({r_out})"
            )

    def bounding_radius_cm(self) -> float:
        return float(self.outer_radius_cm)

    def cross_sectional_area_cm2(self) -> float:
        return math.pi * (float(self.outer_radius_cm) ** 2 - float(self.inner_radius_cm) ** 2)

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        inner = openmc.ZCylinder(x0=x0, y0=y0, r=float(self.inner_radius_cm))
        outer = openmc.ZCylinder(x0=x0, y0=y0, r=float(self.outer_radius_cm))
        return _apply_z_bounds(+inner & -outer, z_bounds)

    def build_interior_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        inner = openmc.ZCylinder(x0=x0, y0=y0, r=float(self.inner_radius_cm))
        return _apply_z_bounds(-inner, z_bounds)

    def to_dict(self) -> dict[str, Any]:
        return {
            "inner_radius_cm": float(self.inner_radius_cm),
            "outer_radius_cm": float(self.outer_radius_cm),
        }


@dataclass(frozen=True)
class SquareShape(ShapeInterface):
    width_cm: float
    height_cm: float | None = None
    shape_kind: str = field(default="square", init=False)

    def __post_init__(self) -> None:
        self.validate()

    @property
    def effective_height_cm(self) -> float:
        return float(self.width_cm if self.height_cm is None else self.height_cm)

    def validate(self) -> None:
        _require_positive("width_cm", self.width_cm)
        if self.height_cm is not None:
            _require_positive("height_cm", self.height_cm)

    def bounding_radius_cm(self) -> float:
        return 0.5 * math.hypot(float(self.width_cm), self.effective_height_cm)

    def cross_sectional_area_cm2(self) -> float:
        return float(self.width_cm) * self.effective_height_cm

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        hx = 0.5 * float(self.width_cm)
        hy = 0.5 * self.effective_height_cm
        region = (
            +openmc.XPlane(x0=x0 - hx)
            & -openmc.XPlane(x0=x0 + hx)
            & +openmc.YPlane(y0=y0 - hy)
            & -openmc.YPlane(y0=y0 + hy)
        )
        return _apply_z_bounds(region, z_bounds)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"width_cm": float(self.width_cm)}
        if self.height_cm is not None:
            out["height_cm"] = float(self.height_cm)
        return out


@dataclass(frozen=True)
class HexagonalShape(ShapeInterface):
    flat_to_flat_cm: float
    orientation: str = "y"
    shape_kind: str = field(default="hexagonal", init=False)

    def __post_init__(self) -> None:
        self.validate()

    @property
    def edge_length_cm(self) -> float:
        return float(self.flat_to_flat_cm) / math.sqrt(3.0)

    def validate(self) -> None:
        _require_positive("flat_to_flat_cm", self.flat_to_flat_cm)
        if self.orientation not in ("x", "y"):
            raise ValueError(f"Hexagonal orientation must be 'x' or 'y', got {self.orientation!r}")

    def bounding_radius_cm(self) -> float:
        return self.edge_length_cm

    def cross_sectional_area_cm2(self) -> float:
        return (math.sqrt(3.0) / 2.0) * float(self.flat_to_flat_cm) ** 2

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        prism = openmc.model.HexagonalPrism(
            edge_length=self.edge_length_cm,
            orientation=self.orientation,
            origin=(x0, y0),
        )
        return _apply_z_bounds(-prism, z_bounds)

    def to_dict(self) -> dict[str, Any]:
        return {
            "flat_to_flat_cm": float(self.flat_to_flat_cm),
            "orientation": self.orientation,
        }


@dataclass(frozen=True)
class PlateShape(ShapeInterface):
    thickness_cm: float
    width_cm: float
    length_cm: float
    shape_kind: str = field(default="plate", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _require_positive("thickness_cm", self.thickness_cm)
        _require_positive("width_cm", self.width_cm)
        _require_positive("length_cm", self.length_cm)

    def bounding_radius_cm(self) -> float:
        return 0.5 * math.hypot(float(self.thickness_cm), float(self.width_cm))

    def cross_sectional_area_cm2(self) -> float:
        return float(self.thickness_cm) * float(self.width_cm)

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        ht = 0.5 * float(self.thickness_cm)
        hw = 0.5 * float(self.width_cm)
        region = (
            +openmc.XPlane(x0=x0 - ht)
            & -openmc.XPlane(x0=x0 + ht)
            & +openmc.YPlane(y0=y0 - hw)
            & -openmc.YPlane(y0=y0 + hw)
        )
        effective_z = z_bounds if z_bounds is not None else (-0.5 * float(self.length_cm), 0.5 * float(self.length_cm))
        return _apply_z_bounds(region, effective_z)

    def to_dict(self) -> dict[str, Any]:
        return {
            "thickness_cm": float(self.thickness_cm),
            "width_cm": float(self.width_cm),
            "length_cm": float(self.length_cm),
        }


@dataclass(frozen=True)
class TrisoChannelShape(ShapeInterface):
    """TRISO coated particle / fuel compact channel geometry in cm (Section 2.3)."""

    kernel_radius_cm: float
    buffer_thickness_cm: float
    ipyc_thickness_cm: float
    sic_thickness_cm: float
    opyc_thickness_cm: float
    compact_radius_cm: float | None = None
    compact_height_cm: float | None = None
    kernel_material_id: str | None = None
    buffer_material_id: str | None = None
    ipyc_material_id: str | None = None
    sic_material_id: str | None = None
    opyc_material_id: str | None = None
    matrix_material_id: str | None = None
    packing_fraction: float | None = None
    seed: int | None = None
    shape_kind: str = field(default="triso", init=False)

    def __post_init__(self) -> None:
        self.validate()

    @property
    def layer_outer_radii_cm(self) -> dict[str, float]:
        r_kernel = float(self.kernel_radius_cm)
        r_buffer = r_kernel + float(self.buffer_thickness_cm)
        r_ipyc = r_buffer + float(self.ipyc_thickness_cm)
        r_sic = r_ipyc + float(self.sic_thickness_cm)
        r_opyc = r_sic + float(self.opyc_thickness_cm)
        return {
            "kernel": r_kernel,
            "buffer": r_buffer,
            "ipyc": r_ipyc,
            "sic": r_sic,
            "opyc": r_opyc,
        }

    @property
    def particle_outer_radius_cm(self) -> float:
        return self.layer_outer_radii_cm["opyc"]

    def validate(self) -> None:
        _require_positive("kernel_radius_cm", self.kernel_radius_cm)
        _require_positive("buffer_thickness_cm", self.buffer_thickness_cm)
        _require_positive("ipyc_thickness_cm", self.ipyc_thickness_cm)
        _require_positive("sic_thickness_cm", self.sic_thickness_cm)
        _require_positive("opyc_thickness_cm", self.opyc_thickness_cm)
        if self.compact_radius_cm is not None:
            r_compact = _require_positive("compact_radius_cm", self.compact_radius_cm)
            if r_compact <= self.particle_outer_radius_cm:
                raise ValueError(
                    f"compact_radius_cm ({r_compact}) must exceed particle outer radius "
                    f"({self.particle_outer_radius_cm:.6f} cm)"
                )
        if self.compact_height_cm is not None:
            _require_positive("compact_height_cm", self.compact_height_cm)
        if self.packing_fraction is not None:
            pf = float(self.packing_fraction)
            if not math.isfinite(pf) or not (0.0 < pf <= 1.0):
                raise ValueError(f"packing_fraction must be in (0, 1], got {self.packing_fraction!r}")
        if self.seed is not None and (isinstance(self.seed, bool) or not isinstance(self.seed, int)):
            raise ValueError(f"TRISO packing seed must be an integer, got {self.seed!r}")

    def bounding_radius_cm(self) -> float:
        if self.compact_radius_cm is not None:
            return float(self.compact_radius_cm)
        return self.particle_outer_radius_cm

    def cross_sectional_area_cm2(self) -> float:
        return math.pi * self.bounding_radius_cm() ** 2

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        if self.compact_radius_cm is not None:
            cyl = openmc.ZCylinder(x0=x0, y0=y0, r=float(self.compact_radius_cm))
            return _apply_z_bounds(-cyl, z_bounds)
        z0 = 0.0 if z_bounds is None else 0.5 * (float(z_bounds[0]) + float(z_bounds[1]))
        sph = openmc.Sphere(x0=x0, y0=y0, z0=z0, r=self.particle_outer_radius_cm)
        return -sph

    def layer_material_ids(self) -> dict[str, str | None]:
        return {
            "kernel": self.kernel_material_id,
            "buffer": self.buffer_material_id,
            "ipyc": self.ipyc_material_id,
            "sic": self.sic_material_id,
            "opyc": self.opyc_material_id,
        }

    def require_layer_material_ids(self) -> dict[str, str]:
        missing = [name for name, mid in self.layer_material_ids().items() if not mid]
        if missing:
            raise ValueError(
                "TRISO coatings cannot be built without explicit per-layer material ids; "
                f"missing {missing}. Homogenized TRISO is forbidden (Section 2.3)."
            )
        return {name: str(mid) for name, mid in self.layer_material_ids().items()}

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kernel_radius_cm": float(self.kernel_radius_cm),
            "buffer_thickness_cm": float(self.buffer_thickness_cm),
            "ipyc_thickness_cm": float(self.ipyc_thickness_cm),
            "sic_thickness_cm": float(self.sic_thickness_cm),
            "opyc_thickness_cm": float(self.opyc_thickness_cm),
        }
        if self.compact_radius_cm is not None:
            out["compact_radius_cm"] = float(self.compact_radius_cm)
        if self.compact_height_cm is not None:
            out["compact_height_cm"] = float(self.compact_height_cm)
        for key in (
            "kernel_material_id",
            "buffer_material_id",
            "ipyc_material_id",
            "sic_material_id",
            "opyc_material_id",
            "matrix_material_id",
        ):
            val = getattr(self, key)
            if val is not None:
                out[key] = val
        if self.packing_fraction is not None:
            out["packing_fraction"] = float(self.packing_fraction)
        if self.seed is not None:
            out["seed"] = int(self.seed)
        return out


@dataclass(frozen=True)
class UserDefinedShape(ShapeInterface):
    """Extensible user-defined shape for MSR/fast/liquid-metal channels and v2.1 CAD/STEP/DAGMC."""

    bounding_radius_override_cm: float
    parameters: dict[str, Any] = field(default_factory=dict)
    cad_step_ref: str | None = None
    dagmc_h5m_ref: str | None = None
    shape_kind: str = field(default="user_defined", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _require_positive("bounding_radius_override_cm", self.bounding_radius_override_cm)
        for key, val in self.parameters.items():
            if (
                isinstance(val, int | float)
                and not isinstance(val, bool)
                and (not math.isfinite(float(val)) or float(val) <= 0.0)
            ):
                    raise ValueError(
                        f"UserDefinedShape parameter {key!r} must be > 0, got {val!r}"
                    )

    def bounding_radius_cm(self) -> float:
        return float(self.bounding_radius_override_cm)

    def cross_sectional_area_cm2(self) -> float:
        return math.pi * float(self.bounding_radius_override_cm) ** 2

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        cyl = openmc.ZCylinder(x0=x0, y0=y0, r=float(self.bounding_radius_override_cm))
        return _apply_z_bounds(-cyl, z_bounds)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "bounding_radius_override_cm": float(self.bounding_radius_override_cm),
            **self.parameters,
        }
        if self.cad_step_ref is not None:
            out["cad_step_ref"] = self.cad_step_ref
        if self.dagmc_h5m_ref is not None:
            out["dagmc_h5m_ref"] = self.dagmc_h5m_ref
        return out


def shape_from_dict(shape_kind: str, geometry: dict[str, Any]) -> ShapeInterface:
    """Construct a validated ShapeInterface instance from design.schema.json fields."""
    if not isinstance(geometry, dict) or not geometry:
        raise ValueError("Sub-part geometry must be a non-empty dict of user-entered dimensions in cm")
    if shape_kind == "circular":
        return CircularShape(outer_radius_cm=geometry["outer_radius_cm"])
    if shape_kind == "annular":
        return AnnularShape(
            inner_radius_cm=geometry["inner_radius_cm"],
            outer_radius_cm=geometry["outer_radius_cm"],
        )
    if shape_kind == "square":
        return SquareShape(
            width_cm=geometry["width_cm"],
            height_cm=geometry.get("height_cm"),
        )
    if shape_kind == "hexagonal":
        return HexagonalShape(
            flat_to_flat_cm=geometry["flat_to_flat_cm"],
            orientation=geometry.get("orientation", "y"),
        )
    if shape_kind == "plate":
        return PlateShape(
            thickness_cm=geometry["thickness_cm"],
            width_cm=geometry["width_cm"],
            length_cm=geometry["length_cm"],
        )
    if shape_kind == "triso":
        seed_raw = geometry.get("seed")
        return TrisoChannelShape(
            kernel_radius_cm=geometry["kernel_radius_cm"],
            buffer_thickness_cm=geometry["buffer_thickness_cm"],
            ipyc_thickness_cm=geometry["ipyc_thickness_cm"],
            sic_thickness_cm=geometry["sic_thickness_cm"],
            opyc_thickness_cm=geometry["opyc_thickness_cm"],
            compact_radius_cm=geometry.get("compact_radius_cm"),
            compact_height_cm=geometry.get("compact_height_cm"),
            kernel_material_id=geometry.get("kernel_material_id"),
            buffer_material_id=geometry.get("buffer_material_id"),
            ipyc_material_id=geometry.get("ipyc_material_id"),
            sic_material_id=geometry.get("sic_material_id"),
            opyc_material_id=geometry.get("opyc_material_id"),
            matrix_material_id=geometry.get("matrix_material_id"),
            packing_fraction=geometry.get("packing_fraction"),
            seed=int(seed_raw) if seed_raw is not None else None,
        )
    if shape_kind == "user_defined":
        known = {"bounding_radius_override_cm", "cad_step_ref", "dagmc_h5m_ref"}
        extra = {k: v for k, v in geometry.items() if k not in known}
        return UserDefinedShape(
            bounding_radius_override_cm=geometry["bounding_radius_override_cm"],
            parameters=extra,
            cad_step_ref=geometry.get("cad_step_ref"),
            dagmc_h5m_ref=geometry.get("dagmc_h5m_ref"),
        )
    raise ValueError(f"Unsupported shape kind {shape_kind!r}")

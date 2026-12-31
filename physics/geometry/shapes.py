"""Shared modular shape interface for user-defined sub-parts (Section 2.3).

Covers circular, annular, square, hexagonal, plate, and TRISO channels, plus
an extensible user-defined shape carrying optional CAD/STEP/DAGMC hooks for v2.1.
M5-T16 adds sphere, dome (spherical cap), lightbulb (sphere-cylinder union),
torus, and box for containment and vessel-internals records. Those five shapes
are geometry-only helpers for hierarchy.plant_subparts. Core lattice export
does not read plant_subparts.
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


@dataclass(frozen=True)
class SphereShape(ShapeInterface):
    """Sphere of radius R.

    Volume V = (4/3) pi R^3.
    Surface area A = 4 pi R^2.
    """

    radius_cm: float
    shape_kind: str = field(default="sphere", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _require_positive("radius_cm", self.radius_cm)

    def bounding_radius_cm(self) -> float:
        return float(self.radius_cm)

    def cross_sectional_area_cm2(self) -> float:
        return math.pi * float(self.radius_cm) ** 2

    def volume_cm3(self) -> float:
        radius = float(self.radius_cm)
        return (4.0 / 3.0) * math.pi * radius**3

    def surface_area_cm2(self) -> float:
        return 4.0 * math.pi * float(self.radius_cm) ** 2

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        z0 = 0.0 if z_bounds is None else 0.5 * (float(z_bounds[0]) + float(z_bounds[1]))
        sphere = openmc.Sphere(x0=x0, y0=y0, z0=z0, r=float(self.radius_cm))
        return -sphere

    def to_dict(self) -> dict[str, Any]:
        return {"radius_cm": float(self.radius_cm)}


@dataclass(frozen=True)
class DomeShape(ShapeInterface):
    """Spherical cap of sphere radius R and cap height h, with 0 < h <= 2R.

    Base radius a satisfies a^2 = h (2R - h).
    Volume V = (1/3) pi h^2 (3R - h).
    Curved surface area A_curve = 2 pi R h.
    Closed surface area A_closed = A_curve + pi a^2.
    surface_area_cm2 returns the curved dome shell area A_curve.
    """

    sphere_radius_cm: float
    cap_height_cm: float
    shape_kind: str = field(default="dome", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        radius = _require_positive("sphere_radius_cm", self.sphere_radius_cm)
        height = _require_positive("cap_height_cm", self.cap_height_cm)
        if height > 2.0 * radius:
            raise ValueError(
                f"Dome cap_height_cm ({height}) must be <= 2 * sphere_radius_cm ({radius})"
            )

    @property
    def base_radius_cm(self) -> float:
        radius = float(self.sphere_radius_cm)
        height = float(self.cap_height_cm)
        return math.sqrt(height * (2.0 * radius - height))

    def bounding_radius_cm(self) -> float:
        if float(self.cap_height_cm) <= float(self.sphere_radius_cm):
            return self.base_radius_cm
        return float(self.sphere_radius_cm)

    def cross_sectional_area_cm2(self) -> float:
        return math.pi * self.bounding_radius_cm() ** 2

    def volume_cm3(self) -> float:
        radius = float(self.sphere_radius_cm)
        height = float(self.cap_height_cm)
        return (1.0 / 3.0) * math.pi * height**2 * (3.0 * radius - height)

    def surface_area_cm2(self) -> float:
        return 2.0 * math.pi * float(self.sphere_radius_cm) * float(self.cap_height_cm)

    def closed_surface_area_cm2(self) -> float:
        return self.surface_area_cm2() + math.pi * self.base_radius_cm**2

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        radius = float(self.sphere_radius_cm)
        height = float(self.cap_height_cm)
        z_sphere = 0.0 if z_bounds is None else float(z_bounds[0]) + radius
        z_cut = z_sphere + radius - height
        sphere = openmc.Sphere(x0=x0, y0=y0, z0=z_sphere, r=radius)
        return -sphere & +openmc.ZPlane(z0=z_cut)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sphere_radius_cm": float(self.sphere_radius_cm),
            "cap_height_cm": float(self.cap_height_cm),
        }


@dataclass(frozen=True)
class LightbulbShape(ShapeInterface):
    """Sphere-cylinder union used as a lightbulb profile.

    Sphere radius Rs, cylinder radius Rc <= Rs, cylinder height Hc.
    The cylinder is coaxial and starts at the plane where the sphere
    cross-section equals Rc: z_join = sqrt(Rs^2 - Rc^2).
    Cap height above that plane: h = Rs - z_join.
    Cap volume V_cap = (1/3) pi h^2 (3 Rs - h).
    Union volume V = (4/3) pi Rs^3 + pi Rc^2 Hc - V_cap.
    Outer area A = 4 pi Rs^2 - 2 pi Rs h + 2 pi Rc Hc + pi Rc^2.
    """

    sphere_radius_cm: float
    cylinder_radius_cm: float
    cylinder_height_cm: float
    shape_kind: str = field(default="lightbulb", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        sphere_radius = _require_positive("sphere_radius_cm", self.sphere_radius_cm)
        cylinder_radius = _require_positive("cylinder_radius_cm", self.cylinder_radius_cm)
        _require_positive("cylinder_height_cm", self.cylinder_height_cm)
        if cylinder_radius > sphere_radius:
            raise ValueError(
                f"Lightbulb cylinder_radius_cm ({cylinder_radius}) must be <= "
                f"sphere_radius_cm ({sphere_radius})"
            )

    @property
    def join_plane_z_cm(self) -> float:
        sphere_radius = float(self.sphere_radius_cm)
        cylinder_radius = float(self.cylinder_radius_cm)
        return math.sqrt(sphere_radius**2 - cylinder_radius**2)

    @property
    def cap_height_cm(self) -> float:
        return float(self.sphere_radius_cm) - self.join_plane_z_cm

    def bounding_radius_cm(self) -> float:
        return float(self.sphere_radius_cm)

    def cross_sectional_area_cm2(self) -> float:
        return math.pi * float(self.sphere_radius_cm) ** 2

    def volume_cm3(self) -> float:
        sphere_radius = float(self.sphere_radius_cm)
        cylinder_radius = float(self.cylinder_radius_cm)
        cylinder_height = float(self.cylinder_height_cm)
        cap_height = self.cap_height_cm
        sphere_volume = (4.0 / 3.0) * math.pi * sphere_radius**3
        cylinder_volume = math.pi * cylinder_radius**2 * cylinder_height
        cap_volume = (1.0 / 3.0) * math.pi * cap_height**2 * (3.0 * sphere_radius - cap_height)
        return sphere_volume + cylinder_volume - cap_volume

    def surface_area_cm2(self) -> float:
        sphere_radius = float(self.sphere_radius_cm)
        cylinder_radius = float(self.cylinder_radius_cm)
        cylinder_height = float(self.cylinder_height_cm)
        cap_height = self.cap_height_cm
        sphere_area = 4.0 * math.pi * sphere_radius**2
        cap_area = 2.0 * math.pi * sphere_radius * cap_height
        cylinder_lateral = 2.0 * math.pi * cylinder_radius * cylinder_height
        cylinder_top = math.pi * cylinder_radius**2
        return sphere_area - cap_area + cylinder_lateral + cylinder_top

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        z0 = 0.0 if z_bounds is None else float(z_bounds[0])
        sphere = openmc.Sphere(x0=x0, y0=y0, z0=z0, r=float(self.sphere_radius_cm))
        cylinder = openmc.ZCylinder(x0=x0, y0=y0, r=float(self.cylinder_radius_cm))
        z_join = z0 + self.join_plane_z_cm
        z_top = z_join + float(self.cylinder_height_cm)
        cylinder_region = (
            -cylinder & +openmc.ZPlane(z0=z_join) & -openmc.ZPlane(z0=z_top)
        )
        return -sphere | cylinder_region

    def to_dict(self) -> dict[str, Any]:
        return {
            "sphere_radius_cm": float(self.sphere_radius_cm),
            "cylinder_radius_cm": float(self.cylinder_radius_cm),
            "cylinder_height_cm": float(self.cylinder_height_cm),
        }


@dataclass(frozen=True)
class TorusShape(ShapeInterface):
    """Torus of major radius R and minor radius r, with R > r.

    Volume V = 2 pi^2 R r^2.
    Surface area A = 4 pi^2 R r.
    """

    major_radius_cm: float
    minor_radius_cm: float
    shape_kind: str = field(default="torus", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        major = _require_positive("major_radius_cm", self.major_radius_cm)
        minor = _require_positive("minor_radius_cm", self.minor_radius_cm)
        if major <= minor:
            raise ValueError(
                f"Torus major_radius_cm ({major}) must be > minor_radius_cm ({minor})"
            )

    def bounding_radius_cm(self) -> float:
        return float(self.major_radius_cm) + float(self.minor_radius_cm)

    def cross_sectional_area_cm2(self) -> float:
        major = float(self.major_radius_cm)
        minor = float(self.minor_radius_cm)
        return math.pi * ((major + minor) ** 2 - (major - minor) ** 2)

    def volume_cm3(self) -> float:
        major = float(self.major_radius_cm)
        minor = float(self.minor_radius_cm)
        return 2.0 * math.pi**2 * major * minor**2

    def surface_area_cm2(self) -> float:
        return 4.0 * math.pi**2 * float(self.major_radius_cm) * float(self.minor_radius_cm)

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        z0 = 0.0 if z_bounds is None else 0.5 * (float(z_bounds[0]) + float(z_bounds[1]))
        minor = float(self.minor_radius_cm)
        torus = openmc.ZTorus(
            x0=x0,
            y0=y0,
            z0=z0,
            a=float(self.major_radius_cm),
            b=minor,
            c=minor,
        )
        return -torus

    def to_dict(self) -> dict[str, Any]:
        return {
            "major_radius_cm": float(self.major_radius_cm),
            "minor_radius_cm": float(self.minor_radius_cm),
        }


@dataclass(frozen=True)
class BoxShape(ShapeInterface):
    """Axis-aligned box of length L, width W, and height H.

    Volume V = L W H.
    Surface area A = 2 (L W + L H + W H).
    """

    length_cm: float
    width_cm: float
    height_cm: float
    shape_kind: str = field(default="box", init=False)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _require_positive("length_cm", self.length_cm)
        _require_positive("width_cm", self.width_cm)
        _require_positive("height_cm", self.height_cm)

    def bounding_radius_cm(self) -> float:
        return 0.5 * math.hypot(float(self.length_cm), float(self.width_cm))

    def cross_sectional_area_cm2(self) -> float:
        return float(self.length_cm) * float(self.width_cm)

    def volume_cm3(self) -> float:
        return float(self.length_cm) * float(self.width_cm) * float(self.height_cm)

    def surface_area_cm2(self) -> float:
        length = float(self.length_cm)
        width = float(self.width_cm)
        height = float(self.height_cm)
        return 2.0 * (length * width + length * height + width * height)

    def build_openmc_region(
        self,
        center_xy: tuple[float, float] = (0.0, 0.0),
        z_bounds: tuple[float, float] | None = None,
    ) -> openmc.Region:
        x0, y0 = float(center_xy[0]), float(center_xy[1])
        hx = 0.5 * float(self.length_cm)
        hy = 0.5 * float(self.width_cm)
        region = (
            +openmc.XPlane(x0=x0 - hx)
            & -openmc.XPlane(x0=x0 + hx)
            & +openmc.YPlane(y0=y0 - hy)
            & -openmc.YPlane(y0=y0 + hy)
        )
        effective_z = (
            z_bounds
            if z_bounds is not None
            else (-0.5 * float(self.height_cm), 0.5 * float(self.height_cm))
        )
        return _apply_z_bounds(region, effective_z)

    def to_dict(self) -> dict[str, Any]:
        return {
            "length_cm": float(self.length_cm),
            "width_cm": float(self.width_cm),
            "height_cm": float(self.height_cm),
        }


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
    if shape_kind == "sphere":
        return SphereShape(radius_cm=geometry["radius_cm"])
    if shape_kind == "dome":
        return DomeShape(
            sphere_radius_cm=geometry["sphere_radius_cm"],
            cap_height_cm=geometry["cap_height_cm"],
        )
    if shape_kind == "lightbulb":
        return LightbulbShape(
            sphere_radius_cm=geometry["sphere_radius_cm"],
            cylinder_radius_cm=geometry["cylinder_radius_cm"],
            cylinder_height_cm=geometry["cylinder_height_cm"],
        )
    if shape_kind == "torus":
        return TorusShape(
            major_radius_cm=geometry["major_radius_cm"],
            minor_radius_cm=geometry["minor_radius_cm"],
        )
    if shape_kind == "box":
        return BoxShape(
            length_cm=geometry["length_cm"],
            width_cm=geometry["width_cm"],
            height_cm=geometry["height_cm"],
        )
    raise ValueError(f"Unsupported shape kind {shape_kind!r}")

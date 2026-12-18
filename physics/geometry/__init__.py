"""Bottom-up modular reactor core geometry package (Section 2.3).

All internal lengths are stored in cm (Nuclear-SI), temperatures in K,
pressures in MPa, densities in g/cm^3, and enrichments in wt%.
Zero starter templates or pre-filled sub-parts exist anywhere in this package.
"""

from physics.geometry.shapes import (
    AnnularShape,
    CircularShape,
    HexagonalShape,
    PlateShape,
    ShapeInterface,
    SquareShape,
    TrisoChannelShape,
    UserDefinedShape,
    shape_from_dict,
)
from physics.geometry.subparts import (
    CoolantConfiguration,
    SubPart,
    SubPartKind,
    SubPartLibrary,
    validate_positive_geometry_params,
)
from physics.geometry.units import (
    NUCLEAR_SI_UNITS,
    c_to_k,
    cm_to_m,
    cm_to_mm,
    k_to_c,
    m_to_cm,
    mm_to_cm,
)

__all__ = [
    "NUCLEAR_SI_UNITS",
    "AnnularShape",
    "CircularShape",
    "CoolantConfiguration",
    "HexagonalShape",
    "PlateShape",
    "ShapeInterface",
    "SquareShape",
    "SubPart",
    "SubPartKind",
    "SubPartLibrary",
    "TrisoChannelShape",
    "UserDefinedShape",
    "c_to_k",
    "cm_to_m",
    "cm_to_mm",
    "k_to_c",
    "m_to_cm",
    "mm_to_cm",
    "shape_from_dict",
    "validate_positive_geometry_params",
]

"""Trade-study sweep engine, preset registry, and Pareto frontier math (M5-T01).

Every production sweep point is a live solver evaluation. Surrogate models,
interpolation, and preview estimates are not used.
"""

from physics.trade_studies.engine import (
    SweepCanceled,
    run_trade_study,
    validate_trade_study_request,
)
from physics.trade_studies.errors import TradeStudyError
from physics.trade_studies.pareto import compute_pareto_frontier
from physics.trade_studies.presets import PRESET_IDS, get_preset, list_presets
from physics.trade_studies.schema import (
    TRADE_STUDY_SCHEMA_PATH,
    validate_trade_study_result_schema,
)

__all__ = [
    "PRESET_IDS",
    "TRADE_STUDY_SCHEMA_PATH",
    "SweepCanceled",
    "TradeStudyError",
    "compute_pareto_frontier",
    "get_preset",
    "list_presets",
    "run_trade_study",
    "validate_trade_study_request",
    "validate_trade_study_result_schema",
]

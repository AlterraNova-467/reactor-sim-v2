"""Parse OpenMC 0.16 eigenvalue stdout batch lines.

OpenMC 0.16 ``src/output.cpp`` ``print_generation()`` writes:

- ``Bat./Gen.`` and generation k-effective (``simulation::k_generation``)
- optional Shannon entropy
- optional ``Average k`` as ``simulation::keff +/- simulation::keff_std``

``simulation::keff`` is the running sample mean of generation k
(``calculate_average_keff`` in ``src/eigenvalue.cpp``). It is not the
combined collision/absorption/track-length estimator stored as
statepoint ``k_combined`` / ``StatePoint.keff``.
"""

from __future__ import annotations

import re
from typing import Any

# OpenMC prints generation index as N/1 when generations_per_batch is 1.
BATCH_LINE_RE = re.compile(
    r"^\s*(\d+)/1\s+([0-9]+\.[0-9]+)(?:\s+([0-9]+\.[0-9]+))?(?:\s+([0-9]+\.[0-9]+)\s*\+/-\s*([0-9]+\.[0-9]+))?"
)

GENERATION_KEFF_ESTIMATOR = "generation k-effective"
RUNNING_MEAN_GENERATION_K_ESTIMATOR = "running mean of generation k"
COMBINED_KEFF_ESTIMATOR = "OpenMC combined k-effective (statepoint keff)"


def parse_openmc_eigenvalue_batch_line(raw_line: str) -> dict[str, Any] | None:
    """Return batch fields from one OpenMC eigenvalue stdout line, or None."""
    match = BATCH_LINE_RE.match(raw_line)
    if match is None:
        return None
    payload: dict[str, Any] = {
        "batch": int(match.group(1)),
        "k_generation": float(match.group(2)),
        "k_generation_estimator": GENERATION_KEFF_ESTIMATOR,
    }
    if match.group(3) is not None:
        payload["shannon_entropy"] = float(match.group(3))
    if match.group(4) is not None and match.group(5) is not None:
        payload["keff_mean"] = float(match.group(4))
        payload["keff_std_dev"] = float(match.group(5))
        payload["keff_estimator"] = RUNNING_MEAN_GENERATION_K_ESTIMATOR
    else:
        payload["keff_estimator"] = GENERATION_KEFF_ESTIMATOR
    return payload

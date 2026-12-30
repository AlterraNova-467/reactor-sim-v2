"""Structured trade-study errors. Missing inputs block a run; nothing is defaulted."""

from __future__ import annotations

from typing import Any


class TradeStudyError(ValueError):
    """Structured rejection of an invalid trade-study request or disabled preset."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": self.message,
            "error_code": self.code,
        }
        if self.details:
            payload["details"] = dict(self.details)
        return payload

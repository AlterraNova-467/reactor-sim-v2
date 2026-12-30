"""Structured errors for the M5-T03 publish-bundle exporter."""

from __future__ import annotations

from typing import Any


class PublishExportError(Exception):
    """Refusal or failure while building a publish bundle."""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        http_status: int,
        run_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.http_status = http_status
        self.run_id = run_id
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": self.message,
            "error_code": self.error_code,
        }
        if self.run_id is not None:
            payload["run_id"] = self.run_id
        if self.details:
            payload["details"] = self.details
        return payload

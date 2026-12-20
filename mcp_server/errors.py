"""Domain errors. The MCP layer turns them into structured tool errors."""
from __future__ import annotations

from typing import Any


class AdmissionError(Exception):
    code = "error"

    def __init__(self, message: str, **details: Any):
        super().__init__(message)
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class DatabaseUnavailable(AdmissionError):
    code = "database_unavailable"


class NotFound(AdmissionError):
    code = "not_found"


class InvalidInput(AdmissionError):
    code = "invalid_input"


class UnsupportedFilter(AdmissionError):
    code = "unsupported_filter"


class Conflict(AdmissionError):
    code = "conflict"


class TransitionNotAllowed(AdmissionError):
    code = "transition_not_allowed"


class AuthorizationFailed(AdmissionError):
    code = "authorization_failed"

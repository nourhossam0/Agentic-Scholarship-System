"""Internal failures converted to public results by fetch()."""
from .models import ErrorCode


class FetchError(Exception):
    """Carry safe error codes without exposing request details."""

    def __init__(self, code: ErrorCode, cause: ErrorCode | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.cause = cause

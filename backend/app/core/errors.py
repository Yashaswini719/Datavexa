"""Domain exceptions (see design.md §9.1).

Messages are deliberately generic/sanitized; details are logged server-side only
and never returned to API callers. The ``code`` attribute maps directly to the
API error envelope's ``error.code`` field.
"""
from __future__ import annotations


class AppError(Exception):
    code = "internal_error"


class InvalidQuestionError(AppError):
    code = "invalid_question"


class SQLValidationError(AppError):
    code = "sql_validation_failed"


class LLMError(AppError):
    code = "llm_error"


class LLMParseError(LLMError):
    code = "llm_error"


class DatabaseUnavailableError(AppError):
    code = "database_unavailable"


class SQLError(AppError):
    """A query failed at the database side (incl. statement timeout).

    The public message is generic; ``is_timeout`` lets the app/log layer
    distinguish timeouts from other execution failures without leaking the
    underlying SQLSTATE or SQL text to callers.
    """

    code = "query_execution_failed"

    def __init__(self, message: str = "The query could not be completed.", *, is_timeout: bool = False) -> None:
        super().__init__(message)
        self.is_timeout = is_timeout


class QueryTimedOutError(SQLError):
    """Statement exceeded ``statement_timeout`` (SQLSTATE 57014)."""

    def __init__(self) -> None:
        super().__init__("The query could not be completed.", is_timeout=True)


class RateLimitedError(AppError):
    code = "rate_limited"


class ClarificationNeeded(AppError):
    """The question could not be interpreted reliably; carries a clarification text."""

    code = "clarification"

    def __init__(self, message: str) -> None:
        super().__init__(message)

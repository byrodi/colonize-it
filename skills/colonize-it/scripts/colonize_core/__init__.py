"""Core orchestration engine, persistence, HTTP/SSE dashboard server, and CLI."""

from .models import (
    MEMBER_ROLES,
    MEMBER_STATES,
    WORKSPACE_MODES,
    ColonizeError,
    ColonizeNotFoundError,
    ColonizePermissionError,
    ColonizeValidationError,
)
from .engine import ColonizeEngine

__all__ = [
    "MEMBER_ROLES",
    "MEMBER_STATES",
    "WORKSPACE_MODES",
    "ColonizeEngine",
    "ColonizeError",
    "ColonizeNotFoundError",
    "ColonizePermissionError",
    "ColonizeValidationError",
]

__version__ = "0.2.0"

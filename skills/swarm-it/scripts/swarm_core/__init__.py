"""Core orchestration engine, persistence, HTTP/SSE dashboard server, and CLI."""

from .models import (
    MEMBER_ROLES,
    MEMBER_STATES,
    WORKSPACE_MODES,
    SwarmError,
    SwarmNotFoundError,
    SwarmPermissionError,
    SwarmValidationError,
)
from .engine import SwarmEngine

__all__ = [
    "MEMBER_ROLES",
    "MEMBER_STATES",
    "WORKSPACE_MODES",
    "SwarmEngine",
    "SwarmError",
    "SwarmNotFoundError",
    "SwarmPermissionError",
    "SwarmValidationError",
]

__version__ = "0.6.0"

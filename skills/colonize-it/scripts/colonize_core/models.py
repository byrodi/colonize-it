"""Data structures, constants, model catalog, and validation utilities for colonize_core."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

MEMBER_ROLES: tuple[str, ...] = ("general", "inspector", "radar", "chronicle", "soldier")
SOLDIER_ROLES: tuple[str, ...] = ("inspector", "radar", "chronicle", "soldier")
MEMBER_STATES: tuple[str, ...] = ("standby", "deployed", "halted", "retired")
WORKSPACE_MODES: tuple[str, ...] = ("inherit", "worktree", "branch")
SECTOR_OPS: tuple[str, ...] = ("create", "subscribe", "unsubscribe", "list", "archive")

SOLDIER_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")
SECTOR_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
GROUP_MEMBER_RE_CACHE: dict[str, re.Pattern[str]] = {}

AT_MENTION_RE = re.compile(r"(?:^|(?<=[\s(\[{\"'`,;:]))@([a-zA-Z0-9][a-zA-Z0-9_-]{0,23})\b")
SECTOR_MENTION_RE = re.compile(r"(?:^|(?<=[\s(\[{\"'`,;:]))@#([a-zA-Z0-9][a-zA-Z0-9_-]{0,31})\b")
FENCED_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
INLINE_CODE_SPAN_RE = re.compile(r"(`+)(?!`)(.*?)(?<!`)\1(?!`)", re.DOTALL)
_LEADING_ADDRESS_PREFIX = r"^\s*(?:(?:@#?[a-zA-Z0-9][a-zA-Z0-9_-]{0,31})[\s,;:-]*)*"
CAPTURED_TAG_RE = re.compile(_LEADING_ADDRESS_PREFIX + r"\[captured\](?=\s|$|[:.,;!?\-])", re.IGNORECASE)
STALL_TAG_RE = re.compile(_LEADING_ADDRESS_PREFIX + r"\[stalled\](?=\s|$|[:.,;!?\-])", re.IGNORECASE)


class ColonizeError(Exception):
    """Base exception for colonize_core errors."""

    status_code: int = 400


class ColonizeValidationError(ColonizeError, ValueError):
    """Invalid parameter, name, state transition, or payload."""

    status_code: int = 400


class ColonizePermissionError(ColonizeError, PermissionError):
    """Caller lacks ownership or general privileges for the requested action."""

    status_code: int = 403


class ColonizeNotFoundError(ColonizeError, KeyError):
    """Requested member, sector, or artifact was not found."""

    status_code: int = 404

    def __str__(self) -> str:
        if self.args:
            return str(self.args[0])
        return "Resource not found"



def now_iso() -> str:
    """Return current UTC timestamp formatted in ISO-8601."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_backend(backend: str | None) -> str:
    """Normalize backend identifier while allowing custom adapter backends."""
    if not backend:
        return "codex"
    cleaned = str(backend).strip().lower()
    return cleaned


def default_model_for_backend(backend: str) -> str:
    """Return the default model ID for a given backend."""
    norm = normalize_backend(backend)
    return next((m["id"] for m in list_catalog_models(True, norm) if m["default"]), norm+"-default")


def infer_backend_for_model(model, fallback_backend="codex"):
    return next((m["backend"] for m in list_catalog_models(True) if model in (m["id"], m["name"])), fallback_backend)


def list_catalog_models(include_all=False, backend=None):
    from .model_registry import discover
    return [m for m in discover(backend) if include_all or m["available"]]


def validate_soldier_name(name: str) -> str:
    """Validate soldier roster name per colonize naming rules."""
    if not isinstance(name, str) or not name:
        raise ColonizeValidationError("Soldier name must be a non-empty string.")
    if name == "all" or name == "general" or name.startswith("general-") or name.startswith("general_"):
        raise ColonizeValidationError(f"Reserved soldier name '{name}' is not allowed.")
    if not SOLDIER_NAME_RE.match(name):
        raise ColonizeValidationError(
            f"Invalid soldier name '{name}'. Names must match ^[a-z0-9][a-z0-9_-]{{0,23}}$."
        )
    return name


def normalize_sector_name(sector: str | None) -> str:
    """Strip leading '#' and validate sector name."""
    if not isinstance(sector, str) or not sector.strip():
        raise ColonizeValidationError("Sector name must be a non-empty string.")
    cleaned = sector.strip()
    if cleaned.startswith("#"):
        cleaned = cleaned[1:]
    cleaned = cleaned.lower()
    if not SECTOR_NAME_RE.match(cleaned):
        raise ColonizeValidationError(
            f"Invalid sector name '{sector}'. Sector names must match ^[a-z0-9][a-z0-9_-]{{0,31}}$."
        )
    return cleaned


def detect_role_from_name(name: str, explicit_role: str | None = None) -> str:
    """Auto-detect inspector, radar, or chronicle role from soldier name prefix if omitted."""
    if explicit_role is not None and str(explicit_role).strip() != "":
        role = str(explicit_role).strip().lower()
        if role not in SOLDIER_ROLES:
            raise ColonizeValidationError(
                f"Invalid soldier role '{explicit_role}'. Allowed roles: {', '.join(SOLDIER_ROLES)}."
            )
        return role
    for prefix in ("inspector", "radar", "chronicle"):
        if name == prefix or name.startswith(f"{prefix}-") or name.startswith(f"{prefix}_") or name.startswith(prefix):
            return prefix
    return "soldier"


def group_member_pattern(prefix: str) -> re.Pattern[str]:
    """Compiled regex matching numbered group siblings <prefix>-1..<prefix>-<k>."""
    pat = GROUP_MEMBER_RE_CACHE.get(prefix)
    if pat is None:
        pat = re.compile(rf"^{re.escape(prefix)}-([1-9][0-9]*)$")
        GROUP_MEMBER_RE_CACHE[prefix] = pat
    return pat


def is_group_member_of(member_name: str, prefix: str) -> bool:
    """Return True if member_name is <prefix>-<positive_int>."""
    return bool(group_member_pattern(prefix).match(member_name))


def make_member_record(
    *,
    name: str,
    role: str,
    state: str = "standby",
    backend: str = "codex",
    model: str | None = None,
    workspace_mode: str = "inherit",
    workspace_path: str,
    sectors: list[str] | None = None,
    added_by: str = "general",
    cursor: int = 0,
    last_seq: int | None = None,
    last_snippet: str = "",
    session_id: str | None = None,
    forked_from: str | None = None,
    error: str | None = None,
    updated_at: str | None = None,
) -> dict[str, Any]:
    """Build a normalized member dict with all public fields."""
    norm_backend = normalize_backend(backend)
    from .model_registry import attributes
    resolved_model = model if model else default_model_for_backend(norm_backend)
    ch_list = ["main"]
    for ch in sectors or []:
        if ch and ch not in ch_list:
            ch_list.append(ch)
    return {
        "name": name,
        "role": role,
        "state": state,
        "backend": norm_backend,
        "model": resolved_model,
        **attributes(norm_backend, resolved_model),
        "workspace_mode": workspace_mode,
        "workspace_path": str(workspace_path),
        "sectors": ch_list,
        "added_by": added_by,
        "cursor": int(cursor),
        "last_seq": last_seq,
        "last_snippet": last_snippet,
        "session_id": session_id,
        "forked_from": forked_from,
        "error": error,
        "updated_at": updated_at or now_iso(),
    }


def default_plan() -> dict[str, Any]:
    """Return an empty Overview plan schema."""
    return {
        "goal": {"title": "", "line": ""},
        "tasks": {},
        "sectors": [],
    }


def strip_code_spans(text: str) -> str:
    """Remove fenced code blocks and inline backtick code spans before scanning metadata."""
    without_fences = FENCED_CODE_BLOCK_RE.sub("\n", text)
    return INLINE_CODE_SPAN_RE.sub(" ", without_fences)


def parse_post_metadata(
    text: str,
    members: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str], bool, bool]:
    """Parse @mentions (with group expansion), @#sectors, leading [captured]/[stalled]."""
    without_fences = FENCED_CODE_BLOCK_RE.sub("\n", text)
    scannable = INLINE_CODE_SPAN_RE.sub(" ", without_fences)

    raw_sector_mentions: list[str] = []
    for match in SECTOR_MENTION_RE.finditer(scannable):
        ch_raw = match.group(1)
        ch_lower = ch_raw.lower()
        if ch_lower == "main":
            raise ColonizeValidationError(
                "Cannot address @#main; use @all when a post is genuinely for the whole colonize."
            )
        if ch_lower not in raw_sector_mentions:
            raw_sector_mentions.append(ch_lower)

    expanded_mentions: list[str] = []
    for match in AT_MENTION_RE.finditer(scannable):
        token = match.group(1).lower()
        if token == "all":
            if "all" not in expanded_mentions:
                expanded_mentions.append("all")
            continue
        if token in members:
            member = members[token]
            if member.get("state") != "retired" and token not in expanded_mentions:
                expanded_mentions.append(token)
            continue
        # Check numbered group prefix <token>-1..<token>-<k>
        pat = group_member_pattern(token)
        group_hits = [
            m_name
            for m_name, m_obj in members.items()
            if pat.match(m_name) and m_obj.get("state") != "retired"
        ]
        if group_hits:
            for hit in group_hits:
                if hit not in expanded_mentions:
                    expanded_mentions.append(hit)
            continue
        # Check if all members of that numbered group were retired; if none existed at all, keep raw token
        any_retired_group = any(pat.match(m_name) for m_name in members)
        if not any_retired_group and token not in expanded_mentions:
            expanded_mentions.append(token)

    is_captured = bool(CAPTURED_TAG_RE.search(scannable))
    is_stall = bool(STALL_TAG_RE.search(scannable))

    return expanded_mentions, raw_sector_mentions, is_captured, is_stall

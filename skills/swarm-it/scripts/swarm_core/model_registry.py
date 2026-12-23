"""Discover local launchers and rank current model metadata."""
import re
from functools import lru_cache

from adapters.codex_adapter import discover_codex_models, find_codex_launcher, get_codex_home
from adapters.gateway_adapter import GATEWAY_TIERS
from adapters.claude_adapter import discover_claude_models
from adapters.agy_gemini_adapter import discover_gemini_models
from .models import SwarmValidationError

TIERS = ("low", "medium", "high")


@lru_cache(maxsize=1)
def _codex(home, stamps):
    return discover_codex_models()


def classify(row):
    slug = row.get("id") or row["slug"]
    backend = row.get("backend", "codex")
    label = (slug+" "+str(row.get("name", ""))+" "+str(row.get("description", ""))).lower()
    priority = row.get("priority")
    hidden = row.get("visibility") == "hide"
    legacy = bool(re.search("legacy|previous generation|deprecated", label))
    simulated = backend in ("script", "mock", "builtin", "echo", "callable")
    if simulated or re.search(r"\b(mini|flash|haiku|nano|lite|micro|luna|small|tiny|script|easier|simpler|affordable|lightweight)\b", label):
        tier = "low"
    elif re.search(r"\b(most capable|hardest|complex|frontier|flagship|opus|ultra|max)\b", label) or (
            priority == 1 and not hidden and not re.search(r"\b(fast|balanced|everyday|go-to|efficient|sonnet)\b", label)):
        tier = "high"
    else:
        tier = "medium"
    version = re.search(r"(?<!\d)(\d{1,3})(?:\.(\d+))?(?!\d)", slug)
    fresh = (100 - min(priority, 99) if isinstance(priority, int) else 50)
    if version:
        fresh += int(version[1])*10 + int(version[2] or 0)
    fresh -= 10000*legacy + 20000*hidden
    levels = [v.get("effort") if isinstance(v, dict) else v for v in row.get("supported_reasoning_levels") or []]
    effort = tier if tier in levels else row.get("default_reasoning_level")
    available = row.get("available", True) and not hidden and row.get("quota_remaining") not in (0, "0", "exhausted")
    return dict({"default": False, "name": slug, "quota_remaining": None, "quota_resets": None}, **row) | {
        "id": slug, "backend": backend, "tier": tier, "freshness": fresh, "available": available,
        "strength": 1 if simulated else (2, 3, 5)[TIERS.index(tier)],
        "speed": (5, 3, 2)[TIERS.index(tier)], "recommended_effort": effort,
    }


def discover(backend=None):
    # These are routing requests. Only an explicit backend can select one.
    # Never run the user's gateway command during ordinary CLI discovery.
    if backend == "gateway":
        return [dict(id="gateway/" + level, name="Gateway " + level, backend="gateway",
                     tier=level, default=level == "auto", available=True, recommended_effort=None)
                for level in GATEWAY_TIERS]
    rows = []
    if backend in (None, "codex"):
        home = get_codex_home()
        stamps = tuple(p.stat().st_mtime_ns if p.exists() else None
                       for p in (home/"models_cache.json", home/"config.toml"))
        available = bool(find_codex_launcher())
        rows.extend(dict(r, available=available) for r in _codex(home, stamps))
    if backend in (None, "claude"):
        rows.extend(discover_claude_models())
    if backend in (None, "agy", "gemini"):
        rows.extend(discover_gemini_models())
    rows.extend(dict(id=b+"-default", backend=b, default=True) for b in ("script", "mock"))
    return [classify(r) for r in rows if not backend or r["backend"] == backend]


def catalog(state, backend=None):
    blocked = state.get("exhausted", {})
    for row in discover(backend):
        if row["id"] in blocked.get(row["backend"], []):
            row.update(available=False, quota_remaining=0)
        yield row


def select_model(rows, tier, backend=None):
    if backend == "gateway":
        match = next((r for r in rows if r["backend"] == backend and r["tier"] == tier
                      and r["available"]), None)
        if not match:
            raise SwarmValidationError("Gateway tier unavailable")
        return match
    if tier not in TIERS:
        raise SwarmValidationError("Expected low, medium or high")
    candidates = [m for m in rows if m["available"] and (m["backend"] == backend if backend
                  else m["backend"] not in ("mock", "script", "gateway"))]
    if not candidates:
        raise SwarmValidationError("No available model. Check launchers and quota or explicitly select --backend script.")
    return max(candidates, key=lambda m: (
        -abs(TIERS.index(tier)-TIERS.index(m["tier"])), m["freshness"], m["default"]))


def attributes(backend, model):
    row = next((r for r in discover(backend) if r["id"] == model), None)
    if not row and backend == "gateway":
        raise SwarmValidationError("Gateway workers use --tier instead of a model pin")
    row = row or classify(dict(id=model, backend=backend))
    return {"tier": row["tier"], "model_reasoning_effort": row["recommended_effort"]}

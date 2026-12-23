"""Opt-in local runner for read-only gateway turns. No credentials in project state."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from .base import BaseAdapter, make_turn_result


GATEWAY_TIERS = ("auto", "low", "medium", "high")
RECEIPT = re.compile(r"^\[reservation ([a-zA-Z0-9._-]{1,128}) · .+\]$")


class GatewayError(Exception):
    """A gateway call failed without switching to another backend."""


def _launcher() -> list[str]:
    config = Path.home() / ".config" / "swarm-it" / "gateway.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GatewayError(f"Configure a trusted read-only runner in {config}") from exc
    if not isinstance(data, dict) or set(data) != {"command"} or not isinstance(data["command"], str):
        raise GatewayError("Expected a single gateway command path in the user configuration")
    path = Path(data["command"])
    if not path.is_absolute() or not path.is_file():
        raise GatewayError("Gateway command must be an absolute path to an existing file")
    if os.name == "posix":
        for file in (config, path):
            info = file.stat()
            if info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
                raise GatewayError("Gateway command and config must be owner-controlled")
    if path.suffix.lower() == ".py":
        return [sys.executable, "-I", str(path)]
    if not os.access(path, os.X_OK) or path.suffix.lower() in (".cmd", ".bat", ".ps1"):
        raise GatewayError("Use an executable or a Python runner")
    return [str(path)]


def _call(args: list[str], task: str = "", *, timeout: float = 600) -> str:
    if os.environ.get("SWARM_IT_GATEWAY_CHILD"):
        raise GatewayError("A gateway worker cannot start another gateway call")
    command = _launcher()
    # Launch from the user's home, never from a checkout that might shadow
    # runner dependencies. Pass the approved worker directory explicitly.
    keep = ("HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL",
            "TEMP", "TMP", "TMPDIR", "PATH")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env["SWARM_IT_GATEWAY_CHILD"] = "1"
    try:
        proc = subprocess.run(
            [*command, *args], input=task, encoding="utf-8", capture_output=True,
            cwd=Path.home(), env=env, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise GatewayError("Gateway runner timed out") from exc
    except (OSError, UnicodeError) as exc:
        raise GatewayError("Could not run gateway command or read its UTF-8 response") from exc
    if proc.returncode:
        # The runner owns diagnostic sanitization. Never copy a stack trace,
        # intermediate tool output or a multiline diagnostic into project logs.
        lines = proc.stderr.strip().splitlines()
        reason = " " + lines[0][:240] if len(lines) == 1 else ""
        raise GatewayError(f"Gateway runner failed ({proc.returncode}).{reason}")
    return proc.stdout.strip()


def list_routes() -> dict[str, Any]:
    try:
        catalog = json.loads(_call(["--list"], timeout=45))
    except ValueError as exc:
        raise GatewayError("Invalid gateway catalog") from exc
    if not isinstance(catalog, dict) or not isinstance(catalog.get("data"), list):
        raise GatewayError("Expected a gateway catalog containing a data array")
    return catalog


def feedback(reservation: str, outcome: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", reservation) or outcome not in ("accepted", "rejected"):
        raise GatewayError("Supply a reservation ID and an accepted or rejected outcome")
    return _call(["--feedback", reservation, "--outcome", outcome], timeout=45)


def validate_task(task: str, tier: str) -> None:
    if tier not in GATEWAY_TIERS:
        raise GatewayError("Unknown gateway tier")
    if not isinstance(task, str) or not task.strip() or len(task) > 16384:
        raise GatewayError("Provide a nonempty task up to 16384 characters")


def run_task(root: Path, task: str, tier: str) -> dict[str, Any]:
    validate_task(task, tier)
    root = root.resolve()
    if not root.is_dir() or root in (Path(root.anchor), Path.home()):
        raise GatewayError("Select a specific, existing project directory")
    report = _call(["--tier", tier, "--cwd", str(root)], task)
    if not report:
        raise GatewayError("The gateway returned an empty report")
    result = {"ok": True, "tier": tier, "output": report}
    receipt = RECEIPT.fullmatch(report.splitlines()[-1])
    if receipt:
        result["reservation"] = receipt[1]
    return result


class GatewayAdapter(BaseAdapter):
    """Stateless worker. The dispatcher owns board updates."""

    backend_name = "gateway"

    def run_turn(self, req: dict[str, Any]) -> dict[str, Any]:
        member = req["member"]
        tier = member.get("tier")
        if member.get("model") != f"gateway/{tier}":
            raise GatewayError("The gateway route does not match the requested tier")
        result = run_task(Path(req["workspace_path"]), req["prompt"], tier)
        return make_turn_result(ok=True, output=result["output"])

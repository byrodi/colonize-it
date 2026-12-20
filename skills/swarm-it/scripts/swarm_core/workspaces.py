"""Git worktree and local clone ('branch') lifecycle management."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
import sys
import subprocess
from typing import Any

from .models import WORKSPACE_MODES, SwarmValidationError, validate_worker_name


def _isolated_path(state_dir: Path, mode: str, member_name: str) -> Path:
    """Derive the only allowed path, without following a redirected container or leaf."""
    validate_worker_name(member_name)
    if mode not in ("worktree", "branch"):
        raise SwarmValidationError(f"Unknown isolated workspace mode: {mode}")
    folder = "worktrees" if mode == "worktree" else "clones"
    expected = state_dir.absolute() / folder / member_name
    if expected.resolve() != expected or expected.is_symlink() or expected.parent.is_symlink():
        raise SwarmValidationError(f"Refusing redirected workspace path: {expected}")
    return expected


def validate_cleanup(*, workspace_dir: Path, state_dir: Path, member: dict[str, Any]) -> Path | None:
    """Validate persisted ownership before retiring a worker and again before removal."""
    mode = member.get("workspace_mode", "inherit")
    if mode == "inherit":
        return None
    target = _isolated_path(state_dir, mode, member.get("name", ""))
    stored = Path(member.get("workspace_path") or "")
    if stored != target or workspace_dir.resolve().is_relative_to(target):
        raise SwarmValidationError(f"Workspace path mismatch: expected {target}, got {stored}")
    if not target.exists():
        return target
    git_meta = target / ".git"
    if git_meta.resolve() != git_meta or not (git_meta.is_file() if mode == "worktree" else git_meta.is_dir()):
        raise SwarmValidationError(f"Missing or redirected Git metadata: {git_meta}")
    if mode == "worktree":
        listing = _run_git(["worktree", "list", "--porcelain", "-z"], workspace_dir)
        for record in listing.stdout.split("\0\0"):
            fields = record.split("\0")
            if Path(fields[0].removeprefix("worktree ")) == target:
                if any(f == "locked" or f.startswith("locked ") for f in fields):
                    raise SwarmValidationError(f"Cannot remove locked worktree: {target}")
                break
        else:
            raise SwarmValidationError(f"Unregistered worktree: {target}")
    return target


def _run_git(args: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Execute a git command in cwd and return CompletedProcess."""
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        stderr = (proc.stderr or proc.stdout or "").strip()
        raise SwarmValidationError(f"Git command failed ({' '.join(args)}): {stderr}")
    return proc


def _on_rm_error(func: Any, path: str, _exc_info: Any) -> None:
    """Clear read-only file attribute on Windows (e.g. .git/objects/pack) and retry removal."""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def rmtree_force(target: Path) -> None:
    """Force-delete a directory tree including read-only git packfiles on Windows."""
    if not target.exists():
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(str(target), onexc=_on_rm_error)
    else:
        shutil.rmtree(str(target), onerror=_on_rm_error)


def ensure_git_exclude(workspace_dir: Path, state_dir: Path) -> None:
    """Ensure .swarm-it/ is listed in .git/info/exclude when inside a git worktree."""
    git_dir = workspace_dir / ".git"
    if not git_dir.is_dir():
        return
    try:
        rel = state_dir.resolve().relative_to(workspace_dir.resolve())
    except ValueError:
        return
    rel_posix = f"/{rel.as_posix().rstrip('/')}/"
    exclude_file = git_dir / "info" / "exclude"
    exclude_file.parent.mkdir(parents=True, exist_ok=True)
    existing = ""
    if exclude_file.exists():
        existing = exclude_file.read_text(encoding="utf-8", errors="replace")
    lines = {line.strip() for line in existing.splitlines()}
    if rel_posix not in lines and rel_posix.lstrip("/") not in lines:
        prefix = "" if (not existing or existing.endswith("\n")) else "\n"
        with exclude_file.open("a", encoding="utf-8") as fh:
            fh.write(f"{prefix}{rel_posix}\n")


def ensure_git_repo_ready(workspace_dir: Path, state_dir: Path) -> None:
    """Ensure workspace_dir is an initialized git repository with a valid HEAD commit."""
    workspace_dir.mkdir(parents=True, exist_ok=True)
    inside = _run_git(["rev-parse", "--is-inside-work-tree"], cwd=workspace_dir, check=False)
    if inside.returncode != 0 or inside.stdout.strip().lower() != "true":
        _run_git(["init"], cwd=workspace_dir, check=True)

    ensure_git_exclude(workspace_dir, state_dir)

    head = _run_git(["rev-parse", "--verify", "HEAD"], cwd=workspace_dir, check=False)
    if head.returncode != 0:
        _run_git(
            ["commit", "--only", "--allow-empty", "-m", "Initialize workspace repository"],
            cwd=workspace_dir,
            check=True,
        )


def _task_branch(name: str) -> str:
    return f"swarm/{name}"


def provision_workspace(
    *,
    workspace_dir: Path,
    state_dir: Path,
    member_name: str,
    mode: str,
    inherit_path: Path | None = None,
) -> Path:
    """Create or resolve workspace path for a member ('inherit', 'worktree', or 'branch')."""
    if mode not in WORKSPACE_MODES:
        raise SwarmValidationError(
            f"Invalid workspace mode '{mode}'. Expected one of: {', '.join(WORKSPACE_MODES)}."
        )

    ws_root = workspace_dir.resolve()
    st_root = state_dir.resolve()
    ensure_git_exclude(ws_root, st_root)

    if mode == "inherit":
        return (inherit_path or ws_root).resolve()

    target = _isolated_path(state_dir, mode, member_name)
    ensure_git_repo_ready(ws_root, st_root)
    target.parent.mkdir(parents=True, exist_ok=True)

    if mode == "worktree":
        if target.exists():
            raise SwarmValidationError(f"Worktree already exists: {target}")
        _run_git(["worktree", "prune"], cwd=ws_root, check=False)

        branch_name = _task_branch(member_name)
        branch_check = _run_git(["rev-parse", "--verify", f"refs/heads/{branch_name}"], cwd=ws_root, check=False)
        if branch_check.returncode == 0:
            raise SwarmValidationError(f"Branch already exists: {branch_name}")
        branch_flag = "-b"
        _run_git(
            ["worktree", "add", branch_flag, branch_name, str(target), "HEAD"],
            cwd=ws_root,
            check=True,
        )
        return target

    # mode == "branch"
    if target.exists():
        raise SwarmValidationError(f"Clone already exists: {target}")
    _run_git(["clone", "--local", str(ws_root), str(target)], cwd=ws_root, check=True)
    _run_git(["checkout", "-B", _task_branch(member_name)], cwd=target, check=True)
    return target


def cleanup_workspace(*, workspace_dir: Path, state_dir: Path, member: dict[str, Any]) -> None:
    """Permanently delete a member's Git worktree or 'branch' clone on retirement."""
    target = validate_cleanup(workspace_dir=workspace_dir, state_dir=state_dir, member=member)
    if target is None or not target.exists():
        return

    mode = member["workspace_mode"]
    ws_root = workspace_dir.resolve()

    if mode == "worktree":
        # A Git refusal must not fall through to recursive deletion.
        _run_git(["worktree", "remove", "--force", str(target)], cwd=ws_root)
        _run_git(["branch", "-D", _task_branch(member["name"])], cwd=ws_root, check=False)
    else:
        rmtree_force(target)

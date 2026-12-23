"""Command-line interface for swarm_core (`python -m swarm_core ...`)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adapters.gateway_adapter import GATEWAY_TIERS, GatewayError
from swarm_core import quick
from swarm_core.engine import SwarmEngine
from swarm_core.models import WORKER_ROLES, WORKSPACE_MODES, SwarmError
from swarm_core.server import run_server


def _default_workspace() -> str:
    return os.environ.get("SWARM_IT_WORKSPACE") or os.getcwd()


def _default_member() -> str:
    return os.environ.get("SWARM_IT_MEMBER") or "coordinator"


def _emit(payload: Any, as_json: bool, formatter: Any = None) -> None:
    if as_json or formatter is None:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        formatter(payload)


def _format_status(data: dict[str, Any]) -> None:
    done_tag = " [DONE]" if data.get("done") else ""
    print(f"Swarm: {data.get('title')}{done_tag}")
    print(f"Workspace: {data.get('workspace')}")
    print(f"Board Head: #{data.get('head_seq')} | UI: {data.get('open_comms')}")
    sectors = ", ".join(
        f"#{c['name']}" + (" (archived)" if c.get("archived") else f" ({len(c.get('subscribers', []))})")
        for c in data.get("sectors", [])
    )
    print(f"Sectors: {sectors}")
    print("Members:")
    for m in data.get("members", []):
        err = f" | ERROR: {m['error']}" if m.get("error") else ""
        snippet = f" | #{m['last_seq']}: {m['last_snippet'][:60]}" if m.get("last_seq") else ""
        print(
            f"  @{m['name']} [{m['role']}] state={m['state']} model={m['backend']}:{m['model']} "
            f"ws={m['workspace_mode']} cursor=#{m['cursor']}{snippet}{err}"
        )


def _format_posts(data: dict[str, Any]) -> None:
    posts = data.get("posts", [])
    if not posts:
        print(f"(No messages; head_seq=#{data.get('head_seq', 0)}, cursor=#{data.get('cursor', 0)})")
        return
    for p in posts:
        badges = []
        if p.get("is_done"):
            badges.append("[done]")
        if p.get("is_stall"):
            badges.append("[blocked]")
        if p.get("direct_to"):
            badges.append(f"[direct->@{p['direct_to']}]")
        b_str = (" " + " ".join(badges)) if badges else ""
        print(f"#{p['seq']} [{p['ts']}] @{p['sender']} in #{p['sector']}{b_str}:")
        print(f"  {p['text']}")


def build_parser() -> argparse.ArgumentParser:
    root_common = argparse.ArgumentParser(add_help=False)
    root_common.add_argument(
        "--workspace",
        "-w",
        default=_default_workspace(),
        help="Target swarm workspace directory (default: SWARM_IT_WORKSPACE or cwd).",
    )
    root_common.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Emit machine-readable JSON output.",
    )

    sub_common = argparse.ArgumentParser(add_help=False)
    sub_common.add_argument(
        "--workspace",
        "-w",
        default=argparse.SUPPRESS,
        help="Target swarm workspace directory.",
    )
    sub_common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit machine-readable JSON output.",
    )

    parser = argparse.ArgumentParser(
        prog="swarm",
        description="Universal multi-harness local swarm orchestration engine and CLI.",
        parents=[root_common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    quick.add_arguments(sub.add_parser(
        "quick", parents=[sub_common], help="Run read-only gateway tasks from stdin without a board."
    ))

    # init
    p_init = sub.add_parser("init", parents=[sub_common], help="Initialize .swarm-it/ state in workspace.")
    p_init.add_argument("--title", help="Optional initial swarm title.")

    # status
    sub.add_parser("status", parents=[sub_common], help="Show swarm roster, sectors, and board head.")

    # title
    p_title = sub.add_parser("title", parents=[sub_common], help="Set swarm title (coordinator-only).")
    p_title.add_argument("title_pos", nargs="?", help="New swarm title.")
    p_title.add_argument("--title", dest="title_opt", help="New swarm title.")
    p_title.add_argument("--caller", default=_default_member(), help="Caller identity.")

    # models
    p_models = sub.add_parser("models", parents=[sub_common], help="List available models across backends.")
    p_models.add_argument("--all", action="store_true", help="Include all supported models.")
    p_models.add_argument("--backend", help="Filter models by backend.")

    # add
    p_add = sub.add_parser("add", parents=[sub_common], help="Add a worker or numbered worker group.")
    p_add.add_argument("name_pos", nargs="?", help="Worker roster name (or base name with --n/--task).")
    p_add.add_argument("--name", dest="name_opt", help="Worker roster name.")
    p_add.add_argument("brief_pos", nargs="?", help="Worker public brief.")
    p_add.add_argument("--brief", "-b", dest="brief_opt", help="Worker public brief.")
    p_add.add_argument("--role", help=f"Role override ({', '.join(WORKER_ROLES)}).")
    p_add.add_argument("--backend", help="Execution backend (codex, agy, gemini, claude, gateway, script, mock).")
    p_add.add_argument("--brief-file")
    p_add.add_argument("--brief-stdin", "--stdin", action="store_true")
    p_add.add_argument("--tier", choices=GATEWAY_TIERS, help="Capability level (auto is gateway-only).")
    p_add.add_argument("--model", "-m", help="Model ID to pin worker to.")
    p_add.add_argument(
        "--workspace-mode",
        "--mode",
        dest="workspace_mode",
        default="inherit",
        choices=WORKSPACE_MODES,
        help="Workspace isolation mode.",
    )
    p_add.add_argument("--fork", help="Fork conversation history from an existing member or 'coordinator'.")
    p_add.add_argument("--n", type=int, help="Spawn homogeneous copies <name>-1..<name>-<n>.")
    p_add.add_argument("--task", "--tasks", dest="tasks", action="append", help="Per-worker task slice (repeatable).")
    p_add.add_argument("--sector", "--sectors", dest="sectors", action="append", help="Sector subscription(s).")
    p_add.add_argument("--caller", default=_default_member(), help="Caller adding the worker.")
    p_add.add_argument("--no-auto-start", action="store_true", help="Do not trigger initial turn immediately.")
    p_add.add_argument("--wait", action="store_true", help="Run initial turn synchronously before exiting.")
    p_add.add_argument("--timeout", type=float, default=300.0, help="Wait timeout in seconds when --wait is used.")

    # model
    p_model = sub.add_parser("model", parents=[sub_common], help="Switch model of a waiting/stopped member or self.")
    p_model.add_argument("name_pos", nargs="?", help="Target member name (defaults to caller).")
    p_model.add_argument("--name", dest="name_opt", help="Target member name.")
    p_model.add_argument("--tier", choices=GATEWAY_TIERS, help="Capability level (auto is gateway-only).")
    p_model.add_argument("--model", "-m", help="New model ID (omit to inherit caller's model).")
    p_model.add_argument("--backend", help="Optional backend switch.")
    p_model.add_argument("--caller", default=_default_member(), help="Caller performing the switch.")

    # remove
    p_remove = sub.add_parser("remove", parents=[sub_common], help="Permanently remove a worker or numbered group.")
    p_remove.add_argument("name_pos", nargs="?", help="Worker name or group prefix.")
    p_remove.add_argument("--name", dest="name_opt", help="Worker name or group prefix.")
    p_remove.add_argument("--caller", default=_default_member(), help="Caller removing the member.")

    # sector
    p_chan = sub.add_parser("sector", parents=[sub_common], help="Manage board sectors.")
    p_chan.add_argument("op", choices=["create", "subscribe", "unsubscribe", "list", "archive"], help="Sector operation.")
    p_chan.add_argument("sector_pos", nargs="?", help="Sector name.")
    p_chan.add_argument("--sector", "-c", dest="sector_opt", help="Sector name.")
    p_chan.add_argument("--name", "--member", dest="member_name", help="Member name(s), comma-separated.")
    p_chan.add_argument("--topic", default="", help="Topic when creating a sector.")
    p_chan.add_argument("--caller", default=_default_member(), help="Caller identity.")

    # plan
    p_plan = sub.add_parser("plan", parents=[sub_common], help="View or update Overview plan.json.")
    p_plan.add_argument("--goal-title", help="High-level goal title.")
    p_plan.add_argument("--goal-line", help="Goal summary line.")
    p_plan.add_argument("--plan-file", "--json-file", dest="file", help="Path to JSON file containing plan object.")
    p_plan.add_argument("--stdin", action="store_true")
    p_plan.add_argument("--data", help="Inline JSON string containing plan fields.")
    p_plan.add_argument("--caller", default=_default_member(), help="Caller identity.")

    # post
    p_post = sub.add_parser("post", parents=[sub_common], help="Post a message to the swarm board.")
    p_post.add_argument("--text-file")
    p_post.add_argument("--stdin", action="store_true")
    p_post.add_argument("text_pos", nargs="?", help="Message text.")
    p_post.add_argument("--text", "-t", dest="text_opt", help="Message text.")
    p_post.add_argument("--sender", "-s", default=_default_member(), help="Sender member name.")
    p_post.add_argument("--sector", "-c", default="main", help="Target sector (default: main).")
    p_post.add_argument("--direct-to", help="Optional direct_to member recipient.")
    p_post.add_argument("--wait", action="store_true", help="Dispatch woken recipients synchronously before exiting.")
    p_post.add_argument("--timeout", type=float, default=300.0, help="Wait timeout when --wait is set.")

    # read
    p_read = sub.add_parser("read", parents=[sub_common], help="Read messages from the swarm board.")
    p_read.add_argument("--since", type=int, default=0, help="Return messages strictly after this seq.")
    p_read.add_argument("--sector", "-c", help="Specific sector or '*' for all.")
    p_read.add_argument("--viewer", "-v", default=_default_member(), help="Viewer member name.")
    p_read.add_argument("--no-advance", action="store_true", help="Do not advance viewer's cursor.")
    p_read.add_argument("--limit", type=int, help="Maximum messages to return.")

    # wait
    p_wait = sub.add_parser("wait", parents=[sub_common], help="Zero-token wait until addressed on the board.")
    p_wait.add_argument("--since", type=int, required=False, default=0, help="Highest seq already read.")
    p_wait.add_argument(
        "--mentions-only",
        dest="mentions_only",
        action="store_true",
        default=True,
        help="Wake only on @mentions, @all, or @#sector (default).",
    )
    p_wait.add_argument(
        "--no-mentions-only",
        "--any",
        dest="mentions_only",
        action="store_false",
        help="Wake on any post in subscribed sectors + main.",
    )
    p_wait.add_argument("--viewer", "-v", default=_default_member(), help="Waiting member name.")
    p_wait.add_argument("--timeout", type=float, default=30.0, help="Timeout in seconds.")

    # transcript
    p_tr = sub.add_parser("transcript", parents=[sub_common], help="Read a member's turn transcript.")
    p_tr.add_argument("name_pos", nargs="?", help="Member name.")
    p_tr.add_argument("--name", dest="name_opt", help="Member name.")
    p_tr.add_argument("--full", action="store_true", help="Read full transcript_full.jsonl.")
    p_tr.add_argument("--limit", type=int, help="Show only the last N entries.")

    # direct-message
    p_dm = sub.add_parser("direct-message", parents=[sub_common], help="Send private direct message to a member.")
    p_dm.add_argument("name_pos", nargs="?", help="Recipient member name.")
    p_dm.add_argument("text_pos", nargs="?", help="Direct message text.")
    p_dm.add_argument("--name", dest="name_opt", help="Recipient member name.")
    p_dm.add_argument("--text", "-t", dest="text_opt", help="Direct message text.")
    p_dm.add_argument("--sender", default=_default_member(), help="Sender name.")
    p_dm.add_argument("--stdin", action="store_true")
    p_dm.add_argument("--text-file")
    p_dm.add_argument("--wait", action="store_true", help="Dispatch recipient turn synchronously before exiting.")
    p_dm.add_argument("--timeout", type=float, default=300.0, help="Wait timeout when --wait is set.")

    # run-wave
    p_wave = sub.add_parser("run-wave", parents=[sub_common], help="Dispatch pending worker turns and wait for settle.")
    p_wave.add_argument("--member", help="Optional single member name to run.")
    p_wave.add_argument("--timeout", type=float, default=300.0, help="Maximum wait time in seconds.")

    # serve
    p_serve = sub.add_parser("serve", parents=[sub_common], help="Start localhost HTTP + SSE Swarm UI server.")
    for dispatch in (p_serve, p_wave, p_add, p_post, p_dm):
        dispatch.add_argument(
            "--codex-full-access-for", action="append", default=[], metavar="NAME",
            help="Disable the Codex sandbox for this exact member in this process only. "
                 "Repeat for multiple trusted members. Requires --wait on add/post/dm.",
        )
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    p_serve.add_argument("--port", "-p", type=int, default=8765, help="Bind port (default: 8765).")
    p_serve.add_argument("--no-auto-dispatch", action="store_true", help="Disable automatic background worker dispatch.")
    p_serve.add_argument("--stall-interval", type=float, default=0.0, help="Enable built-in stall monitor interval in seconds.")

    return parser


def read_input(path, stdin):
    if path and stdin:
        raise SwarmError("Choose either a file or stdin")
    if path:
        return Path(path).read_text(encoding="utf-8-sig")
    return sys.stdin.buffer.read().decode("utf-8-sig").replace("\r\n", "\n") if stdin else None


def _check_dispatch(engine: SwarmEngine, timeout: float) -> None:
    if not engine.dispatcher.wait_for_idle(timeout=timeout):
        raise SwarmError(f"Dispatch timed out after {timeout:g}s")
    errors = engine.dispatcher.errors()
    if errors:
        raise SwarmError(", ".join(f"@{name}: {error}" for name, error in errors.items()))


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    workspace_dir = Path(args.workspace).expanduser().resolve()
    # Worker processes inherit the owning engine's state directory. Never
    # redirect a CLI invocation targeting a different project to that board.
    owner = os.environ.get("SWARM_IT_WORKSPACE")
    state_dir = None
    if owner and Path(owner).expanduser().resolve() == workspace_dir:
        state_dir = os.environ.get("SWARM_IT_STATE_DIR") or None
    as_json = bool(args.json)
    cmd = args.command
    trusted = tuple(getattr(args, "codex_full_access_for", ()))
    if trusted and cmd not in ("serve", "run-wave") and not getattr(args, "wait", False):
        parser.error("--codex-full-access-for requires serve, run-wave or --wait")
    if trusted and getattr(args, "no_auto_dispatch", False):
        parser.error("--codex-full-access-for requires auto dispatch")

    if cmd == "serve":
        run_server(
            workspace_dir=workspace_dir,
            host=args.host,
            port=args.port,
            auto_dispatch=not args.no_auto_dispatch,
            stall_interval=args.stall_interval,
            codex_full_access_for=trusted,
            state_dir=state_dir,
        )
        return 0

    needs_dispatch = cmd == "run-wave" or bool(getattr(args, "wait", False))
    try:
        if cmd == "quick":
            return quick.run(args, workspace_dir)

        with SwarmEngine(workspace_dir=workspace_dir, state_dir=state_dir, auto_dispatch=needs_dispatch,
                            codex_full_access_for=trusted) as engine:
            if cmd == "init":
                if args.title:
                    engine.swarm("title", caller="coordinator", title=args.title)
                status = engine.swarm("status")
                _emit({"ok": True, "status": status}, as_json, lambda d: _format_status(d["status"]))
                return 0

            if cmd == "status":
                status = engine.swarm("status")
                _emit(status, as_json, _format_status)
                return 0

            if cmd == "title":
                new_title = args.title_opt or args.title_pos or ""
                res = engine.swarm("title", caller=args.caller, title=new_title)
                _emit(res, as_json, lambda d: print(f"Title set to: {d['title']}"))
                return 0

            if cmd == "models":
                res = engine.swarm("models", all=args.all, backend=args.backend)
                _emit(
                    res,
                    as_json,
                    lambda d: print(
                        "\n".join(
                            f"{m['id']:22s} tier={m['tier']} available={m['available']} backend={m['backend']:8s} default={str(m['default']):5s} ({m['name']})"
                            for m in d["models"]
                        )
                    ),
                )
                return 0

            if cmd == "add":
                name = args.name_opt or args.name_pos or ""
                brief = read_input(args.brief_file, args.brief_stdin) or args.brief_opt or args.brief_pos or ""
                flat_sectors: list[str] | None = None
                if args.sectors:
                    flat_sectors = [part.strip() for item in args.sectors for part in item.split(",") if part.strip()]
                res = engine.swarm(
                    "add",
                    caller=args.caller,
                    name=name,
                    brief=brief,
                    role=args.role,
                    backend=args.backend,
                    model=args.model, tier=args.tier,
                    workspace=args.workspace_mode,
                    fork=args.fork,
                    n=args.n,
                    tasks=args.tasks,
                    sectors=flat_sectors,
                    auto_start=not args.no_auto_start,
                )
                if args.wait and not args.no_auto_start:
                    _check_dispatch(engine, args.timeout)
                _emit(
                    res,
                    as_json,
                    lambda d: print(
                        "Added: " + ", ".join(f"@{m['name']} ({m['backend']}:{m['model']})" for m in d["added"])
                    ),
                )
                return 0

            if cmd == "model":
                name = args.name_opt or args.name_pos
                res = engine.swarm(
                    "model",
                    caller=args.caller,
                    name=name,
                    model=args.model, tier=args.tier,
                    backend=args.backend,
                )
                _emit(
                    res,
                    as_json,
                    lambda d: print(
                        f"@{d['member']['name']} now on {d['member']['backend']}:{d['member']['model']}"
                    ),
                )
                return 0

            if cmd == "remove":
                name = args.name_opt or args.name_pos or ""
                res = engine.swarm("remove", caller=args.caller, name=name)
                _emit(res, as_json, lambda d: print("Removed: " + ", ".join(f"@{n}" for n in d["removed"])))
                return 0

            if cmd == "sector":
                ch = args.sector_opt or args.sector_pos
                res = engine.swarm(
                    "sector",
                    caller=args.caller,
                    op=args.op,
                    sector=ch,
                    name=args.member_name,
                    topic=args.topic,
                )
                _emit(res, as_json)
                return 0

            if cmd == "plan":
                if not any([args.goal_title, args.goal_line, args.file, args.data, args.stdin]):
                    current = engine.get_plan()
                    _emit({"ok": True, "plan": current}, as_json)
                    return 0
                payload: dict[str, Any] = {}
                if args.file or args.stdin:
                    payload.update(json.loads(read_input(args.file, args.stdin)))
                if args.data:
                    payload.update(json.loads(args.data))
                if args.goal_title is not None or args.goal_line is not None:
                    existing_goal = payload.get("goal") if isinstance(payload.get("goal"), dict) else {}
                    cur_plan = engine.get_plan()
                    payload["goal"] = {
                        "title": args.goal_title if args.goal_title is not None else existing_goal.get("title", cur_plan["goal"]["title"]),
                        "line": args.goal_line if args.goal_line is not None else existing_goal.get("line", cur_plan["goal"]["line"]),
                    }
                res = engine.swarm("plan", caller=args.caller, **payload)
                _emit(res, as_json)
                return 0

            if cmd == "post":
                text = read_input(args.text_file, args.stdin) or args.text_opt or args.text_pos or ""
                res = engine.post_message(
                    text=text,
                    sender=args.sender,
                    sector=args.sector,
                    direct_to=args.direct_to,
                )
                if args.wait:
                    _check_dispatch(engine, args.timeout)
                _emit(
                    res,
                    as_json,
                    lambda d: print(f"Posted #{d['post']['seq']} in #{d['post']['sector']} as @{d['post']['sender']}"),
                )
                return 0

            if cmd == "read":
                res = engine.read_comms(
                    since=args.since,
                    sector=args.sector,
                    viewer=args.viewer,
                    advance_cursor=not args.no_advance,
                    limit=args.limit,
                )
                _emit(res, as_json, _format_posts)
                return 0

            if cmd == "wait":
                res = engine.swarm_wait(
                    since=args.since,
                    mentions_only=args.mentions_only,
                    viewer=args.viewer,
                    timeout=args.timeout,
                )
                _emit(res, as_json, _format_posts)
                return 0

            if cmd == "transcript":
                name = args.name_opt or args.name_pos or ""
                entries = engine.get_transcript(name, full=args.full)
                if args.limit and args.limit > 0:
                    entries = entries[-args.limit :]
                _emit({"ok": True, "member": name, "full": args.full, "entries": entries}, as_json)
                return 0

            if cmd == "direct-message":
                name = args.name_opt or args.name_pos or ""
                text = read_input(args.text_file, args.stdin) or args.text_opt or args.text_pos or ""
                res = engine.send_direct_message(name, text=text, sender=args.sender)
                if args.wait:
                    _check_dispatch(engine, args.timeout)
                _emit(res, as_json)
                return 0

            if cmd == "run-wave":
                res = engine.run_wave(member_name=args.member, timeout=args.timeout)
                _emit(res, as_json, lambda d: _format_status(d["status"]))
                if not res["ok"] and not as_json:
                    print(res["errors"] or "Dispatch timed out", file=sys.stderr)
                return 0 if res["ok"] else 1

    except (SwarmError, GatewayError) as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        else:
            print(f"Unexpected error ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

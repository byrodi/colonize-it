"""Single-turn assignments without a project, dispatcher or board."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from adapters.gateway_adapter import (
    GATEWAY_TIERS, GatewayError, feedback, list_routes, run_task, validate_task,
)


def add_arguments(parser):
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--batch", action="store_true", help="Read a JSON array of task objects on stdin.")
    mode.add_argument("--list", action="store_true", help="Show the gateway catalog.")
    mode.add_argument("--feedback", metavar="ID", help="Rate a verified reservation.")
    parser.add_argument("--outcome", choices=("accepted", "rejected"))
    parser.add_argument("--cwd", type=Path, help="Approved project directory (defaults to --workspace).")
    parser.add_argument("--tier", choices=GATEWAY_TIERS, default="auto")
    parser.add_argument("--jobs", type=int, choices=range(1, 9), help="Parallel batch slots (default 2).")


def _batch(root, payload, tier, jobs):
    tasks = json.loads(payload)
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 32:
        raise GatewayError("Supply an array of 1 to 32 tasks")
    # Validate all jobs before handing any work to the gateway.
    for item in tasks:
        if not isinstance(item, dict) or item.keys() - {"task", "tier"}:
            raise GatewayError("Each item requires a task and an optional tier")
        validate_task(item.get("task"), item.get("tier", tier))

    def submit(item):
        requested = item.get("tier", tier)
        try:
            return run_task(root, item["task"], requested)
        except GatewayError as exc:
            return {"ok": False, "tier": requested, "error": str(exc)}

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(submit, tasks))
    return {"ok": all(x["ok"] for x in results), "results": results}


def run(args, workspace):
    if args.jobs is not None and not args.batch:
        raise GatewayError("--jobs requires --batch")
    if (args.feedback is None) != (args.outcome is None):
        raise GatewayError("Use --feedback and --outcome together")
    if args.list:
        print(json.dumps(list_routes(), ensure_ascii=False))
        return 0
    if args.feedback is not None:
        report = feedback(args.feedback, args.outcome)
        result = {"ok": True, "output": report or "Feedback recorded."}
    else:
        root = args.cwd.expanduser() if args.cwd else workspace
        payload = sys.stdin.buffer.read(1_048_577)
        if len(payload) > 1_048_576:
            raise GatewayError("Input exceeds 1 MiB")
        text = payload.decode("utf-8-sig")
        result = (_batch(root, text, args.tier, args.jobs or 2) if args.batch
                  else run_task(root, text, args.tier))
    if args.json or args.batch:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result["output"])
    return 0 if result["ok"] else 1

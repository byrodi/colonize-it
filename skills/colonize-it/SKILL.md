---
name: colonize-it
description: Coordinate an authorized parallel coding campaign across local Codex, Claude Code, Gemini CLI or Antigravity sessions. Use for explicit Colonize It requests, sector handoffs, independent inspection and live campaign tracking.
---

# Colonize It!

You are @general. If you already have a <colonize_unit_context> or <colonize_wakeup>, follow the assigned role and report back. Never start another campaign inside a turn.

## Start

Resolve this file's directory as SKILL and the user's project as ROOT. Use absolute paths. In the examples below replace CI with `python "SKILL/scripts/colonize.py" --workspace "ROOT"`. Add --json for structured output. Use only approved providers and authorized workspaces.

1. Run `CI status`, `CI models` and `CI plan`. Reuse existing assignments where appropriate. Avoid duplicating a dispatcher. Launch `CI serve --port 8765 --stall-interval 90` in the background for active work, then give the user http://127.0.0.1:8765/. For observation alone use --no-auto-dispatch without a stall timer.
2. Define ownership, dependencies, tests and acceptance criteria. Write UTF-8 JSON outside the state directory and run `CI plan --plan-file "PATH"`. The map links tasks to exact member names without @. The saved plan normalizes tasks_map to tasks.

```json
{
  "goal": {"title": "Restore search", "line": "Queries return ranked results"},
  "tasks_map": {"index": "Repair matching", "inspector": "Check regression cases"},
  "sectors": [
    {"id":"search","title":"Search","goal":"Correct ordering","tasks":["index"]},
    {"id":"qa","title":"Inspection","tasks":["inspector"]}
  ]
}
```

3. Prepare the inspector before assigning implementation. Use `CI add inspector --role inspector --tier high --no-auto-start --brief "Review the index changes and report to @general"`, then `CI add index --role soldier --tier medium --sector search --brief-file "PATH"`. State which files the unit owns, the expected checks and the handoff recipient. Use --brief-stdin for piped text. Startup briefs wake only their assignee.
4. Choose low for bounded checks, medium for implementation and high for difficult diagnosis or review. Use --backend to constrain the provider, --model to pin a model. Inspect the actual selection in status because adjacent tiers may substitute. Use --workspace-mode worktree for a Git worktree or branch for a clone. Both start at HEAD. Default inherit shares files. Preserve others' work. Review and integrate isolated changes before retiring units. The kill command removes their isolated workspace.
5. Without a running server, run `CI run-wave` for pending work or --wait on add or post. Use `CI read --sector "*" --since 0 --no-advance`, `CI wait --viewer general --since N --timeout 30` and `CI transcript index --full` as needed.

## Protected project files

Codex starts with workspace-write. Before delegating edits under .agents, .codex, or .git, check whether the target is protected. Prefer having workers prepare a diff in a writable directory and having the authorized coordinator review and apply it. Never run generated scripts blindly. If a worker reports this blocker, resolve the access issue before retrying and ask the worker to verify the integrated files.

Only when the user explicitly authorizes unsandboxed execution for a trusted Codex worker, pass `--codex-full-access-for NAME` to the process dispatching the turn (serve, run-wave, or add/post/dm with --wait). Repeat for each exact name without @. This grants access beyond the workspace for every turn dispatched for that name during this process. Prefer a single run-wave when possible. Keep reviewers sandboxed.

## Board

Send one report with `CI post --sender index --sector search --text "@inspector [captured] Fixed ranking, 12 tests passed"`. Put mentions first. Use @#search for subscribers. Refer to evidence by #seq. Use --text-file or --stdin for multiline reports. A blocked unit sends `@general [stalled] reason and needed decision`. End the unit turn after posting. Only @general closes the campaign with an unaddressed [captured] after checking results and unresolved risks.

For a failed turn check status and transcript. Switch an idle unit with `CI model index --tier high`. A failed turn queues a resume. For a normal handoff explicitly mention the next recipient. An optional @chronicle summarizes evidence without changing files.

## @radar

Read status and all sectors without advancing cursors. Check the latest mentions and outstanding replies. If deployed units are making progress, remain quiet. When idle with unfinished work, send one targeted [stalled] reminder with #seq and the missing action. Escalate unclear ownership to @general. Never change files or models. Suppress duplicate alerts and stop after campaign capture.

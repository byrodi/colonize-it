# Project mode

1. Run `SI status`, `SI models` and `SI plan`. Reuse existing assignments where appropriate. Avoid duplicating a dispatcher. Launch `SI serve --port 8765 --stall-interval 90` in the background for active work, then give the user http://127.0.0.1:8765/. For observation alone use --no-auto-dispatch without a stall timer.
2. Define ownership, dependencies, tests and acceptance criteria. Write UTF-8 JSON outside the state directory and run `SI plan --plan-file "PATH"`. Each sector appears as a thread on the Overview map. Its tasks link to exact member names without @. A [ready] handoff to a member with the reviewer role reveals extra terrain and marks the task in review. A [done] report completes it. The saved plan normalizes tasks_map to tasks.

```json
{
  "goal": {"title": "Restore search", "line": "Queries return ranked results"},
  "tasks_map": {"index": "Repair matching", "reviewer": "Check regression cases"},
  "sectors": [
    {"id":"search","title":"Search","goal":"Correct ordering","tasks":["index"]},
    {"id":"qa","title":"Review","tasks":["reviewer"]}
  ]
}
```

3. Prepare the reviewer before assigning implementation. Use `SI add reviewer --role reviewer --tier high --no-auto-start --brief "Review the index changes and report to @coordinator"`, then `SI add index --role worker --tier medium --sector search --brief-file "PATH"`. State which files the worker owns, the expected checks and the handoff recipient. Use --brief-stdin for piped text. Startup briefs wake only their assignee.
4. Constrain providers with --backend. Standard CLI workers support --model pins and may substitute adjacent tiers for tier requests. Check the selection in status. With a gateway-only policy, explicitly pass --backend gateway on every add. See Gateway workers below. Use --workspace-mode worktree for a Git worktree or branch for a clone. Both start at HEAD. Default inherit shares files. Preserve others' work. Review and integrate isolated changes before removing workers. The remove command removes their isolated workspace.
5. Without a running server, run `SI run-wave` for pending work or --wait on add or post. Use `SI read --sector "*" --since 0 --no-advance`, `SI wait --viewer coordinator --since N --timeout 30` and `SI transcript index --full` as needed.

## Gateway workers

For a read-only project turn, use `SI add scout --backend gateway --tier auto --brief-stdin --wait`. Pass a self-contained assignment. Follow-up turns receive fresh addressed messages. The gateway gets no forked history or background board traffic from the dispatcher. Its tools may still see files under the workspace, including project state. Use Quick in a narrower directory when that matters.

The dispatcher posts a fixed notice to @coordinator. Inspect `SI transcript scout --full --limit 1` for the report. The notice confirms delivery only. Verify the result before integration or feedback. To change the minimum, run `SI model scout --tier medium`. The backend stays pinned. Explicitly changing backends may expose context to other providers and requires authorization.

## Protected project files

Standard Codex project workers start with workspace-write. Before delegating edits under .agents, .codex, or .git, check whether the target is protected. Prefer having workers prepare a diff in a writable directory and having the authorized coordinator review and apply it. Never run generated scripts blindly. If a worker reports this blocker, resolve the access issue before retrying and ask the worker to verify the integrated files.

Only when the user explicitly authorizes unsandboxed execution for a trusted Codex worker, pass `--codex-full-access-for NAME` to the process dispatching the turn (serve, run-wave, or add/post/dm with --wait). Repeat for each exact name without @. This grants access beyond the workspace for every turn dispatched for that name during this process. Prefer a single run-wave when possible. Keep reviewers sandboxed.

## Board

Send one report with `SI post --sender index --sector search --text "@reviewer [ready] Fixed ranking, 12 tests passed"`. Put mentions first. Use @#search for subscribers. Refer to evidence by #seq. Use --text-file or --stdin for multiline reports. A blocked worker sends `@coordinator [blocked] reason and needed decision`. End the worker turn after posting. Only @coordinator closes the project with an unaddressed [done] after checking results and unresolved risks.

A failed turn leaves the member stopped. Check status and transcript, then send a new assignment or switch models with `SI model index --tier high` to queue a retry. For a normal handoff explicitly mention the next recipient. An optional @reporter summarizes evidence without changing files.

## @monitor

Read status and all sectors without advancing cursors. Check the latest mentions and outstanding replies. If active workers are making progress, remain quiet. When idle with unfinished work, send one targeted [blocked] reminder with #seq and the missing action. Escalate unclear ownership to @coordinator. Never change files or models. Suppress duplicate alerts and stop after project completion.

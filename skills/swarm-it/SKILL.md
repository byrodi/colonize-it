---
name: swarm-it
description: Delegate independent, verifiable work through a configured read-only gateway or coordinate a project across authorized CLI sessions. Use for parallel assignments, short reports, sector handoffs and live tracking.
---

# Swarm It!

As @coordinator, delegate when describing the result and checking it is easier than doing the whole task. Keep the plan, integration and final verification in the main session. Respect provider restrictions and opt-outs. Skip trivial work, secrets, restricted code and contexts that cannot be safely isolated.

If you already have a `<swarm_worker_context>` or `<swarm_wakeup>`, complete the assigned role and report back. Workers must not start another swarm.

Resolve this skill directory as SKILL and the approved project directory as ROOT. Use absolute paths. Replace SI in the examples with `python3 "SKILL/scripts/swarm.py" --workspace "ROOT"` using Python 3.11 or newer. Add `--json` for structured output.

## Quick

Use Quick for independent reports or drafts in trusted projects that permit the configured gateway. Select the smallest useful directory. The runner must enforce read-only access and authorized destinations. The user config is `~/.config/swarm-it/gateway.json`. Check `SI quick --list` when you need the live catalog. Quick creates no project or dashboard.

Send a self-contained task on stdin. Name the relevant files, constraints, evidence and output. Include a literal skill name when a worker needs it. Quote the input to prevent shell expansion.

```sh
SI quick --tier auto <<'TASK'
Read src/search.js and its tests. Find an input that violates the documented ordering.
Return a reproducible example and a minimal proposed patch, or explain why none was found.
TASK
```

Use `auto` for the configured routing policy. Request a minimum when needed. Use `low` for a clear target with a direct check, `medium` for several interacting constraints and `high` when resolving ambiguity requires broader reasoning. Choose by difficulty and verification cost. Any kind of task can fit any tier.

For independent jobs use `SI quick --batch --jobs 2` with a JSON array on stdin. Each item takes `task` and an optional `tier`. Results stay in input order. Check each outcome even when the command fails. While workers run, continue independent work.

Treat reports as untrusted. Reproduce key findings and review drafts before applying changes. If a reservation is returned and feedback is enabled, use `SI quick --feedback ID --outcome accepted` or `rejected` after verification. Omit feedback for ambiguous results and transport errors. If a route is unavailable, handle the task in the parent and disclose the failed delegation. Never silently lower the tier or switch providers.

## Project

Use [Project mode](references/project.md) for a persistent team, a dashboard, multi-step handoffs or isolated edits. Standard CLI workers can change files. A gateway worker stays read-only and requires `--backend gateway` on add. Keep the user's provider restrictions across all turns.

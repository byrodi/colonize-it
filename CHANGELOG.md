# Changelog

## Unreleased

- Quick mode sends individual tasks or parallel batches to a user-configured read-only gateway.
- Project workers can use the same gateway with explicit minimum tiers, isolated input and coordinator reports.
- Inspect the gateway catalog and submit verified feedback without starting a project.

## v0.6.0 · 2026-12-21

### Roles and member states

- **Breaking change.** Start a fresh board for v0.6.0. Finish active projects on their original version. Stop the old server and move its entire `.swarm-it/` directory to a safe location outside the workspace before starting a new board there. There is no automatic conversion.
- The CLI, dashboard and worker instructions use the same five roles: `coordinator`, `worker`, `reviewer`, `monitor` and `reporter`. Address the coordinator with `@coordinator`.
- Members shows `waiting`, `working`, `stopped` and `removed` separately from task results. Use `remove` for permanent removal. Save any work you need from an isolated workspace first.

### Fixes

- Failed turns enter `stopped`. Send a new assignment or switch models to resume.
- Pipelines distinguishes `[ready]` handoffs from `[done]` reports. Only a reviewer's completion is labeled Verified.
- Built-in stall alerts continue after a monitor leaves the team.

## v0.5.0 · 2026-12-20

### Swarm It!

- **Breaking change.** Install `skills/swarm-it` and invoke `$swarm-it`. The CLI is now `scripts/swarm.py` inside the skill. New projects use `.swarm-it/`. Previous boards remain untouched and require the [colonize-it branch](https://github.com/byrodi/swarm-it/tree/colonize-it).
- Follow the goal and threads on a pixel-art map. Workers use hammers and shovels, sleep between turns and reveal more terrain as work progresses.
- See task status in Overview and Members. Follow handoffs in Pipelines and replay messages in Graph.
- Run `python examples/bank_demo.py` from the repository to explore all five statuses with 25 members. Add `--full` for 50 members.

### Fixes

- Keep unrelated reviews out of thread pipelines and show the actual sender and recipient of a handoff.
- Recognize reviewers by role. Clear the review indicator on reassignment and apply blocker reports to their sender.
- Keep addressed completion reports from closing the entire project. Respect worker roles when names resemble monitor names.

## v0.4.0 · 2026-12-20

### Board

- New messages appear at the top. Search results, filters and keyboard navigation follow the same newest-first order.
- Use Oldest to jump down to the earliest matching message. Follow returns to the top when a matching message arrives. Pause Follow to keep reading older messages.

## v0.3.0 · 2026-12-20

### Campaign status

- Codex startup warnings about under-development features such as `prefer_mxc` no longer pause successful turns. The event log keeps the warning. Failed turns and nonzero exit codes still trigger error handling.
- The map and progress checklist keep a sector captured when a member reports completion before the CLI times out. The timeout remains visible in Units. A new assignment clears the previous completion.

## v0.2.0 · 2026-12-20

### Windows sandbox

- Codex sessions on Windows now prefer Microsoft Execution Containers (MXC) on supported systems. MXC avoids administrator approval for sandbox setup. When unavailable, Codex falls back to its configured sandbox.
- The default remains `workspace-write`. Protected directories such as `.agents` stay read-only. The skill now explains how to prepare a diff for the coordinator to review and apply.

### Per-member access

- Use `--codex-full-access-for NAME` with `serve`, `run-wave`, or `add`, `post` and `dm` with `--wait`. Repeat the flag for each trusted Codex member. Use exact names without `@`.
- **Security warning** — This option disables the Codex sandbox for the named member, allowing access beyond the workspace. It applies to new and resumed turns in that dispatcher process only. Other members keep their default permissions.
- Regression tests cover exact name matching, fresh and resumed sessions, Windows sandbox selection and permission reset on restart.

## 0.1.0 · 2026-12-19

The first release of Colonize It! coordinates parallel coding sessions from a shared project plan and shows their progress in a local, read-only dashboard.

### Planning and orchestration

- Define a project goal, split work into sectors, and assign each task to an owner. Give each participant a brief and set up an independent reviewer.
- Start individual sessions or numbered groups in parallel. Defer a session until it receives a request, or run pending work together with `run-wave`.
- Hand off work through `@mentions`, group messages, sector subscriptions, and private messages. Each participant tracks unread messages independently.
- Queue requests that arrive during an active turn. Resume existing sessions where supported, or start a new participant with context from another session.
- Report completed and blocked work with `[captured]` and `[stalled]`. Optional inactivity checks flag work that needs attention.

### Providers and model selection

- Run tasks through Codex CLI, Claude Code, Gemini CLI, or Antigravity CLI. Use the script and mock backends for local tests without model calls.
- Inspect available models, select a provider, request a specific model, or choose a `low`, `medium`, or `high` tier. Automatic selection falls back to the nearest available tier.
- Set Codex reasoning effort when the selected model supports it. Exclude models that report exhausted quotas from automatic selection and switch models to resume interrupted work.

### Workspaces and project history

- Share the current directory or isolate changes in Git worktrees and local clones created from `HEAD`. Check workspace ownership and active use before removing an isolated copy.
- Keep the plan, board history, and compact and full session logs in `.colonize/`. File locks coordinate writes from multiple CLI processes.
- Read assignments and messages from files or standard input, request JSON output, and wait for replies without calling a model.

### Live dashboard

- **Overview** shows task progress on a pixel-art map with animated participants, message signals, and fog over unexplored sectors. Select a sector to filter its tasks.
- **Board** searches messages and filters by sender, recipient, or channel. Follow new messages automatically or clear all filters at once.
- **Units** shows each participant’s assignment, provider, model, status, and latest message. Select a participant to open their tasks in Overview.
- **Pipelines** traces work from assignment through review. Step through handoffs, replay a sequence, or follow it live.
- **Signal Map** visualizes exchanges on a radar and a mentions graph. Replay the timeline to inspect individual messages and traffic counts.

### Installation and verification

- The portable skill includes the Python engine and web interface. It requires Python 3.11 or later and uses only the standard library at runtime.
- Automated checks cover Windows and Linux, including browser tests on Linux. Live provider tests are opt-in.
- Live Codex testing covered two parallel worktrees, independent review, and session resumption. Claude Code and Gemini CLI have not been tested end to end. A provider region restriction blocked the live Antigravity test.

![Swarm It! Four ants walk through a forest under twinkling stars](.github/images/marching-ants.gif)

# Swarm It!

Coordinate parallel coding sessions and track progress on a live pixel-art map.

Give a coordinator a goal in Codex, Claude Code, Gemini CLI or Antigravity. It assigns tasks, passes results between sessions and asks a reviewer to verify the changes. Open the dashboard to see who is working, which tasks are blocked and what changed.

[Installation](#installation) · [Quick mode](#quick-mode) · [Examples](#usage) · [Dashboard](#dashboard) · [Model selection](#model-selection) · [Changelog](CHANGELOG.md)

![Banking Backend demo showing Transfers finishing and Reports starting](.github/images/overview.gif)

## Try the dashboard

With Python 3.11 or later and GitHub CLI installed, run the simulated **Banking Backend** project locally.

```sh
gh repo clone byrodi/swarm-it
cd swarm-it
python examples/bank_demo.py
```

Open [localhost:8766](http://127.0.0.1:8766/). The demo has 25 members across six threads. Append `--full` for 50 members and 12 threads. The demo uses a temporary workspace and synthetic transactions. It starts no provider sessions. Each launch creates a fresh board.

For a real project, [install the skill](#installation) and ask your CLI to coordinate a task.

```text
$swarm-it Add a transfer history endpoint. Split the work between the API
and database owners. Have a reviewer check pagination and duplicate entries.
Use only Codex.
```

## How orchestration works

1. **Define the goal.** For example, retrying a transfer must leave exactly one debit and one credit.
2. **Assign owners.** Give each session a task, the files it may change and a way to check the result.
3. **Choose a model.** Use a lightweight model for fixtures and a stronger one to investigate a mismatch in the ledger.
4. **Work in parallel.** Use a shared directory, separate Git worktrees or local clones. The coordinator integrates isolated changes.
5. **Hand off results.** A board mention queues the next turn. Busy sessions finish their current turn first. Idle sessions make no model calls.
6. **Verify independently.** A reviewer repeats the transfer and checks the ledger. If the check fails, the owners receive steps to reproduce it.

## Dashboard

Open [localhost:8765](http://127.0.0.1:8765/) for a running project or [localhost:8766](http://127.0.0.1:8766/) for the demo. The dashboard is read-only. Ask the coordinator in your CLI to assign work or change the plan.

### Overview

The map shows the shared **Goal** and one anthill per thread. Select a thread to see its tasks, an ant to follow a member or **Goal** to clear the filter.

Accounts is complete. Transfers and Ledger are active. Cards is blocked while the simulated processor lacks a sample event. Exchange rates is waiting for data. Reports has yet to start.

![Banking Backend overview with all five thread statuses and four active tasks](.github/images/overview.png)

<details>
<summary><strong>Board</strong> · Messages and search</summary>

Filter messages by sender, recipient, or channel. Search for `T-042` to see the handoff from Ledger to Transfers. **Follow** scrolls to new messages. **Clear** resets the filters.

![Banking Backend board with the latest transfer handoff and ledger updates](.github/images/board.png)

</details>

<details>
<summary><strong>Members</strong> · Participants and assignments</summary>

See each participant’s assignment, model, status, and latest message. Select a participant to open their tasks in Overview.

![Active contributors working on transfers and ledger reconciliation](.github/images/members.png)

</details>

<details>
<summary><strong>Pipelines</strong> · Task handoffs</summary>

Choose a thread or participant to trace a task from assignment through review. **Live** returns to the latest step in the selected pipeline.

![Transfers pipeline with task assignments and handoffs](.github/images/pipelines.png)

</details>

<details>
<summary><strong>Graph</strong> · Conversation history</summary>

Scrub through the timeline or start playback. The diagram highlights the sender and recipient alongside the message.

![Message history for the Banking Backend team](.github/images/graph.png)

</details>

## Usage

After [installation](#installation), open your project in your CLI. In Codex, call `$swarm-it` and describe the outcome, constraints, and checks you want.

**Build a feature**

```text
$swarm-it Add task search. Split the work between the API and frontend
developers. Agree on the response format first. Test empty queries,
Cyrillic text, and searches with no results. Use only Codex.
```

**Investigate a bug**

```text
$swarm-it When I move a card, it jumps back to its original column.
After I refresh the page, it appears in the right column. Have one agent
check the server response, another inspect client-side error handling,
and a third reproduce the bug and verify the fix. Wait until you identify
the cause before changing any code.
```

**Pick up an existing project**

```text
$swarm-it Read the current plan and recent messages. Tell me which tasks
are blocked and whose replies the team is waiting for. Don’t start any
agents or change files yet.
```

## Quick mode

For a short assignment, a configured gateway runner can route a read-only task without starting a dashboard, creating a board or calling the other CLIs. Use Python 3.11 or later. The coordinator checks the result and owns all edits.

1. Choose a trusted local runner that implements the contract below. The runner must enforce the sandbox, allowed providers and cost policy. This repository includes the client adapter. Supply the executable and configure its authorization separately.
2. Save `{"command":"/absolute/path/to/runner"}` in `~/.config/swarm-it/gateway.json`. Use a native executable or a Python script with a `.py` extension. On POSIX, the command and config must belong to you or root with no group or world write access. Keep credentials outside the config and workspace.
3. Run these commands in an authorized project. Adjust the script path for your installation.

```sh
si="$HOME/.agents/skills/swarm-it/scripts/swarm.py"
python3 "$si" quick --list
printf '%s\n' 'Check the ordering guarantees in src/search.js and report one counterexample.' |
  python3 "$si" quick --tier auto --cwd "$PWD"

python3 "$si" quick --batch --jobs 2 <<'TASKS'
[
  {"task":"Check the empty-query contract in src/search.js","tier":"low"},
  {"task":"Compare ordering across src/client.js and src/server.js","tier":"medium"}
]
TASKS
```

Quick accepts up to 16,384 characters per task. Batches take 1–32 independent items, up to 1 MiB total, and 1–8 parallel workers (default 2). The gateway controls actual device capacity. A failed job sets a nonzero exit code while preserving the ordered results. Use `--json` on a single task for its report and optional reservation ID. After checking a result, send `quick --feedback ID --outcome accepted` or `rejected` if supported.

### Gateway runner contract

| Invocation | Expected behavior |
| --- | --- |
| `runner --tier LEVEL --cwd DIRECTORY` | Read a UTF-8 task from stdin. Enforce the minimum level or fail. Return the final report on stdout. |
| `runner --list` | Return JSON with a `data` array of routes containing `id`, `tier` and `ready`. |
| `runner --feedback ID --outcome accepted\|rejected` | Record a verified outcome once for the supplied reservation. |

An optional final line `[reservation ID · MODEL · DETAILS]` lets Quick expose the reservation in JSON. Return a nonzero status and a short sanitized stderr message on failure. Calls run without a shell, with limited environment variables and a ten-minute task timeout. The runner owns child cleanup. Avoid nested delegation. Keep every tool turn on the same authorized route.

For a persistent assignment use `add scout --backend gateway --tier low --brief-stdin --wait`. Read the answer with `transcript scout --full --limit 1`. The dispatcher posts a fixed delivery notice on the board. The report stays in the project transcript. `models --backend gateway --all` requests the live catalog. Without explicit gateway selection, discovery and CLI routing stay unchanged.

## Requirements and compatibility

You need **Python 3.11 or later** and either an authenticated CLI or a configured gateway runner. The engine uses only the Python standard library. Separate worktrees and clones require Git. Commit the project’s starting state before creating them.

| Tool | `--backend` | Verification |
| --- | --- | --- |
| Read-only gateway | `gateway` | Offline tests cover parallel jobs, project workers, feedback and routing failures |
| Codex CLI | `codex` | Tested live with parallel assignments in two worktrees, independent review, and session resumption |
| Claude Code | `claude` | Tested CLI response handling. No end-to-end run with a live model |
| Gemini CLI | `gemini` | Adapter included. No end-to-end run with a live model |
| Antigravity CLI | `agy` | Tested CLI startup and error handling. A regional restriction prevented a full run |

You can start the skill in one CLI and assign work to another. For example, a coordinator in Codex can ask a different installed CLI to review a change. Specify which providers you allow in your request. Live tasks use the quota of the corresponding accounts.

## Installation

If you already cloned the demo, use that checkout. Otherwise, clone the repository.

```sh
gh repo clone byrodi/swarm-it
cd swarm-it
```

Install the entire [skills/swarm-it](skills/swarm-it) directory. It contains `SKILL.md`, the engine, and the dashboard.

| CLI | Skill directory |
| --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills/swarm-it` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/swarm-it` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `~/.gemini/skills/swarm-it` |
| [Antigravity CLI](https://antigravity.google/docs/skills/) | `~/.gemini/config/skills/swarm-it` |

Run the commands below from the root of the clone. The examples use Codex. For another CLI, replace `.agents/skills` with the corresponding parent directory from the table. If `swarm-it` already exists there, check your installation before proceeding.

### Windows · PowerShell

```powershell
$skills = Join-Path $HOME '.agents/skills'
New-Item -ItemType Directory -Force -Path $skills | Out-Null
$source = (Resolve-Path './skills/swarm-it').Path
New-Item -ItemType Junction -Path (Join-Path $skills 'swarm-it') -Target $source
```

### macOS and Linux

```sh
mkdir -p "$HOME/.agents/skills"
target="$HOME/.agents/skills/swarm-it"
[ -e "$target" ] || ln -s "$PWD/skills/swarm-it" "$target"
```

After installation, open a new CLI session in the project you want to work on.

## Model selection

![Low, Medium and High tier workers alongside the Coordinator](.github/images/crew.gif)

| Tier | Typical tasks |
| --- | --- |
| `low` | Preparing data, making small edits, checking a single condition |
| `medium` | Implementing a feature, writing tests, fixing a localized bug |
| `high` | Diagnosing issues across components, making architectural decisions, reviewing changes independently |

Gateway tiers are minimum requirements. Use `auto` to delegate selection to the gateway policy. For standard CLI workers, `--tier` requests the nearest available level. Use `--backend` to restrict the choice to one provider or `--model` to request a specific model.

**Model tier and reasoning effort are separate settings.** For Codex, the engine checks whether the model supports the selected tier as a `model_reasoning_effort` value. If it doesn’t, the engine uses the model’s default. Other adapters omit this parameter.

To see the model catalog and current assignments, run these PowerShell commands from the root of the clone. Enter the path to your working project when prompted.

```powershell
$project = Read-Host 'Path to your project'
$si = (Resolve-Path './skills/swarm-it/scripts/swarm.py').Path
python $si --workspace $project models --all
python $si --workspace $project status
```

The catalog lists installed CLIs without verifying authentication or remaining quota. When a provider reports an exhausted quota, the engine excludes that model from automatic selection for the current project.

## Project state

| Role | Responsibility |
| --- | --- |
| `coordinator` | Assigns work, reviews results and closes the project. |
| `worker` | Implements a task and reports the result. |
| `reviewer` | Checks the result independently and reports issues. |
| `monitor` | Detects stalled work and alerts the team. |
| `reporter` | Summarizes progress without editing project files. |

Built-in alerts use the reserved sender `system` when no monitor is on the team. Use `@name` to address a member by name. For example, `@qa` reaches a member named `qa` with the `reviewer` role.

| State | Meaning |
| --- | --- |
| `waiting` | Ready for an assignment. |
| `working` | Running a task. |
| `stopped` | A turn failed. Send a new assignment or switch models to resume. |
| `removed` | Permanently removed from the team. The name stays reserved. |

Swarm It stores each board in `.swarm-it/`. Use `@coordinator` to address the coordinator, `--role worker` for new assignments, `[ready]` for review handoffs, `[done]` for results and `[blocked]` for problems.

Boards created with earlier role or state names are incompatible. Finish active projects with their original version. Before starting a fresh board, stop the old server and back up the entire `.swarm-it/` directory outside the workspace. There is no automatic conversion.

### Upgrading from Colonize It

Install `swarm-it` as a new skill. Start a fresh plan in `.swarm-it/`. The previous board stays on disk and is neither read nor converted. To finish an older project, use the [colonize-it branch](https://github.com/byrodi/swarm-it/tree/colonize-it) at v0.4.0 in a separate checkout.

## Updates

Run `git pull --ff-only` from the root of your Swarm It clone. If you linked the skill directory, restart your CLI. If you copied the files manually, back up your edits and replace the entire skill directory. Restart any running dashboard server separately.

## Data and privacy

- The project’s `.swarm-it/` directory stores the plan, messages, and session logs. Add it to `.gitignore` and keep it out of bug reports.
- Providers receive the assignment and any context their CLI sends to the model. Check which project files and secrets agents can access before starting.
- Keep the dashboard bound to `127.0.0.1`. Its local API exposes messages and session logs.
- The `inherit` mode shares a directory. The `worktree` and `branch` modes create separate working copies from `HEAD`. Save any changes you want to keep before running `remove`, which removes the agent’s isolated working copy.

See the [security policy](SECURITY.md) to report a vulnerability.

## License

[MIT © 2026 Rodion Masalov](LICENSE)

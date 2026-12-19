![Colonize It!](.github/images/marching-ants.gif)

# Colonize It!

Colonize It! is a skill for coordinating coding agents across parallel CLI sessions. Describe the outcome you want, and a coordinator divides the work among agents who share progress and review each other’s changes. Follow the project in your browser.

[How it works](#how-orchestration-works) · [Dashboard](#dashboard) · [Examples](#usage) · [Installation](#installation) · [Model selection](#model-selection) · [Changelog](CHANGELOG.md)

## How orchestration works

1. **Define a shared goal.** The coordinator sets a testable outcome. For example, move a card to *Done*, refresh the page, and confirm the card stays in *Done*.
2. **Give each task one owner.** Each assignment specifies which files the owner can change, what to test, and who needs the result. Related tasks share a discussion channel.
3. **Choose a model for each task.** The coordinator can use different models and providers to prepare test data and diagnose a bug between the frontend and backend.
4. **Work in parallel.** Once the team agrees on the API response format, one agent can build the interface with sample data while another implements the endpoint.
5. **Hand off work through messages.** An `@mention` on the board queues a request for the recipient. If the agent is busy, the dispatcher waits for the current turn to finish and resumes the session when the provider supports it.
6. **Verify the result independently.** A reviewer repeats the original test. If the card jumps back to its previous column, the reviewer sends the steps to reproduce the bug to the owners. The team repeats the test after the fix.

## Features

- **Shared plan.** Assign each task to an owner and group related tasks into a sector on the map.
- **Workspace isolation.** Agents can share a directory or work in separate Git worktrees or local clones. The coordinator reviews and integrates their changes.
- **Cross-session messaging.** Post to the board, mention an agent, or send a private message. Agents waiting for work make no model calls.
- **Recovery after errors.** Switch models when a quota runs out. The project keeps the plan, messages, and session logs.

## Dashboard

Once the server starts, open [localhost:8765](http://127.0.0.1:8765/). The dashboard is read-only. Ask the coordinator in your CLI session to assign work or change the plan.

The screenshots show one coordinator and 11 contributors building TaskFlow, a task board with a web frontend, a REST API, and a SQLite database.

### Overview

The map shows which sectors are complete, active, or blocked. Select a sector to see only its tasks.

![TaskFlow Overview showing messages between agents, two completed sectors, and a new task emerging from the fog](.github/images/overview.gif)

<details>
<summary><strong>Board</strong> · Messages and search</summary>

Filter messages by sender, recipient, or channel. In this example, a search for `204` reveals why the client reversed a card move after the server saved it. **Follow** scrolls to new messages. **Clear** resets the filters.

![Two search results about an empty HTTP 204 response](.github/images/board.png)

</details>

<details>
<summary><strong>Units</strong> · Participants and assignments</summary>

See each participant’s assignment, model, status, and latest message. Select a participant to open their tasks in Overview.

![Two agents working on the API response and the client’s save logic](.github/images/members.png)

</details>

<details>
<summary><strong>Pipelines</strong> · Task handoffs</summary>

Choose a sector or participant to trace a task from assignment through review. **Live** returns to the latest step in the selected pipeline.

![REST API pipeline showing a proposed fix for the response format](.github/images/pipelines.png)

</details>

<details>
<summary><strong>Signal Map</strong> · Conversation history</summary>

Scrub through the timeline or start playback. The radar highlights the sender and recipient alongside the message.

![A message from the API developer to the frontend developer](.github/images/radar.png)

</details>

## Usage

After [installation](#installation), open your project in your CLI. In Codex, call `$colonize-it` and describe the outcome, constraints, and checks you want.

**Build a feature**

```text
$colonize-it Add task search. Split the work between the API and frontend
developers. Agree on the response format first. Test empty queries,
Cyrillic text, and searches with no results. Use only Codex.
```

**Investigate a bug**

```text
$colonize-it When I move a card, it jumps back to its original column.
After I refresh the page, it appears in the right column. Have one agent
check the server response, another inspect client-side error handling,
and a third reproduce the bug and verify the fix. Wait until you identify
the cause before changing any code.
```

**Pick up an existing project**

```text
$colonize-it Read the current plan and recent messages. Tell me which tasks
are blocked and whose replies the team is waiting for. Don’t start any
agents or change files yet.
```

## Requirements and compatibility

You need **Python 3.11 or later** and an authenticated CLI for at least one provider. The engine uses only the Python standard library. Separate worktrees and clones require Git. Commit the project’s starting state before creating them.

| Tool | `--backend` | Verification |
| --- | --- | --- |
| Codex CLI | `codex` | Tested live with parallel assignments in two worktrees, independent review, and session resumption |
| Claude Code | `claude` | Tested CLI response handling. No end-to-end run with a live model |
| Gemini CLI | `gemini` | Adapter included. No end-to-end run with a live model |
| Antigravity CLI | `agy` | Tested CLI startup and error handling. A regional restriction prevented a full run |

You can start the skill in one CLI and assign work to another. For example, a coordinator in Codex can ask a different installed CLI to review a change. Specify which providers you allow in your request. Live tasks use the quota of the corresponding accounts.

## Installation

Download the skill ZIP from the [latest release](https://github.com/byrodi/colonize-it/releases/latest). Extract it and copy the entire `colonize-it` folder to the matching location in the table below.

For updates through Git, clone the repository into a directory you plan to keep. For a private repository, sign in to GitHub CLI with an account that has access.

```sh
gh repo clone byrodi/colonize-it
cd colonize-it
```

Install the entire [skills/colonize-it](skills/colonize-it) directory. It contains `SKILL.md`, the engine, and the dashboard.

| CLI | Skill directory |
| --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills/colonize-it` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/colonize-it` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `~/.gemini/skills/colonize-it` |
| [Antigravity CLI](https://antigravity.google/docs/skills/) | `~/.gemini/config/skills/colonize-it` |

Run the commands below from the root of the clone. The examples use Codex. For another CLI, replace `.agents/skills` with the corresponding parent directory from the table. If `colonize-it` already exists there, check your installation before proceeding.

### Windows · PowerShell

```powershell
$skills = Join-Path $HOME '.agents/skills'
New-Item -ItemType Directory -Force -Path $skills | Out-Null
$source = (Resolve-Path './skills/colonize-it').Path
New-Item -ItemType Junction -Path (Join-Path $skills 'colonize-it') -Target $source
```

### macOS and Linux

```sh
mkdir -p "$HOME/.agents/skills"
target="$HOME/.agents/skills/colonize-it"
[ -e "$target" ] || ln -s "$PWD/skills/colonize-it" "$target"
```

After installation, open a new CLI session in the project you want to work on.

## Model selection

| Tier | Typical tasks |
| --- | --- |
| `low` | Preparing data, making small edits, checking a single condition |
| `medium` | Implementing a feature, writing tests, fixing a localized bug |
| `high` | Diagnosing issues across components, making architectural decisions, reviewing changes independently |

Use `--tier` to request a capability level. If there’s no exact match, the engine selects the nearest available tier. Use `--backend` to restrict the choice to one provider or `--model` to request a specific model.

**Model tier and reasoning effort are separate settings.** For Codex, the engine checks whether the model supports the selected tier as a `model_reasoning_effort` value. If it doesn’t, the engine uses the model’s default. Other adapters omit this parameter.

To see the model catalog and current assignments, run these PowerShell commands from the root of the clone. Enter the path to your working project when prompted.

```powershell
$project = Read-Host 'Path to your project'
$ci = (Resolve-Path './skills/colonize-it/scripts/colonize.py').Path
python $ci --workspace $project models --all
python $ci --workspace $project status
```

The catalog lists installed CLIs without verifying authentication or remaining quota. When a provider reports an exhausted quota, the engine excludes that model from automatic selection for the current project.

## Updates

Run `git pull --ff-only` from the root of the clone. If you linked the skill directory, restart your CLI. If you copied the files manually, back up your edits and replace the entire skill directory. Restart any running dashboard server separately.

## Data and privacy

- The project’s `.colonize/` directory stores the plan, messages, and session logs. Add it to `.gitignore` and keep it out of bug reports.
- Providers receive the assignment and any context their CLI sends to the model. Check which project files and secrets agents can access before starting.
- Keep the dashboard bound to `127.0.0.1`. Its local API exposes messages and session logs.
- The `inherit` mode shares a directory. The `worktree` and `branch` modes create separate working copies from `HEAD`. Save any changes you want to keep before running `kill`, which removes the agent’s isolated working copy.

See the [security policy](SECURITY.md) to report a vulnerability.

## License

[MIT © 2026 Rodion Masalov](LICENSE)

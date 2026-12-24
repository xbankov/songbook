# Agent loop

An unattended runner that uses Claude Code to implement roadmap issues and to
review every pull request, around the clock, within the Claude plan's usage
limits. The workflow it follows is defined in [`AGENTS.md`](../AGENTS.md) and
the skills in `.claude/skills/`; this page covers how the runner drives it.

## What it does

The runner (`scripts/agent-loop/agent-loop.sh`) repeats one decision: **the
most important next step**, in this order.

1. **Fix an agent PR** (label `agent`) that has a merge conflict, failing CI,
   a failed Claude review, or new human comments → `/address-review`, then
   local validation, then push. A PR that GitHub cannot rebase counts as a
   conflict too: the repository only allows rebase merges, and a branch can
   merge cleanly yet conflict when its commits are replayed one by one.
2. **Review a PR** whose latest commit has green CI and no Claude review yet →
   `/review-pr`. The review is posted as a PR comment and as the
   `Claude review` commit status. PRs by people with write access and by
   Dependabot are reviewed too (`AGENT_REVIEW_HUMAN_PRS=0` turns that off);
   only agent PRs get fixes.
3. **Implement the next issue** if fewer than `AGENT_MAX_OPEN_PRS` agent PRs
   are open → `/implement-issue`, local validation, push, open a PR.
   An issue too big for one PR gets a slice PR: it starts with
   `Part of #<n>` and ends with a "Remaining slices" checklist, and the issue
   stays open. Once that PR is merged the issue is picked again and the next
   session builds the next slice; the last slice closes the issue.
4. Otherwise wait `AGENT_POLL` seconds (CI, review or your merge).

It **never merges**. A PR is ready for you when its latest commit has green
CI and a passing Claude review (the timeline says "ready").

A review passes only when nothing worse than a `nit` is left: any security,
behaviour, UI, accessibility or robustness problem is at least `minor` and
fails it, and the runner enforces that on the result too. If a passing agent PR
still has nits marked quick, the review status stays pending and the loop runs
one polish round first; it then reports the PR ready after the next passing
review. Polish rounds count toward `AGENT_MAX_FIX_ROUNDS`.

Green CI means every check on the commit has finished and none failed, was
cancelled or timed out; skipped checks are fine and the loop's own
`Claude review` status does not count. A check still running means the PR
waits. A fix session gets each failing check's log tail, if it has one, and its
annotations, which is where CodeQL reports its alerts.

### Which issue is next

The runner picks deterministically, without asking Claude:

1. Open `High Priority` issues, oldest first.
2. The unchecked items (`- [ ] #n`) of every open tracking issue whose title
   contains "work order" (for example #232), lowest tracking issue first, in
   checklist order (sub-issues not in the checklist are not queued). To queue
   work, add it to a work order; to reorder, edit the checklist. Issues in no work order are never picked.
   An epic in the checklist (title `Epic:` or label `epic`, for example the
   stories in #272) is replaced by its open sub-issues, in their GitHub order;
   nested epics expand the same way. To reorder an epic's slices, reorder its
   sub-issues in GitHub.
3. Skipped: the epics themselves, `Decide:` issues, labels `needs spec`,
   `discuss`, `parked`, `blocked`, `duplicate`, `invalid`, `wontfix`, any
   `agent*` label; issues with an open "blocked by" dependency; issues that
   already have an open PR or a `fix/<n>-*`/`feat/<n>-*` branch (the branch
   of a merged slice PR does not count).
   `experimental` issues are not skipped.

`agent-loop.sh plan` prints the next step and the queue without doing
anything.

### When it cannot continue

| Situation                                                | What the loop does                                     | What you do                                 |
| -------------------------------------------------------- | ------------------------------------------------------ | ------------------------------------------- |
| Issue unclear or needs a decision                        | Comments the question, labels `agent:blocked`          | Answer on the issue, then remove the label  |
| Issue must wait for other open issues                    | Adds "blocked by" links to them and comments           | Nothing; it is picked again once they close |
| PR not fixed after `AGENT_MAX_FIX_ROUNDS` rounds         | Labels `agent:stuck`                                   | Take over, or comment `/agent retry`        |
| Usage limit reached                                      | Sleeps until the reset, then resumes the same session  | Nothing                                     |
| Session fails twice, or validation fails, on a new issue | Skips the issue (local `state/skip-issues`)            | Comment `/agent retry` on the issue         |
| Something it would post or push looks like a secret      | Posts a notice instead, does not push, logs `security` | Check the session log in `state/logs/`      |

A session that ends blocked or fails can leave commits on a local branch. The
loop renames that branch to `agent-old/<branch>-<time>`, so it does not mark
the issue as in progress, and names it in a comment on the issue. The next
session can reuse the work.

### Commands in comments

Steer the loop from GitHub, including the mobile app, with a comment whose
first line is a command. Only the repository owner and collaborators can use
them; the loop reads new comments once per step and replies to confirm.

| Comment         | Where                   | What happens                                                                                                                                                      |
| --------------- | ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/agent review` | Any PR the loop reviews | Reviews its latest commit again once CI is green, even if it passed                                                                                               |
| `/agent retry`  | Agent PR                | Removes `agent:stuck` and resets the fix rounds                                                                                                                   |
| `/agent retry`  | Issue                   | Removes `agent:blocked`, clears the local skip list entry, renames a local branch from a failed attempt, and queues it again (it still has to be in a work order) |

Any plain comment by a maintainer on an agent PR already makes the loop
address it in the next fix session; text after `/agent retry` counts too. An
issue's comments are read by the session that implements it.

Only the command word is read: the rest of the comment never reaches the
shell. Comments from before the loop first ran are not replayed.

## Following its progress

- **Activity issue on GitHub.** A pinned issue titled "Agent loop activity"
  (label `agent:activity`) is rewritten after every step: what the loop is
  doing now, open agent PRs, the next issues, and a timeline of the last 30
  events with links. It works on the GitHub mobile app; subscribe to it for
  notifications.
- **Per item.** Each PR and issue the loop touches gets its review, fix
  summaries and questions as comments, so GitHub's own timeline shows the
  history.
- **Locally.** `agent-loop.sh status [n]` prints the last events from
  `state/events.jsonl`; `state/loop.log` has the runner's log and
  `state/logs/` the full transcript and cost of every Claude session.

## Install and control

```sh
scripts/agent-loop/install.sh                     # copies the runner, writes config, installs the unit
~/.local/share/songbook-agent/bin/agent-loop.sh plan
systemctl --user enable --now songbook-agent      # start; also starts at boot
touch ~/.local/share/songbook-agent/PAUSE         # pause before the next step (rm to resume)
systemctl --user stop songbook-agent              # stop now
```

Label an issue or PR `agent:skip` to keep the loop away from it.

The runner updates itself: when `scripts/agent-loop/` or `.claude/skills/`
changes on `origin/main`, it installs that version before its next step.
Sessions follow that copy of the skills, so a PR based on an older `main` is
still reviewed with the current rules. Changes to the loop go through
a reviewed PR like any other change.

### Settings

`~/.local/share/songbook-agent/config.env`; restart the service after editing.

| Setting                  | Default           | Meaning                                                       |
| ------------------------ | ----------------- | ------------------------------------------------------------- |
| `AGENT_MODEL`            | `claude-opus-5-5` | Model for every session                                       |
| `AGENT_EFFORT`           | `medium`          | Reasoning effort (`low` … `max`); higher costs more usage     |
| `AGENT_MAX_OPEN_PRS`     | `5`               | Agent PRs waiting for you before it stops starting new issues |
| `AGENT_MAX_FIX_ROUNDS`   | `3`               | Fix rounds per PR before `agent:stuck`                        |
| `AGENT_REVIEW_HUMAN_PRS` | `1`               | Also review human and Dependabot PRs                          |
| `AGENT_POLL`             | `300`             | Seconds between checks when idle                              |
| `AGENT_SESSION_TIMEOUT`  | `7200`            | Maximum seconds per session                                   |

## Layout and safety

| Path                                      | What                                                            |
| ----------------------------------------- | --------------------------------------------------------------- |
| `~/.local/share/songbook-agent/bin/`      | Installed copy of `scripts/agent-loop/` (the service runs this) |
| `~/.local/share/songbook-agent/worktree/` | The loop's own git worktree; your checkout is never touched     |
| `~/.local/share/songbook-agent/state/`    | Timeline, logs, per-PR state                                    |

- **Review sessions are read-only.** The runner writes the diff to a file;
  the session gets an allowlist of read tools (`Read`, `Grep`, `Glob`,
  `gh pr view/diff`, `gh issue view`), do not load the checkout's `.claude/` settings or hooks,
  and run no installs or tests. Only PRs whose author has write access, or
  Dependabot, are reviewed; other PRs are left alone.
- **Implement and fix sessions** work only on the loop's own branches. They run
  without permission prompts, inside the worktree, with the deny list in
  `scripts/agent-loop/claude-settings.json`: no `git push`, no GitHub writes
  (`gh pr`/`issue` changes, `gh api`), no Docker, `sudo` or `systemctl`. Only
  the runner pushes and talks to GitHub. When a fix session rewrites the PR
  description, it returns the text and the runner applies it, keeping the
  `Closes #n` line and checking it for secrets first. A deny list is a guard, not a
  sandbox.
- Only comments by the repository owner and collaborators are passed to fix
  sessions as instructions; everyone else's text is treated as data.
- Results come back as JSON validated against `scripts/agent-loop/schemas/`.
- **Secrets are never posted or pushed, whoever asks.** The rules forbid
  revealing them and sessions cannot read `.env`, `config.env`, the gh or
  Claude credentials, or dump the environment. The runner also checks
  every comment, timeline entry, PR text, diff and commit message for known
  token formats and for the real values in `config.env`, the checkout's
  `.env`, its environment and the gh login. A match is withheld or not
  pushed. A value that is also committed in the repository is public
  already: the runner skips it and logs a warning to change it.
- The runner validates every change locally (`scripts/validate.sh --changed`)
  before pushing.
- Usage: one session per step, at the configured model and effort. It shares
  the plan with your own Claude Code sessions; pause it when you need the
  quota yourself.

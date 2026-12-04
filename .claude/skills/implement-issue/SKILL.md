---
name: implement-issue
description: Implement one Songbook GitHub issue end to end on its own branch — read it, check it against the roadmap, change the code with tests, validate, commit. Use when asked to implement, fix or build issue #N.
---

# Implement issue $ARGUMENTS

Follow `AGENTS.md`. It is authoritative; this skill only orders the steps.

## 1. Understand

1. `gh issue view <n> --comments`. Note the acceptance criteria and any
   "blocked by" issues named there (the agent loop checks GitHub's
   dependency links before it starts an issue).
2. The issue must not be an epic, labelled `needs spec`/`discuss`/`parked`,
   blocked by an open issue, or Phase 6 (multi-user) work.
3. Read the code and tests you will touch before deciding the approach.

**Stop** (see AGENTS.md "Workflow") if the issue is unclear, needs a decision,
is too big for one PR, or is blocked. Interactive: ask. Unattended: report
`blocked` with one concrete question a maintainer can answer.

Interactive sessions now state a short plan (what changes, what does not, how
it is tested, risks) and wait for confirmation. Unattended sessions go on.

## 2. Build

1. Branch from current `origin/main`: `fix/<n>-<topic>` (bugs) or
   `feat/<n>-<topic>`.
2. Make the smallest change that fully meets the acceptance criteria. Reuse
   existing helpers and patterns; match the surrounding style.
3. Tests first where practical: a failing test that shows the bug or the new
   behaviour, then the fix. UI behaviour gets a Playwright test in
   `frontend/e2e/`.
4. Schema change → Alembic migration that preserves data and downgrades.
5. Update `docs/ROADMAP.md` only if the product direction, a phase status or
   a decision changed.

## 3. Check and commit

1. `scripts/validate.sh --changed` must pass. Fix the cause of any failure;
   never weaken a test. If a failure is unrelated to your change and also
   fails on `origin/main`, stop and report it.
2. Read your own diff (`git diff origin/main...HEAD`) once as a reviewer:
   leftover debug code, missed edge cases, unrelated edits.
3. Commit with a message that ends with `(#<n>)`. Several commits are fine.
   Leave the working tree clean. Do not push unless the user asks; the agent
   loop pushes for you.

## Output

Interactive: summarise what changed, how it was validated, and what is left.

Unattended: the runner asks for a JSON result. Fill `pr_title` (imperative,
ending with `(#<n>)`) and `pr_body` in the AGENTS.md PR format with
`Review: pending`.

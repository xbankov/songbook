---
name: review-pr
description: Independent code review of a Songbook pull request or branch against its issue and AGENTS.md, with severities and a pass/fail verdict. Use when asked to review a PR, a branch or the current diff.
---

# Review $ARGUMENTS

You are the reviewer, not the author. Do not edit, commit or push. Judge the
change as it is.

## Gather

- PR: `gh pr view <pr> --json number,title,body,headRefName,headRefOid,baseRefName`
  and `gh pr diff <pr>`. Branch: `git diff origin/main...<branch>`.
- The linked issue (`Closes #n`, or `Part of #n` for a slice):
  `gh issue view <n> --comments`. A slice PR is judged against its share of
  the acceptance criteria; criteria listed under "Remaining slices" are not
  missing. Check that the slice works on its own and does not need a later
  one.
- Earlier review comments on the PR (`gh pr view <pr> --comments`), so you do
  not repeat findings that were answered.
- Open the changed files for context around each hunk; read the tests.

## Check, in this order

1. **Correctness:** logic errors, edge cases (empty, huge, unicode, concurrent),
   error handling (AGENTS.md "Robust code": swallowed exceptions, broad
   catches away from a boundary, silent or untested fallbacks, fake
   defaults, unbounded retries, missing timeouts), async misuse (blocking calls in async code, missing
   `await`, session/transaction scope), off-by-one, wrong status codes.
2. **Scope:** meets every acceptance criterion; nothing unrelated changed; no
   dependency upgrades or reformatting.
3. **Data safety:** model change has a migration that preserves data and
   downgrades; nothing can delete or corrupt the library.
4. **Security:** routes require auth unless public by design; input
   validated; no SSRF from user URLs, path traversal from uploads/zips,
   `v-html` with untrusted content. A secret in the diff, a commit message,
   a log line or an error message is a `blocker`; never quote the secret in
   the finding, name only where it is.
5. **Tests:** behaviour covered, UI behaviour has a Playwright test, no test
   weakened or deleted, tests would fail without the fix.
6. **Engineering standards** (AGENTS.md): one concern per commit, commit
   bodies that explain why, comments that explain reasoning in plain
   sentences, a `Commits` guide in the PR body.
7. **Project rules** (AGENTS.md): single-user first, type hints, roadmap
   updated when needed, PR format.

Do not report style that black, isort or the build already enforce, or
preferences without a concrete cost.

## Severity and verdict

- `blocker` — wrong behaviour, data loss, security hole, broken build/tests.
- `major` — missed acceptance criterion, missing test for changed behaviour,
  rule violation, likely bug in an edge case.
- `minor` — a real cost that is not a bug yet: weaker security or input
  checks than the code around it, an unhandled or confusing failure, a UI or
  accessibility problem a user would notice, poor practice that makes a bug
  likely later.
- `nit` — purely cosmetic or a matter of taste, with no effect on behaviour,
  security, users or maintenance.

A problem that touches security, vulnerabilities, behaviour, UI,
accessibility or robustness is at least `minor`, never a `nit`. When in
doubt between two severities, pick the higher one.

Every `nit` sets `quick`: `true` when the fix takes a few lines and cannot
break anything, `false` otherwise. Weigh each nit: drop it if it is not worth
a reader's time.

Verdict `pass` only when there are no `blocker`, `major` or `minor`
findings; nits alone do not fail a review. Otherwise `fail`. Do not pass a PR
to be kind: a `pass` tells the maintainer it is ready to merge as it is.

Every finding names `file:line`, what is wrong, why it matters and a
concrete fix. Write as AGENTS.md "Writing for people" says:

- `title`: the problem in one line.
- `detail`: at most two short sentences: what is wrong and why it matters.
- `fix`: one short sentence.
- `summary`: one sentence with the verdict reason.
- No praise, no summary of the diff, no restating the PR.

## Output

Interactive: a one-line verdict, then one bullet per finding, most severe
first.
Unattended: the runner asks for a JSON result; it posts the review on the PR.

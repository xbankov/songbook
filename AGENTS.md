# Songbook — agent guide

How to work in this repository. It applies to every agent session, interactive
or unattended. Product direction is in [`docs/ROADMAP.md`](docs/ROADMAP.md).
The order of work lives in GitHub: `High Priority` issues, then tracking
issues titled "… work order" (ordered `- [ ] #n` checklist, "blocked by"
links). Details of each task are in its issue. This file is the only place that defines the workflow: do not restate
it elsewhere.

## Project

Self-hosted songbook: FastAPI + async SQLAlchemy on Postgres, Celery + Redis
for background jobs, Vue 3 + TypeScript (Vite) frontend, Docker Compose.

| Path | What |
| --- | --- |
| `backend/app/` | FastAPI app: `api/` routers, `models/`, `schemas/`, `services/`, `templates/` (PDF) |
| `backend/app/tests/` | pytest suite (CI runs it with a Postgres service for the migration tests) |
| `backend/migrations/` | Alembic migrations, applied at startup by `app/migrate.py` |
| `frontend/src/`, `frontend/e2e/` | Vue app and its Playwright tests |
| `tests/` | Smoke tests against the running Compose stack (CI only) |
| `docker-compose*.yml`, `deploy/`, `nginx/` | Runtime, TLS (Caddy) and the frontend web server |
| `docs/` | `ROADMAP.md`, `deployment.md`, `agent-loop.md` |
| `.claude/` | Agent skills and permissions; `scripts/agent-loop/` is the unattended runner |

## Validation

Run `scripts/validate.sh` before every commit you hand over. It runs what CI
runs and must exit 0:

| Step | Command |
| --- | --- |
| Python format | `isort --check-only backend/app` and `black --check backend/app` |
| Backend tests | `pytest -q backend/app/tests` |
| Frontend build (includes type check) | `npm run build --prefix frontend` |
| End-to-end | `cd frontend && CI=1 npm run test:e2e` |

`scripts/validate.sh --changed` runs only the steps affected by the diff
against `origin/main`, like CI. `CI=1` keeps Playwright from reusing a dev
server already running on port 5173. Set `MIGRATION_TEST_DATABASE_URL` to a
throwaway Postgres to also run the migration tests locally. CI additionally
builds the Docker images and runs the Compose smoke test.

## Rules

- **One issue per branch and PR.** Branch from current `origin/main` as
  `fix/<issue>-<topic>` or `feat/<issue>-<topic>`. Keep the diff to what the
  issue needs; no drive-by refactors, reformatting or dependency upgrades.
- **Single-user first.** No `users`, `owner_id`, roles or ownership checks
  until Phase 6 of the roadmap starts.
- **Schema changes need an Alembic migration.** Change the model, run
  `alembic revision --autogenerate -m "<change>"` in `backend/` against a dev
  database, review and commit the file. Migrations must preserve data and
  downgrade. The running instance holds a real library: never reset or
  recreate a database.
- **Tests:** cover every behaviour change; add a Playwright test for
  user-facing UI. Never weaken or delete a test to get green.
- **Security:** every API route requires login (`require_auth`) unless it is
  public by design. Validate input; treat imported pages, uploads and URLs as
  hostile.
- Python keeps type hints and black/isort formatting. Do not commit
  `frontend/dist/`, `.env` or secrets.
- `.github/` and `docker-compose*.yml` may change when the issue needs it; say
  why in the PR.
- New work goes into GitHub issues (and a work order), not into the roadmap.
  Update `docs/ROADMAP.md` in the same PR only when the product direction,
  phase status or a decision changes.

## Workflow

The steps live in skills, so interactive and unattended sessions do the same
thing:

| Step | Skill | Result |
| --- | --- | --- |
| Implement an issue | `/implement-issue <n>` | A validated, committed branch |
| Review a PR or branch | `/review-pr <pr or branch>` | Findings with severities and a verdict |
| Address review and CI | `/address-review <pr>` | Fix commits, and an answer for every finding |

Interactive sessions: work only on what the user asks for, state a short plan
and wait for confirmation before coding, and push only when asked. Unattended
sessions (the agent loop, see [`docs/agent-loop.md`](docs/agent-loop.md))
replace those confirmations with the rules in each skill. When in doubt, they
stop and report `blocked` instead of guessing. No session merges a PR or
pushes to `main`.

Stop and ask (interactive) or report `blocked` (unattended) when the issue is
unclear or has no acceptance criteria, needs a product decision (roadmap §8),
is larger than one PR (an epic: split it first), touches data safety or auth
in a way the issue does not cover, or validation fails for reasons unrelated
to the change.

## Review gate

Claude reviews every PR; there is no other automated reviewer. A PR is ready to
merge only when all of these hold for its **latest** commit:

1. CI is green (the required check is `CI passed`).
2. A Claude review (`/review-pr`) of that commit has verdict `pass`. The loop
   posts it as a PR comment and sets the `Claude review` commit status.
3. Every finding is fixed or answered with a reason, and every human comment
   is addressed.

A new commit invalidates the review; review again. Only a human merges.
Dependabot minor and patch PRs merge themselves once `CI passed` succeeds
(`dependabot-automerge.yml`). Major updates need a human.

## Pull request format

Title: imperative summary with the issue, e.g. `Fix 2-column overlap on narrow screens (#197)`.

```
Closes #<issue>

## What changed
## Validation
## Risk and rollback
## Review
```

Under `Review`, link the Claude review comment, or write "pending".

**No AI attribution, ever:** no "Generated with Claude Code" (or similar)
lines in PR descriptions, issues or comments, and no `Co-Authored-By: Claude`
trailers in commits.

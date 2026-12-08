# Contributing to Songbook

Thanks for helping. This page tells you where things are. The rules
themselves live in [AGENTS.md](AGENTS.md), for people and agents alike, so
they are written down only once.

## Before you start

- Check the open issues. The order of work is in the `High Priority` issues
  and the "work order" tracking issues; product direction is in
  [docs/ROADMAP.md](docs/ROADMAP.md).
- For a bug or a new idea, open an issue first with the templates offered on
  "New issue". Larger changes need agreement on the issue before code.
- Report security problems privately: see [SECURITY.md](SECURITY.md).

## Development setup

- Running the stack and the frontend dev server: README
  ["Development"](README.md#development).
- Production-like setup and HTTPS: [docs/deployment.md](docs/deployment.md).

## Making a change

- Branch names, one issue per PR, small diffs, migrations and tests:
  AGENTS.md ["Rules"](AGENTS.md#rules).
- Code quality, commit messages and comments: AGENTS.md
  ["Engineering standards"](AGENTS.md#engineering-standards). Commit and PR
  titles are conventional commits, e.g.
  `fix(api): handle an unknown sort field (#210)`; see AGENTS.md
  ["Commits"](AGENTS.md#commits).
- Run `scripts/validate.sh` before you open a PR. It runs what CI runs; see
  AGENTS.md ["Validation"](AGENTS.md#validation).

## Pull requests

- The PR template follows AGENTS.md
  ["Pull request format"](AGENTS.md#pull-request-format). Fill in every
  section.
- What a PR needs before it is merged: AGENTS.md
  ["Review gate"](AGENTS.md#review-gate). Only the maintainer merges.

## License

Songbook is licensed under [GPL-3.0](LICENSE). By contributing, you agree
that your contribution is licensed under the same terms.

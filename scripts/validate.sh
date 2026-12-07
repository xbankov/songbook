#!/usr/bin/env bash
# Run the checks CI runs (see AGENTS.md "Validation").
#
#   scripts/validate.sh            all steps
#   scripts/validate.sh --changed  only the steps affected by the diff against
#                                  origin/main (same path rules as CI)
#   scripts/validate.sh backend frontend e2e docker   chosen steps
#
# Uses ./.venv/bin when it exists, otherwise the tools on PATH.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
[[ -d .venv/bin ]] && export PATH="$PWD/.venv/bin:$PATH"

# CI lints with this image through the docker step. Keep it in step with the
# hadolint version in .pre-commit-config.yaml.
HADOLINT_IMAGE="hadolint/hadolint:v2.16.1"

steps=()
if [[ "${1:-}" == "--changed" ]]; then
  base="$(git merge-base origin/main HEAD)"
  changed="$( { git diff --name-only "$base"; git ls-files --others --exclude-standard; } | sort -u)"
  if grep -qE '^(backend/|tests/|pyproject\.toml$|\.github/workflows/system\.yaml$)' <<<"$changed"; then
    steps+=(backend)
  fi
  if grep -qE '^(frontend/|\.github/workflows/system\.yaml$)' <<<"$changed"; then
    steps+=(frontend e2e)
  elif grep -qE '(\.(md|ya?ml|json)|^\.prettierignore)$' <<<"$changed"; then
    # Repo text files only need the Prettier check in the frontend step.
    steps+=(frontend)
  fi
  if grep -qE '(^|/)Dockerfile$|^\.hadolint\.yaml$|^scripts/validate\.sh$' <<<"$changed"; then
    steps+=(docker)
  fi
elif (( $# )); then
  steps=("$@")
else
  steps=(backend frontend e2e docker)
fi

if (( ${#steps[@]} == 0 )); then
  echo "validate: nothing to check for this diff."
  exit 0
fi

run() {
  echo "validate: $*"
  "$@"
}

# Lints the Dockerfiles with the settings in .hadolint.yaml. Uses hadolint
# from PATH, otherwise its Docker image; fails when neither is available so
# the step is never skipped silently.
lint_dockerfiles() {
  local files=(backend/Dockerfile frontend/Dockerfile)
  if command -v hadolint >/dev/null; then
    run hadolint -c .hadolint.yaml "${files[@]}"
  elif command -v docker >/dev/null; then
    run docker run --rm -v "$PWD:/repo:ro" -w /repo "$HADOLINT_IMAGE" \
      hadolint -c .hadolint.yaml "${files[@]}"
  else
    echo "validate: hadolint not found. Install it (https://github.com/hadolint/hadolint#install)" >&2
    echo "validate: or install Docker to run $HADOLINT_IMAGE." >&2
    exit 1
  fi
}

for step in "${steps[@]}"; do
  case "$step" in
    backend)
      run isort --check-only backend/app
      run black --check backend/app
      run pytest -q backend/app/tests
      ;;
    frontend)
      run npm run format:check --prefix frontend
      run npm run test:unit --prefix frontend
      run npm run build --prefix frontend
      ;;
    e2e)
      (cd frontend && CI=1 run npm run test:e2e)
      ;;
    docker)
      lint_dockerfiles
      ;;
    *)
      echo "validate: unknown step '$step' (backend, frontend, e2e, docker)" >&2
      exit 2
      ;;
  esac
done
echo "validate: OK (${steps[*]})"

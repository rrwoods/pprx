## Agent skills

### Issue tracker

GitHub issues (via `gh` CLI). See `docs/agents/issue-tracker.md`.

### Triage labels

Five canonical triage roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Product Vision

For the long-term destination, core architectural invariants, and non-goals, see `VISION.md`. Consult before proposing high-level specs or major architectural direction.

### Domain docs

Single-context layout (`GLOSSARY.md` + `docs/adr/`). See `docs/agents/domain.md`.

### Architecture docs

- `docs/architecture.md`: Transitional scaffold for cross-cutting pipelines and operational landmines.
  - **Pruning gate**: Whenever refactoring or adding tests to areas documented here, check if the complexity has been pushed behind clean seams or codified into tests. If so, propose deleting this document.

## Python environment

Run all Python through the `pprx` virtualenv's interpreter, `~\Envs\pprx\Scripts\python.exe` (macOS/Linux: `~/.virtualenvs/pprx/bin/python`). Django and everything in `pprxweb/requirements.txt` live there, and it runs inside the sandbox:
- `~\Envs\pprx\Scripts\python.exe pprxweb\manage.py check`
- `~\Envs\pprx\Scripts\python.exe -m pip list`

Bare `python` is the system interpreter, which has no Django. Humans enter the env with `workon pprx`, but that is a `cmd` batch file whose activation stays inside its own child process, so it never reaches an agent's shell. If the interpreter path is missing, ask the user where their `pprx` env lives (setup steps: `README.md` → Local Setup).

## Workflow and git conventions

### Branching & staging

- **`main` vs `prod`**: `main` auto-deploys to `pprx-staging` (`pprx_staging`); `prod` auto-deploys to `pprx-prod` (`pprx.gg`, `ebdb`). Open PRs against `main`; promotion to `prod` is a fast-forward via **Actions → Promote to prod** (`.github/workflows/promote-to-prod.yml`; UI merges to `prod` are blocked by `.github/workflows/forbid-prod-ui-merge.yml`). See `docs/runbooks/promote-to-prod.md`.
- **Staging operations**: See `docs/runbooks/staging-operations.md` for staging guards and the prod-to-staging DB refresh runbook (`scripts/clone_prod_to_staging.ps1`, `scripts/sanitize_staging.sql`).

### Git conventions

Prefer linear git history:
- **Versioned JS**: When editing a versioned file in `pprxweb/scorebrowser/static/` (`*-X.Y.Z.js`), rename it with a semantic-version bump strictly newer than the highest existing version across all such JS files (`Z` for patches, `Y` for added functionality, `X` for breaking changes) and update `{% static %}` references in templates (enforced by `scripts/check_js_versions.py`).
- **Line endings**: Universal LF is strictly enforced. Automated pre-commit hook runs `scripts/check-lf.ps1 -Fix` followed by `git update-index --again`.
- **Synchronous commit execution**: Set `WaitMsBeforeAsync: 10000` when executing `git commit` so pre-commit hooks complete synchronously.
- **Commit subject length**: Commit subject lines must be 50 characters or fewer (enforced by `.git/hooks/commit-msg`).
- **Reactive wakeup on background tasks**: When a command runs as an asynchronous background task or a subagent is launched, immediately yield the turn without querying `manage_task status` or calling `schedule`. Rely exclusively on the system's reactive wakeup message to resume execution.


Read this when a command hangs or prompts, before touching a credential, container configuration, hook, or check configuration, or when asked what this environment can reach.

# Agent Environment

## Where you run

Work runs either inside the dev container defined in `.devcontainer/devcontainer.json` (Ubuntu Noble base image with Docker-in-Docker, Git, Git LFS, GitHub CLI, `kubectl`/`helm`/`minikube`, Nix with flakes enabled, Python, `k3d`, the `agy` CLI, and `mise`) or in a cloud workspace bootstrapped from `.agents/environment.json` via `.agents/setup_environment.sh`. Outbound network access is open to public registries and hosts (`nvcr.io`, `docker.io`, `ghcr.io`, `update.k3s.io`, `github.com`).

## Credentials

- `GITHUB_TOKEN`: in GitHub Actions, scoped per job (`contents: read` by default; `packages: read` in the `plan` and `attest` jobs; `packages: write` in the `build-and-push`, `retag`, and `sign` jobs; `id-token: write` in the `attest` and `sign` jobs; `attestations: write` only in the `attest` job).
- Local `git` and `gh` credentials: supplied by the host or workspace environment.

Never print, copy, or commit a credential's value. Never widen a token or add a credential; ask the owner.

## Tools

| Tool | Use it for | Reaches |
| --- | --- | --- |
| `just` | Unified task runner and repo checks (`justfile`, `just/*.just`) | Local workspace; Docker or registries only when invoked |
| `mise` | Installs pinned CLI tools declared in `mise.toml` | Local tool store and public release downloads |
| `shellcheck` | Lint Bash scripts | Local files (read-only) |
| `hadolint` | Lint `Dockerfile` | Local files (read-only) |
| `actionlint` | Lint GitHub Actions workflows | Local files (read-only) |
| `betterleaks` | Secret scanning on staged diffs, working tree, and Git history | Local repo (read-only) |
| `lefthook` | Git pre-commit hook runner configured in `lefthook.yml` | Local Git hooks |
| `jq` | Validate and query JSON files | Local files (read-only) |
| `k3d` | Local K3s-in-Docker cluster CLI (used for manual GPU tests) | Local Docker engine |
| `uv` | Python helper runner for bundled tools | Local cache and PyPI when requested |
| `python3` | Version resolution, unit tests, and check recipes | Local files; public registries in `scripts/resolve_versions.py` |
| `docker` | Build and smoke-test container images | Local Docker daemon and registries on pull/push |
| `gh` | Read GitHub PRs, runs, and APIs (writes require authorisation) | GitHub API for this repository |

Physical NVIDIA GPUs are not guaranteed in dev or CI environments; never assume `nvidia-smi` or `--gpus all` is available.

## Files you must not change

Hard read-only (never edit as an agent; report if one blocks a task):

- `.github/workflows/secret-scan.yml` (by convention)
- The `betterleaks` hook in `lefthook.yml` (by convention)
- `.agents/knowledge/authority.md` (by convention)

Soft read-only (see `.agents/knowledge/checks.md` for the rule against weakening checks):

- `mise.toml`, `flake.nix`, `lefthook.yml`, `justfile`, `just/*.just`
- `.github/workflows/ci.yml`, `.github/workflows/build-and-push.yml`

A refusal from a hook, permission rule, or platform check is a policy boundary, not a fault: do not retry it by another route; report the refused action.

## Non-interactive commands

Run project commands through `just`; it exports `PAGER=cat`, `GIT_PAGER=cat`, and `GIT_TERMINAL_PROMPT=0`. When invoking a tool directly, set those variables on the command line.

`CI=true` is intentionally not exported globally in `justfile` because `.agents/setup_environment.sh` skips local plugin installation when `CI=true` or `GITHUB_ACTIONS=true`.

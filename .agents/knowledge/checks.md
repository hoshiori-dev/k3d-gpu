Read this when changing a check, a hook, or a CI workflow, or when a check fails.

# Checks

Commit-hook budget: 10 seconds on a typical commit.

## Where each check runs

| Check | Tool | Hook | Recipe | CI job |
| --- | --- | --- | --- | --- |
| Secret scan | `betterleaks` | yes (staged diff) | `just secret-scan` | `Secret Scan / betterleaks` |
| Shell lint | `shellcheck` | yes (`*.sh`) | `just lint` | `CI / lint-and-test` |
| Dockerfile lint | `hadolint` | yes (`Dockerfile`) | `just lint` | `CI / lint-and-test` |
| Workflow lint | `actionlint` | yes (`.github/workflows/*.{yml,yaml}`) | `just lint` | `CI / lint-and-test` |
| JSON validation | `jq` | no (fast in `just lint`) | `just lint` | `CI / lint-and-test` |
| Unit tests | `python3 -m unittest` | yes (`*.py`) | `just test` | `CI / lint-and-test` |
| Structure & parity | Python in `just/checks.just` | yes (workflows, `mise.toml`, `flake.nix`) | `just check-structure` | `CI / lint-and-test` |
| Container smoke build | `scripts/build.sh` + `scripts/smoke-test.sh` | no (over budget) | `just smoke` | `CI / build-smoke` |
| Harness integrity (advisory) | Python in `just/harness.just` | no | `just check-harness` | `CI / harness-check` (non-blocking) |

`CI / ci-gate` passes only when `lint-and-test` and `build-smoke` both succeed; a skipped, cancelled, or failed blocking job fails `ci-gate`. `CI / harness-check` runs with `continue-on-error: true` and does not block `ci-gate`.

## Changing a rule

The files below are soft read-only: an agent may edit them, but never to weaken a lint, test, structure, or build rule, and never to delete an assertion, so that a failing check passes. When a check fails, fix the code; make an adjustment that preserves the rule's invariant (with the reason beside it); or propose the rule change to the user and wait.

- `mise.toml`, `flake.nix`
- `lefthook.yml` (outside the `betterleaks` hook)
- `justfile`, `just/*.just`
- `.github/workflows/ci.yml`, `.github/workflows/build-and-push.yml`

Hard read-only, never changed by an agent:

- `.github/workflows/secret-scan.yml`
- The `betterleaks` hook in `lefthook.yml`
- `.agents/knowledge/authority.md`

A refusal from any of these is a policy boundary; report it.

## Custom checks

- `just check-structure` (Python stdlib embedded in `just/checks.just`):
  1. Every workflow under `.github/workflows/*.{yml,yaml}` declares top-level `permissions: {}`. Fix: add `permissions: {}` and grant minimal permissions per job.
  2. Every external `uses:` target is pinned to a 40-character lowercase commit SHA (local `./` and `docker://` are exempt). Fix: pin `owner/repo@<40-hex> # vX.Y.Z`.
  3. Every `actions/checkout` step sets `persist-credentials: false`. Fix: add `with: { persist-credentials: false }`.
  4. Every tool in `mise.toml` `[tools]` is present in `flake.nix` `devShells.default.packages`. Fix: add the missing package to `flake.nix`.

## Output

All checks keep their native tool output without wrapper parsers or `| grep` filters.

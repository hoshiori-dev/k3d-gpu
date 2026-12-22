Read this when checking or changing the harness itself, or when a premise in AGENTS.md no longer holds.

# Harness Decisions

Settled on 2026-12-22.

## Conditions

| Condition | Value | How it was settled |
| --- | --- | --- |
| Hosting platform | GitHub (`hoshiori-dev/k3d-gpu`) | observed (`git remote -v`, `.github/workflows/`) |
| Cost of a wrong change | Could publish broken public GHCR images (`stable`/`latest`) or weaken GitHub Actions least-privilege security | answered |
| Maintenance horizon | Long-term use; low churn unless upstream K3s, NGC CUDA, or GitHub Actions change | answered |
| Who relies on conventions | Single maintainer; repository and GHCR images are public | answered |
| Review & isolation | Human reviews between tasks (before merge); agents run in Dev Container or cloud workspace | answered |
| Goal statability | Change goals and acceptance criteria can be stated before edits start | answered |
| Clients & weakest model | Antigravity and Codex (Claude Code excluded); mid-high or frontier models | answered |
| Concurrency | One agent writes to the repository at a time | assumed, not corrected |

## Key Cross-Layer Decisions

- **Single root `AGENTS.md` without `CLAUDE.md` or `.claude/`**: both supported clients load `AGENTS.md` natively, and Claude Code is not supported. **Why**: avoids duplicated instructions and unused client files.
- **`mise.toml` and `flake.nix` own tools only; `justfile` and `just/*.just` own all tasks and repository checks**: keeps `scripts/` strictly for image build, release, and smoke scripts. **Why**: prevents mixing governance checks into product scripts and keeps one task-runner entry for hooks, CI, and agents.
- **Deterministic structure checks plus single CI summary job (`CI / ci-gate`)**: enforces workflow `permissions: {}`, 40-character SHA pinning, `persist-credentials: false`, and `mise.toml`/`flake.nix` parity automatically. **Why**: protects public GHCR publishing and allows branch protection to require a single stable check name.
- **Advisory harness self-check (`just check-harness`)**: detects broken routes, line-budget drift, missing recipes, and `README.md`/`README.zh.md` structural mismatch without blocking urgent merges. **Why**: suits long-term, low-churn maintenance where months pass between edits.
- **Human-applied remote GitHub settings**: branch protection and required status checks are documented as exact commands rather than automated by agents. **Why**: keeps remote security changes under explicit human control.

## Left out on purpose

Nothing. All seven harness areas are configured; Claude Code files are excluded per the supported-client decision above.

## Source of truth

`AGENTS.md` premises and this file stay in step; when the project's situation or cross-layer design changes, both change in the same edit after user agreement.

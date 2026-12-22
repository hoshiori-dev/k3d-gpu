Read this when reviewing a pull request, classifying review findings, or evaluating merge readiness.

# Code Review Standards

Objective severity criteria, domain acceptance bars, and merge readiness standards for human reviewers and review agents.

## Severity Criteria

| Severity | Definition | Merge Rule | Representative Examples |
| --- | --- | --- | --- |
| **P0** (Blocking — Security / Governance) | Violates a security invariant in `.agents/knowledge/threat-model.md`, widens privileges, leaks secrets, weakens a gate, or enables unauthorized publishing | Must be resolved before merge | Missing `permissions: {}`, unpinned action SHA, `${{ ... }}` in `run:`, `pull_request_target`, checkout in `attest`/`sign`, weakened check or hook, committed secret |
| **P1** (Blocking — Correctness / Image Integrity) | Breaks container startup, multi-arch builds, version/alias resolution, or provenance/signature validity | Must be resolved before merge | `Dockerfile` overwriting `/bin` or `/lib` usr-merge symlinks, `COPY` after `VOLUME /var/lib/rancher/k3s`, duplicate `RuntimeClass/nvidia`, broken `arm64/v8` normalization, stale moving aliases on promotion |
| **P2** (Material — Coverage / Edge Case / Drift) | Missing regression coverage, unhandled edge case, boundary drift, or documentation/harness mismatch | Resolve, or document an explicit rationale for deferring | Missing unit test for a bug fix, `README.md`/`README.zh.md` structural drift, stale permissions table in `.agents/knowledge/environment.md`, non-image scripts placed in `scripts/` |
| **Nit** (Non-blocking) | Minor naming, phrasing, or formatting preference with no correctness, security, or maintainability impact | Optional; does not block merge | Comment polish, wording tweak |

## Domain Acceptance Bars

- **Workflows & Supply Chain (`.github/workflows/`)**: satisfies invariants `T1`–`T3` in `.agents/knowledge/threat-model.md`; every job defines an explicit `timeout-minutes`; changes to job permissions, signing, or schedules match `README.md`, `README.zh.md`, and `.agents/knowledge/environment.md`.
- **Container Image & Manifests (`Dockerfile`, `manifests/`)**: satisfies invariants `T4` and `T7`; preserves Ubuntu usr-merge symlinks (`/bin`, `/lib`) and `/etc/{passwd,group,os-release}` (never `COPY --from=k3s / /`); places all `/var/lib/rancher/k3s` copies before `VOLUME /var/lib/rancher/k3s`; omits duplicate `RuntimeClass/nvidia` (built into K3s v1.29+); includes `just smoke` evidence.
- **Scripts & Tests (`scripts/`, `tests/`)**: `scripts/` contains image build, release, and smoke scripts only (repo/harness checks belong in `just/`); Python scripts rely on the standard library only; external inputs pass strict allowlist validation; OCI platform checks normalize `linux/arm64/v8` to `linux/arm64`; promoted releases reconcile moving aliases (`v<major>.<minor>`, `stable`, `latest`); bug fixes include failing-then-passing regression tests.
- **Tooling, Checks & Docs (`mise.toml`, `flake.nix`, `just/`, `lefthook.yml`, `README.md`, `README.zh.md`, `AGENTS.md`, `.agents/knowledge/`)**: `mise.toml` declares tools only with `flake.nix` parity; no check, hook, or assertion is weakened to pass; pre-commit hooks stay within the 10-second budget; `README.md` and `README.zh.md` maintain structural mirror parity (`README.md` is authoritative); knowledge docs open with `Read this when ` and are routed from `AGENTS.md`; commits, PR bodies, and review replies follow Conventional Commits with no AI or tool attribution.

## Merge Readiness Bar

A pull request is ready to merge only when all conditions below hold:

- Required status checks (`CI / ci-gate` and `Secret Scan / betterleaks`) and local `just check` pass; any `CI / harness-check` findings are resolved or explicitly accounted for.
- All `P0` and `P1` findings are resolved with verified evidence, and every `P2` finding is either resolved or explicitly justified in its review thread.
- Unverified physical NVIDIA GPU checks (and, when release/signing workflows change, post-merge GHCR visibility, `gh attestation verify`, and `cosign verify` checks) are explicitly declared in the PR description.
- Outward/irreversible actions and remote setting changes remain human-approved per `.agents/knowledge/authority.md`.

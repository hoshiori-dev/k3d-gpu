Read this when calling a task done, when a check fails, or when verifying container image changes.

# Verifying Work

## Commands

| When | Command | Takes | Prints |
| --- | --- | --- | --- |
| Before calling a task done | `just check` | under 1 s | test, lint, structure-check, and secret-scan summaries; exits non-zero on failure |
| One test module or test case | `just test-one <target>` | under 1 s | verbose unittest output for that target |
| Live NGC/K3s version lookup | `just resolve --smoke` | 5–15 s | resolved JSON plan (requires outbound network) |
| Local container smoke check | `just smoke` | 1–3 min | builds `k3d-gpu:local`, checks binaries/symlinks/manifest, removes image |

A red result is fixed in the code or implementation. Never change a test, an expected output, or a threshold just to make a check pass.

## Tests

- Unit tests use Python stdlib `unittest` under `tests/`.
- Run a scoped module quickly with `just test-one tests.test_resolve_versions`.
- Bug fixes start with a test that fails for the reported reason.

## Evidence

Include the exact verification commands run and their outcomes (pass/fail summary and exit status) in the final task message and pull request description.

## A human verifies

Automated checks do not require or detect a physical NVIDIA GPU. Report these items as unverified when no GPU host is available:

- On a Docker host with an NVIDIA driver and NVIDIA Container Toolkit configured for Docker, create a cluster with `k3d cluster create gpu-dev --image <image> --gpus all`, apply `examples/cuda-vector-add.yaml`, and confirm `kubectl logs -f cuda-vector-add` ends with `Test PASSED`.
- After publishing to GHCR, confirm package visibility, verify provenance with `gh attestation verify oci://ghcr.io/hoshiori-dev/k3d-gpu:stable --owner hoshiori-dev`, and verify the Cosign v3 signature with `cosign verify --certificate-identity "https://github.com/hoshiori-dev/k3d-gpu/.github/workflows/build-and-push.yml@refs/heads/main" --certificate-oidc-issuer "https://token.actions.githubusercontent.com" ghcr.io/hoshiori-dev/k3d-gpu:stable`.

## Summary

<!-- Briefly describe what changed and why. -->

## Verification

<!-- List exact commands run and their results (e.g. `just check`, `just smoke`, `just check-harness`). -->

- [ ] `just check` passed

## Manual GPU / Release Checks

- [ ] Physical NVIDIA GPU check (`k3d cluster create gpu-dev --image <image> --gpus all` + `examples/cuda-vector-add.yaml` -> `Test PASSED`) verified, or marked unverified because no GPU host is available
- [ ] Workflow least-privilege permissions (`permissions: {}`, SHA-pinned actions, `persist-credentials: false`, zero-checkout `attest`/`sign`) reviewed when `.github/workflows/` changed
- [ ] Security invariants (`.agents/knowledge/threat-model.md`) and merge readiness bar (`.agents/knowledge/code-review.md`, no AI/tool attribution) satisfied

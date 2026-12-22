<h1 align="center">k3d-gpu</h1>

<p align="center">
  GPU-enabled <a href="https://k3s.io/">K3s</a> node images for <a href="https://k3d.io/">k3d</a>,<br>
  built automatically on the latest NVIDIA NGC CUDA base image and published to GHCR.
</p>

<p align="center">
  <b>English</b> · <a href="README.zh.md">简体中文</a>
</p>

<p align="center">
  <a href="https://github.com/hoshiori-dev/k3d-gpu/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/hoshiori-dev/k3d-gpu/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/hoshiori-dev/k3d-gpu/actions/workflows/build-and-push.yml"><img alt="Build and Push" src="https://github.com/hoshiori-dev/k3d-gpu/actions/workflows/build-and-push.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/hoshiori-dev/k3d-gpu"></a>
</p>

<p align="center">
  <a href="#how-it-works">How It Works</a> · <a href="#image-tags--labels">Tags & Labels</a> ·
  <a href="#quick-start">Quick Start</a> · <a href="#building-locally">Build Locally</a> ·
  <a href="#automation--manual-runs">Automation</a> · <a href="#security--supply-chain">Security</a> ·
  <a href="#development-environment">Dev Environment</a> · <a href="#references">References</a>
</p>

## How It Works

Upstream `rancher/k3s` images are based on Alpine/scratch, where the NVIDIA Container Toolkit is not supported. This
repository builds multi-architecture (`linux/amd64`, `linux/arm64`) K3s node images ready for GPU workloads in `k3d`:

1. Reads supported CUDA minor versions and defaults from [`versions.json`](versions.json) (default: `13.2`, `13.4`,
   `13.5` with `13.5` as the default CUDA version and `3` active K3s minor channels).
2. Queries NVIDIA NGC (`nvcr.io/nvidia/cuda`) once per run and resolves the newest multi-arch
   `<cuda>-base-ubuntu<version>` image tag and immutable `sha256` digest for each configured CUDA minor version.
3. Queries `https://update.k3s.io/v1-release/channels` for the latest `stable` release and the newest active minor
   channels, excluding pre-releases (`-alpha`, `-beta`, `-rc`).
4. Checks GHCR (`ghcr.io/hoshiori-dev/k3d-gpu:<k3s-tag>-cu<M><m>`) and queues builds **only for K3s × CUDA pairs not
   yet published** (while reconciling any stale moving or default aliases via a separate `retag` job).
5. Builds queued K3s × CUDA pairs in parallel as a GitHub Actions matrix (with per-CUDA BuildKit cache scopes
   `scope=cuda-<M>.<m>`) using digest-pinned `FROM` arguments, pushes to GHCR, uploads validated digest subjects,
   records SLSA build provenance attestations, and signs each published digest with keyless Cosign v3 (new Sigstore
   bundle / OCI referrers format).

Each image contains:

- The latest multi-arch `nvcr.io/nvidia/cuda:<X.Y.Z>-base-ubuntu<YY.MM>` base image.
- `nvidia-container-toolkit` installed from NVIDIA's signed APT repository and configured for `containerd` via
  `nvidia-ctk runtime configure --runtime=containerd`.
- K3s binaries (`/bin`), CNI/data directory (`/var/lib/rancher/k3s`), and timezone data (`/usr/share/zoneinfo`) copied
  from `docker.io/rancher/k3s` without overwriting Ubuntu's usr-merge symlinks or `/etc/{passwd,group,os-release}`.
- The [NVIDIA device plugin](https://github.com/NVIDIA/k8s-device-plugin) DaemonSet auto-deploy manifest baked into
  `/var/lib/rancher/k3s/server/manifests/nvidia-device-plugin-daemonset.yaml` (with `runtimeClassName: nvidia` and
  `FAIL_ON_INIT_ERROR=false`; `RuntimeClass/nvidia` itself is omitted because K3s v1.29+ ships it built in via
  `manifests/runtimes.yaml`).

## Image Tags & Labels

All images are published to `ghcr.io/hoshiori-dev/k3d-gpu`:

| Tag | Meaning |
| --- | --- |
| `v<major>.<minor>.<patch>-k3s<n>-cu<M><m>` | Exact K3s × CUDA matrix primary tag (e.g. `v1.36.8-k3s1-cu132`, `+` replaced with `-`). Used as the GHCR skip-if-exists check unless `force_rebuild` is set. |
| `v<major>.<minor>-cu<M><m>` | Moving alias pointing to the latest published patch release of that active K3s minor channel for CUDA `<M>.<m>` (e.g. `v1.36-cu132`). |
| `stable-cu<M><m>` / `latest-cu<M><m>` | Moving aliases pointing to the current K3s `stable` channel release for CUDA `<M>.<m>`. |
| `v<major>.<minor>.<patch>-k3s<n>` | Unqualified K3s exact release alias pointing to the default CUDA build (e.g. `13.5`). |
| `v<major>.<minor>` | Moving alias pointing to the latest published patch release of that active K3s minor channel with the default CUDA version. |
| `stable` | Moving alias pointing to the current K3s `stable` channel release with the default CUDA version. |
| `latest` | Moving alias matching `stable`. |

> [!NOTE]
> Supported CUDA minor versions (`13.2`, `13.4`, `13.5`), the default CUDA version (`13.5`), and the K3s minor channel
> count (`3`) are maintained in [`versions.json`](versions.json). Each CUDA minor resolves to its newest multi-arch
> NGC patch image at build time; existing matrix tags are skipped unless `force_rebuild` is set.

Standard OCI labels and custom metadata labels are attached to every image:

- `org.opencontainers.image.base.name` / `org.opencontainers.image.base.digest` — exact NGC CUDA base tag and digest
- `io.hoshiori.k3d-gpu.k3s-tag` / `io.hoshiori.k3d-gpu.k3s-digest` — exact K3s OCI tag and index digest
- `io.hoshiori.k3d-gpu.cuda-minor` — configured CUDA minor version (e.g. `13.5`)
- `io.hoshiori.k3d-gpu.cuda-tag` / `io.hoshiori.k3d-gpu.cuda-digest` — exact NGC CUDA base tag and index digest
- `io.hoshiori.k3d-gpu.device-plugin-version` — bundled NVIDIA device plugin version

Inspect the labels of a published image without pulling all layers:

```bash
docker buildx imagetools inspect --format '{{json .Image.Config.Labels}}' \
  ghcr.io/hoshiori-dev/k3d-gpu:stable | jq
```

## Quick Start

### Prerequisites

On the Docker host:

- NVIDIA GPU driver compatible with your workload's CUDA version
- [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html)
  configured for Docker
- Docker Engine / BuildKit
- [`k3d`](https://k3d.io/) v5+
- [`kubectl`](https://kubernetes.io/docs/reference/kubectl/)

### Create a GPU Cluster

```bash
k3d cluster create gpu-dev \
  --image ghcr.io/hoshiori-dev/k3d-gpu:stable \
  --gpus all
```

### Verify with the Sample Pod

Deploy [`examples/cuda-vector-add.yaml`](examples/cuda-vector-add.yaml):

```bash
kubectl apply -f examples/cuda-vector-add.yaml
kubectl wait --for=condition=Ready pod/cuda-vector-add --timeout=120s || true
kubectl logs -f cuda-vector-add
```

Expected output ends with `Test PASSED`.

> [!IMPORTANT]
> K3s defines `RuntimeClass/nvidia` automatically without changing the default runtime (`runc`). Every GPU Pod must
> explicitly set `runtimeClassName: nvidia` and request `nvidia.com/gpu` resources, as shown in
> [`examples/cuda-vector-add.yaml`](examples/cuda-vector-add.yaml).

## Building Locally

[`scripts/build.sh`](scripts/build.sh) automatically resolves the latest multi-arch NGC CUDA base image and the latest
stable K3s release (both pinned by `sha256` digest) and builds for the host architecture by default:

```bash
bash scripts/build.sh
```

Override versions or push multi-arch images explicitly:

```bash
# Override a CUDA minor version (resolves its newest multi-arch NGC base tag)
CUDA_VERSION=13.2 bash scripts/build.sh

# Override specific tags
K3S_TAG=v1.37.4-k3s1 CUDA_TAG=13.5.1-base-ubuntu26.04 bash scripts/build.sh

# Build and push multi-arch image
PUSH=true IMAGE_REPO=<owner>/k3d-gpu bash scripts/build.sh
```

Run container smoke checks (works without a physical GPU):

```bash
bash scripts/smoke-test.sh ghcr.io/hoshiori-dev/k3d-gpu:v1.37.4-k3s1 v1.37.4-k3s1
```

## Automation & Manual Runs

The [`Build and Push`](.github/workflows/build-and-push.yml) workflow reads defaults from [`versions.json`](versions.json) and runs:

- **Daily** at `03:18 UTC` (`schedule: cron: "18 3 * * *"`), resolving the newest multi-arch NGC base image for each
  configured CUDA minor version and building any missing K3s × CUDA matrix pairs.
- **Manually** via `workflow_dispatch` with optional inputs:

| Input | Default | Description |
| --- | --- | --- |
| `k3s_tag` | `""` | Optional K3s release tag override (e.g. `v1.37.4+k3s1` or `v1.37.4-k3s1`). |
| `cuda_versions` | `""` | Optional comma-separated CUDA minor versions override (defaults to `versions.json`). |
| `default_cuda` | `""` | Optional default CUDA minor version override (defaults to `versions.json`). |
| `cuda_tag` | `""` | Optional exact NGC `nvidia/cuda` base tag override (e.g. `13.5.1-base-ubuntu26.04`). |
| `force_rebuild` | `false` | Rebuild even if the target matrix tag already exists on GHCR. |

## Security & Supply Chain

- **Least-privilege GitHub Actions**: every workflow sets top-level `permissions: {}` and grants only the minimum
  required permissions per job.
- **Isolated job boundaries**:
  - `plan` has `contents: read` and `packages: read`.
  - `build-and-push` runs as a parallel matrix with `contents: read` and `packages: write`, uploading one validated
    digest subject artifact per published image.
  - `retag` has `packages: write`, with **no repository checkout**, and reconciles stale moving/default aliases to
    existing digests.
  - `attest` has `id-token: write`, `attestations: write`, and `packages: read`, with **no repository checkout**, and
    consumes only validated 64-character hex digests downloaded from the matrix subject artifacts.
  - `sign` has `id-token: write` and `packages: write`, with **no repository checkout**, and signs each validated
    image digest using keyless Cosign v3 (Sigstore bundle stored via OCI referrers).
- **SHA-pinned actions**: every third-party GitHub Action is pinned to an immutable 40-character commit SHA.
- **No script injection**: workflow expressions (`${{ ... }}`) are never interpolated directly inside `run:` blocks;
  they are passed through `env:` variables and validated by `scripts/resolve_versions.py`.
- **Digest-pinned images & verified APT key**: `nvcr.io/nvidia/cuda`, `docker.io/rancher/k3s`, and the bundled `nvcr.io/nvidia/k8s-device-plugin` DaemonSet image are pinned by `sha256` digest, and the NVIDIA APT repository GPG primary key fingerprint is verified before trusting the keyring.
- **No persisted credentials & bounded runtime**: every `actions/checkout` sets `persist-credentials: false`, and every
  job sets an explicit `timeout-minutes`.
- **Secret scanning**: [`.github/workflows/secret-scan.yml`](.github/workflows/secret-scan.yml) scans the full Git
  history with `betterleaks`.

Verify a published image's build provenance with the GitHub CLI:

```bash
gh attestation verify oci://ghcr.io/hoshiori-dev/k3d-gpu:stable --owner hoshiori-dev
```

Verify a published image's Cosign v3 signature (Sigstore bundle via OCI referrers):

```bash
cosign verify \
  --certificate-identity "https://github.com/hoshiori-dev/k3d-gpu/.github/workflows/build-and-push.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  ghcr.io/hoshiori-dev/k3d-gpu:stable
```

## Development Environment

Development tools (`actionlint`, `betterleaks`, `hadolint`, `jq`, `just`, `k3d`, `lefthook`, `shellcheck`, and `uv`) are
declared in [`mise.toml`](mise.toml) and [`flake.nix`](flake.nix):

- **mise**: `mise.toml` declares pinned tool versions only; run `mise install` to install them.
- **just**: [`justfile`](justfile) (importing `just/checks.just`, `just/harness.just`, and `just/image.just`) owns all
  task recipes (`just check`, `just test`, `just test-one <target>`, `just lint`, `just check-structure`,
  `just check-harness`, `just secret-scan`, `just build`, `just smoke`).
- **Nix**: run `nix develop` for a declarative dev shell containing the same tools (plus `mise`, `git`, `curl`, and
  `python3`).
- **Dev Container**: [`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json) uses
  `mcr.microsoft.com/devcontainers/base:noble` with `common-utils`, `docker-in-docker`, `git`, `git-lfs`, `github-cli`,
  `kubectl-helm-minikube`, `nix` (with flakes enabled), `python`, `antigravity` (`agy` CLI), `k3d`, and `mise`, and
  runs `.agents/setup_environment.sh` in `postCreateCommand`.
- **Antigravity**: [`.agents/environment.json`](.agents/environment.json) runs `bash .agents/setup_environment.sh`
  automatically on boot.

[`.agents/setup_environment.sh`](.agents/setup_environment.sh) stays minimal and idempotent: it bootstraps a
SHA-256-verified `mise` binary only if missing, runs `mise install`, registers pre-commit hooks via
[`lefthook.yml`](lefthook.yml), and installs the [`harness-md`](https://github.com/hoshiori-dev/harness.md) Antigravity
plugin from a pinned, verified commit SHA (passed to `agy plugin install`, or staged into
`~/.gemini/config/plugins/harness-md` in cloud Antigravity environments without the `agy` CLI; skipped when
`CI=true` or `GITHUB_ACTIONS=true`).

Run the same checks CI runs locally:

```bash
just check
# or individually:
just test
just lint
just check-structure
just secret-scan
just check-harness
```

## References

- [k3d repository](https://github.com/k3d-io/k3d)
- [k3d — Running CUDA workloads](https://k3d.io/stable/usage/advanced/cuda/)
- [K3s repository](https://github.com/k3s-io/k3s)
- [K3s documentation — NVIDIA Container Runtime](https://docs.k3s.io/advanced#nvidia-container-runtime)
- [NVIDIA k8s-device-plugin](https://github.com/NVIDIA/k8s-device-plugin)
- [NVIDIA NGC CUDA catalog](https://catalog.ngc.nvidia.com/orgs/nvidia/containers/cuda)

## License

[Apache License 2.0](LICENSE)
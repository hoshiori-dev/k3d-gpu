<h1 align="center">k3d-gpu</h1>

<p align="center">
  面向 <a href="https://k3d.io/">k3d</a> 的 GPU <a href="https://k3s.io/">K3s</a> 节点镜像，<br>
  基于最新的 NVIDIA NGC CUDA 基础镜像自动构建并推送到 GHCR。
</p>

<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b>
</p>

<p align="center">
  <a href="https://github.com/hoshiori-dev/k3d-gpu/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/hoshiori-dev/k3d-gpu/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/hoshiori-dev/k3d-gpu/actions/workflows/build-and-push.yml"><img alt="Build and Push" src="https://github.com/hoshiori-dev/k3d-gpu/actions/workflows/build-and-push.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/hoshiori-dev/k3d-gpu"></a>
</p>

<p align="center">
  <a href="#工作原理">工作原理</a> · <a href="#镜像标签与元数据">标签与元数据</a> ·
  <a href="#快速开始">快速开始</a> · <a href="#本地构建">本地构建</a> ·
  <a href="#自动化与手动运行">自动化</a> · <a href="#安全与供应链">安全</a> ·
  <a href="#开发环境">开发环境</a> · <a href="#参考资料">参考资料</a>
</p>

> 本文是 [README.md](README.md) 的中文翻译。两者不一致时，以英文版为准。

## 工作原理

上游 `rancher/k3s` 镜像基于 Alpine/scratch，不支持安装 NVIDIA Container Toolkit。本项目构建适用于 `k3d` GPU 工作负载的多架构（`linux/amd64`、`linux/arm64`）K3s 节点镜像：

1. 从 [`versions.json`](versions.json) 读取受支持的 CUDA 次版本列表与默认值（默认：`13.2`、`13.4`、`13.5`，默认 CUDA 版本为 `13.5`，跟踪 `3` 个活跃 K3s 次要版本渠道）。
2. 每次运行仅查询一次 NVIDIA NGC（`nvcr.io/nvidia/cuda`），为每个受支持的 CUDA 次版本选取**最新的多架构** `<cuda>-base-ubuntu<version>` 镜像标签及其不可变的 `sha256` 摘要。
3. 查询 `https://update.k3s.io/v1-release/channels`，获取当前 `stable` 渠道版本和最新的活跃次要版本渠道，自动排除预发布版本（`-alpha`、`-beta`、`-rc`）。
4. 检查 GHCR（`ghcr.io/hoshiori-dev/k3d-gpu:<k3s-tag>-cu<M><m>`），**仅对尚未发布的 K3s × CUDA 组合**加入构建队列（偏移的滚动别名与默认别名由独立的 `retag` 作业修复）。
5. 通过 GitHub Actions 矩阵并行构建队列中的 K3s × CUDA 组合（BuildKit 缓存按 `scope=cuda-<M>.<m>` 隔离），通过摘要锁定 `FROM` 参数，推送至 GHCR，上传经校验的摘要清单，生成 SLSA 构建来源证明（attestation），并使用无密钥 Cosign v3（新 Sigstore bundle / OCI referrers 格式）对每个已发布摘要签名。

每个镜像包含：

- 最新的多架构 `nvcr.io/nvidia/cuda:<X.Y.Z>-base-ubuntu<YY.MM>` 基础镜像。
- 从 NVIDIA 官方签名 APT 源安装的 `nvidia-container-toolkit`，并通过 `nvidia-ctk runtime configure --runtime=containerd` 完成 `containerd` 配置。
- 从 `docker.io/rancher/k3s` 复制的 K3s 二进制文件（`/bin`）、CNI/数据目录（`/var/lib/rancher/k3s`）和时区数据（`/usr/share/zoneinfo`），避免覆盖 Ubuntu 的 usr-merge 符号链接或 `/etc/{passwd,group,os-release}`。
- 预置在 `/var/lib/rancher/k3s/server/manifests/nvidia-device-plugin-daemonset.yaml` 的 [NVIDIA device plugin](https://github.com/NVIDIA/k8s-device-plugin) DaemonSet 自动部署清单（已设置 `runtimeClassName: nvidia` 与 `FAIL_ON_INIT_ERROR=false`；因 K3s v1.29+ 已通过 `manifests/runtimes.yaml` 内置 `RuntimeClass/nvidia`，清单中不再重复定义）。

## 镜像标签与元数据

所有镜像均发布至 `ghcr.io/hoshiori-dev/k3d-gpu`：

| 标签 | 说明 |
| --- | --- |
| `v<major>.<minor>.<patch>-k3s<n>-cu<M><m>` | 精确的 K3s × CUDA 矩阵主标签（如 `v1.36.8-k3s1-cu132`，将 `+` 替换为 `-`）。除非开启 `force_rebuild`，已存在时将自动跳过。 |
| `v<major>.<minor>-cu<M><m>` | 滚动别名，指向该活跃 K3s 次要版本渠道在 CUDA `<M>.<m>` 下的最新补丁版本（如 `v1.36-cu132`）。 |
| `stable-cu<M><m>` / `latest-cu<M><m>` | 滚动别名，指向当前 K3s `stable` 渠道版本在 CUDA `<M>.<m>` 下的镜像。 |
| `v<major>.<minor>.<patch>-k3s<n>` | 无后缀 K3s 精确版本别名，指向默认 CUDA 版本（如 `13.5`）的构建。 |
| `v<major>.<minor>` | 滚动别名，指向该活跃 K3s 次要版本渠道在默认 CUDA 版本下的最新补丁版本。 |
| `stable` | 滚动别名，指向当前 K3s `stable` 渠道版本在默认 CUDA 版本下的构建。 |
| `latest` | 与 `stable` 保持一致的滚动别名。 |

> [!NOTE]
> 受支持的 CUDA 次版本列表（`13.2`、`13.4`、`13.5`）、默认 CUDA 版本（`13.5`）及跟踪的 K3s 次要版本数量（`3`）统一维护在 [`versions.json`](versions.json) 中。每个 CUDA 次版本在构建时解析为最新的多架构 NGC 小版本镜像；已存在的矩阵主标签会自动跳过，除非开启 `force_rebuild`。

每个镜像都会附加标准 OCI 标签与自定义元数据标签：

- `org.opencontainers.image.base.name` / `org.opencontainers.image.base.digest` — 精确的 NGC CUDA 基础镜像标签与摘要
- `io.hoshiori.k3d-gpu.k3s-tag` / `io.hoshiori.k3d-gpu.k3s-digest` — 精确的 K3s OCI 标签与索引摘要
- `io.hoshiori.k3d-gpu.cuda-minor` — 配置的 CUDA 次版本（如 `13.5`）
- `io.hoshiori.k3d-gpu.cuda-tag` / `io.hoshiori.k3d-gpu.cuda-digest` — 精确的 NGC CUDA 基础镜像标签与索引摘要
- `io.hoshiori.k3d-gpu.device-plugin-version` — 预置的 NVIDIA device plugin 版本

无需拉取完整镜像层即可查看已发布镜像的标签：

```bash
docker buildx imagetools inspect --format '{{json .Image.Config.Labels}}' \
  ghcr.io/hoshiori-dev/k3d-gpu:stable | jq
```

## 快速开始

### 前置条件

在 Docker 宿主机上需要：

- 与工作负载 CUDA 版本兼容的 NVIDIA GPU 驱动
- 已为 Docker 配置好的 [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html)
- Docker Engine / BuildKit
- [`k3d`](https://k3d.io/) v5+
- [`kubectl`](https://kubernetes.io/docs/reference/kubectl/)

### 创建 GPU 集群

```bash
k3d cluster create gpu-dev \
  --image ghcr.io/hoshiori-dev/k3d-gpu:stable \
  --gpus all
```

### 使用示例 Pod 验证

部署 [`examples/cuda-vector-add.yaml`](examples/cuda-vector-add.yaml)：

```bash
kubectl apply -f examples/cuda-vector-add.yaml
kubectl wait --for=condition=Ready pod/cuda-vector-add --timeout=120s || true
kubectl logs -f cuda-vector-add
```

预期输出以 `Test PASSED` 结尾。

> [!IMPORTANT]
> K3s 会自动注册 `RuntimeClass/nvidia`，但不会更改默认运行时（`runc`）。因此每个 GPU Pod 都必须像 [`examples/cuda-vector-add.yaml`](examples/cuda-vector-add.yaml) 那样显式指定 `runtimeClassName: nvidia` 并申请 `nvidia.com/gpu` 资源。

## 本地构建

[`scripts/build.sh`](scripts/build.sh) 会自动解析最新的多架构 NGC CUDA 基础镜像与最新稳定版 K3s（均锁定 `sha256` 摘要），默认仅针对当前宿主机架构构建：

```bash
bash scripts/build.sh
```

也可以显式覆盖版本或推送多架构镜像：

```bash
# 指定 CUDA 次版本（自动解析该次版本最新的多架构 NGC 基础镜像）
CUDA_VERSION=13.2 bash scripts/build.sh

# 覆盖指定标签
K3S_TAG=v1.37.4-k3s1 CUDA_TAG=13.5.1-base-ubuntu26.04 bash scripts/build.sh

# 构建并推送多架构镜像
PUSH=true IMAGE_REPO=<owner>/k3d-gpu bash scripts/build.sh
```

运行容器冒烟测试（无需物理 GPU）：

```bash
bash scripts/smoke-test.sh ghcr.io/hoshiori-dev/k3d-gpu:v1.37.4-k3s1 v1.37.4-k3s1
```

## 自动化与手动运行

[`Build and Push`](.github/workflows/build-and-push.yml) 工作流从 [`versions.json`](versions.json) 读取默认配置，支持：

- **定时运行**：每天 `03:18 UTC`（`schedule: cron: "18 3 * * *"`）自动为每个受支持的 CUDA 次版本解析最新多架构 NGC 基础镜像，并为尚未发布的 K3s × CUDA 矩阵组合构建推送镜像。
- **手动触发**：通过 `workflow_dispatch` 触发，支持以下可选参数：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `k3s_tag` | `""` | 可选的 K3s 版本覆盖（如 `v1.37.4+k3s1` 或 `v1.37.4-k3s1`）。 |
| `cuda_versions` | `""` | 可选的逗号分隔 CUDA 次版本列表覆盖（默认读取 `versions.json`）。 |
| `default_cuda` | `""` | 可选的默认 CUDA 次版本覆盖（默认读取 `versions.json`）。 |
| `cuda_tag` | `""` | 可选的精确 NGC `nvidia/cuda` 基础镜像标签覆盖（如 `13.5.1-base-ubuntu26.04`）。 |
| `force_rebuild` | `false` | 即使目标矩阵标签已存在于 GHCR，也强制重新构建。 |

## 安全与供应链

- **最小权限 GitHub Actions**：所有工作流顶层均设置 `permissions: {}`，仅按作业授予所需最小权限。
- **作业权限隔离**：
  - `plan` 仅拥有 `contents: read` 与 `packages: read`。
  - `build-and-push` 以并行矩阵运行，仅拥有 `contents: read` 与 `packages: write`，为每个已发布镜像上传经校验的摘要清单产物（artifact）。
  - `retag` 仅拥有 `packages: write`，且**不检出仓库代码**，将偏移的滚动别名和默认别名重新指向已有摘要。
  - `attest` 拥有 `id-token: write`、`attestations: write` 与 `packages: read`，且**不检出仓库代码**，仅消费从矩阵摘要产物下载并经过校验的 64 位十六进制摘要。
  - `sign` 仅拥有 `id-token: write` 与 `packages: write`，且**不检出仓库代码**，使用无密钥 Cosign v3（通过 OCI referrers 存储的新 Sigstore bundle 格式）对每个经校验的镜像摘要进行签名。
- **SHA 锁定 Action**：所有第三方 GitHub Action 均锁定到不可变的 40 位 commit SHA。
- **防命令注入**：绝不在 `run:` 块中直接插值 `${{ ... }}`，全部通过 `env:` 传递，并由 `scripts/resolve_versions.py` 校验输入格式。
- **镜像摘要锁定与 APT 公钥校验**：`nvcr.io/nvidia/cuda`、`docker.io/rancher/k3s` 以及内置的 `nvcr.io/nvidia/k8s-device-plugin` DaemonSet 镜像均通过 `sha256` 摘要锁定，并在构建期校验 NVIDIA APT 仓库 GPG 主密钥指纹后再写入 keyring。
- **不保留凭据与超时控制**：所有 `actions/checkout` 均设置 `persist-credentials: false`，每个作业均配置显式 `timeout-minutes`。
- **密钥扫描**：[`.github/workflows/secret-scan.yml`](.github/workflows/secret-scan.yml) 使用 `betterleaks` 扫描完整 Git 历史。

使用 GitHub CLI 验证已发布镜像的构建来源证明：

```bash
gh attestation verify oci://ghcr.io/hoshiori-dev/k3d-gpu:stable --owner hoshiori-dev
```

使用 Cosign v3 验证已发布镜像的签名（通过 OCI referrers 存储的 Sigstore bundle）：

```bash
cosign verify \
  --certificate-identity "https://github.com/hoshiori-dev/k3d-gpu/.github/workflows/build-and-push.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  ghcr.io/hoshiori-dev/k3d-gpu:stable
```

## 开发环境

开发工具（`actionlint`、`betterleaks`、`hadolint`、`jq`、`just`、`k3d`、`lefthook`、`shellcheck` 与 `uv`）统一声明在 [`mise.toml`](mise.toml) 与 [`flake.nix`](flake.nix) 中：

- **mise**：`mise.toml` 仅声明锁定版本的工具；运行 `mise install` 进行安装。
- **just**：[`justfile`](justfile)（导入 `just/checks.just`、`just/harness.just` 与 `just/image.just`）统一管理所有任务配方（`just check`、`just test`、`just test-one <target>`、`just lint`、`just check-structure`、`just check-harness`、`just secret-scan`、`just build`、`just smoke`）。
- **Nix**：运行 `nix develop` 进入声明式开发环境（包含相同工具以及 `mise`、`git`、`curl` 与 `python3`）。
- **Dev Container**：[`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json) 基于 `mcr.microsoft.com/devcontainers/base:noble`，预装 `common-utils`、`docker-in-docker`、`git`、`git-lfs`、`github-cli`、`kubectl-helm-minikube`、`nix`（已启用 flakes）、`python`、`antigravity`（`agy` CLI）、`k3d` 与 `mise`，并在 `postCreateCommand` 中运行 `.agents/setup_environment.sh`。
- **Antigravity**：[`.agents/environment.json`](.agents/environment.json) 会在启动时自动执行 `bash .agents/setup_environment.sh`。

[`.agents/setup_environment.sh`](.agents/setup_environment.sh) 保持精简且幂等：仅在缺失时安装经过 SHA-256 校验的 `mise`，随后执行 `mise install`、通过 [`lefthook.yml`](lefthook.yml) 注册 Git pre-commit 钩子，并从已锁定且校验的 commit SHA 安装 [`harness-md`](https://github.com/hoshiori-dev/harness.md) Antigravity 插件（传入 `agy plugin install`，在没有 `agy` CLI 的云端 Antigravity 环境中则暂存至 `~/.gemini/config/plugins/harness-md`；在 `CI=true` 或 `GITHUB_ACTIONS=true` 时跳过）。

在本地运行与 CI 相同的检查：

```bash
just check
# 或分别运行：
just test
just lint
just check-structure
just secret-scan
just check-harness
```

## 参考资料

- [k3d 仓库](https://github.com/k3d-io/k3d)
- [k3d — Running CUDA workloads](https://k3d.io/stable/usage/advanced/cuda/)
- [K3s 仓库](https://github.com/k3s-io/k3s)
- [K3s 文档 — NVIDIA Container Runtime](https://docs.k3s.io/advanced#nvidia-container-runtime)
- [NVIDIA k8s-device-plugin](https://github.com/NVIDIA/k8s-device-plugin)
- [NVIDIA NGC CUDA 镜像目录](https://catalog.ngc.nvidia.com/orgs/nvidia/containers/cuda)

## 许可证

[Apache License 2.0](LICENSE)

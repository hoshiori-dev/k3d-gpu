#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

IMAGE_REPO="${IMAGE_REPO:-hoshiori-dev/k3d-gpu}"
IMAGE_REPO_LOWER="${IMAGE_REPO,,}"
PUSH="${PUSH:-false}"
PLATFORMS="${PLATFORMS:-}"

K3S_TAG="${K3S_TAG:-}"
CUDA_VERSION="${CUDA_VERSION:-}"
CUDA_TAG="${CUDA_TAG:-}"
K3S_DIGEST="${K3S_DIGEST:-}"
CUDA_DIGEST="${CUDA_DIGEST:-}"
CUDA_MINOR="${CUDA_MINOR:-}"
CUDA_SUFFIX="${CUDA_SUFFIX:-}"
DEVICE_PLUGIN_VERSION="${DEVICE_PLUGIN_VERSION:-unknown}"

if [[ -z "${K3S_TAG}" || -z "${CUDA_TAG}" || -z "${K3S_DIGEST}" || -z "${CUDA_DIGEST}" ]]; then
  resolve_args=(--repo "${IMAGE_REPO_LOWER}" --smoke)
  if [[ -n "${K3S_TAG}" ]]; then
    resolve_args+=(--k3s-tag "${K3S_TAG}")
  fi
  if [[ -n "${CUDA_TAG}" ]]; then
    resolve_args+=(--cuda-tag "${CUDA_TAG}")
  elif [[ -n "${CUDA_VERSION}" ]]; then
    resolve_args+=(--cuda-versions "${CUDA_VERSION}" --default-cuda "${CUDA_VERSION}")
  fi
  plan_json="$(python3 "${SCRIPT_DIR}/resolve_versions.py" "${resolve_args[@]}")"
  CUDA_TAG="$(jq -r '.builds[0].cuda_tag' <<< "${plan_json}")"
  CUDA_DIGEST="$(jq -r '.builds[0].cuda_digest' <<< "${plan_json}")"
  CUDA_MINOR="$(jq -r '.builds[0].cuda_minor' <<< "${plan_json}")"
  CUDA_SUFFIX="$(jq -r '.builds[0].cuda_suffix' <<< "${plan_json}")"
  K3S_TAG="$(jq -r '.builds[0].k3s_tag' <<< "${plan_json}")"
  K3S_DIGEST="$(jq -r '.builds[0].k3s_digest' <<< "${plan_json}")"
  DEVICE_PLUGIN_VERSION="$(jq -r '.device_plugin_version' <<< "${plan_json}")"
fi

K3S_IMAGE="docker.io/rancher/k3s:${K3S_TAG}@${K3S_DIGEST}"
CUDA_IMAGE="nvcr.io/nvidia/cuda:${CUDA_TAG}@${CUDA_DIGEST}"
if [[ -z "${IMAGE_TAG:-}" ]]; then
  if [[ -n "${CUDA_VERSION}" && -n "${CUDA_SUFFIX}" ]]; then
    IMAGE_TAG="ghcr.io/${IMAGE_REPO_LOWER}:${K3S_TAG}-${CUDA_SUFFIX}"
  else
    IMAGE_TAG="ghcr.io/${IMAGE_REPO_LOWER}:${K3S_TAG}"
  fi
fi

if [[ -z "${PLATFORMS}" ]]; then
  if [[ "${PUSH}" == "true" ]]; then
    PLATFORMS="linux/amd64,linux/arm64"
  else
    case "$(uname -m)" in
      x86_64) PLATFORMS="linux/amd64" ;;
      aarch64 | arm64) PLATFORMS="linux/arm64" ;;
      *)
        echo "error: unsupported host architecture: $(uname -m)" >&2
        exit 1
        ;;
    esac
  fi
fi

output_args=(--load)
if [[ "${PUSH}" == "true" ]]; then
  output_args=(--push)
fi

label_args=(
  --label "org.opencontainers.image.title=k3d-gpu"
  --label "org.opencontainers.image.description=K3s container image with NVIDIA Container Toolkit and device plugin built on the latest NGC CUDA base image"
  --label "org.opencontainers.image.source=https://github.com/${IMAGE_REPO_LOWER}"
  --label "org.opencontainers.image.revision=$(git -C "${REPO_ROOT}" rev-parse HEAD 2>/dev/null || echo "unknown")"
  --label "org.opencontainers.image.created=$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  --label "org.opencontainers.image.version=${K3S_TAG}"
  --label "org.opencontainers.image.licenses=Apache-2.0"
  --label "org.opencontainers.image.base.name=nvcr.io/nvidia/cuda:${CUDA_TAG}"
  --label "org.opencontainers.image.base.digest=${CUDA_DIGEST}"
  --label "io.hoshiori.k3d-gpu.k3s-tag=${K3S_TAG}"
  --label "io.hoshiori.k3d-gpu.k3s-digest=${K3S_DIGEST}"
  --label "io.hoshiori.k3d-gpu.cuda-tag=${CUDA_TAG}"
  --label "io.hoshiori.k3d-gpu.cuda-digest=${CUDA_DIGEST}"
  --label "io.hoshiori.k3d-gpu.device-plugin-version=${DEVICE_PLUGIN_VERSION}"
)
if [[ -n "${CUDA_MINOR}" ]]; then
  label_args+=(--label "io.hoshiori.k3d-gpu.cuda-minor=${CUDA_MINOR}")
fi

echo "Building ${IMAGE_TAG}"
echo "  platforms: ${PLATFORMS}"
echo "  k3s:       ${K3S_IMAGE}"
echo "  cuda:      ${CUDA_IMAGE}"
echo "  plugin:    ${DEVICE_PLUGIN_VERSION}"

docker buildx build \
  --platform "${PLATFORMS}" \
  --build-arg "K3S_IMAGE=${K3S_IMAGE}" \
  --build-arg "CUDA_IMAGE=${CUDA_IMAGE}" \
  "${label_args[@]}" \
  -t "${IMAGE_TAG}" \
  "${output_args[@]}" \
  "${REPO_ROOT}"

echo "Done: ${IMAGE_TAG}"

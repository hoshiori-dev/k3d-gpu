#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "usage: $0 <image-ref> [expected-k3s-version]" >&2
  exit 2
fi

IMAGE_REF="$1"
EXPECTED_K3S_VERSION="${2:-}"

echo "Smoke-testing ${IMAGE_REF}..."

# shellcheck disable=SC2016
docker run --rm --entrypoint /bin/bash "${IMAGE_REF}" -euo pipefail -c '
  expected="$1"

  k3s_out="$(/bin/k3s --version)"
  echo "k3s: ${k3s_out}"
  if [[ -n "${expected}" ]]; then
    normalized_expected="${expected/-k3s/+k3s}"
    if [[ "${k3s_out}" != *"${expected}"* && "${k3s_out}" != *"${normalized_expected}"* ]]; then
      echo "error: expected k3s version containing ${expected} (or ${normalized_expected})" >&2
      exit 1
    fi
  fi

  for bin in nvidia-container-runtime nvidia-ctk nvidia-container-cli; do
    command -v "${bin}" >/dev/null
    ver_out="$("${bin}" --version)"
    sed -n "1p" <<< "${ver_out}"
  done

  test -L /lib
  test -L /bin
  test -s /var/lib/rancher/k3s/server/manifests/nvidia-device-plugin-daemonset.yaml
  test -x /var/lib/rancher/k3s/data/cni/bridge
  test "${CRI_CONFIG_FILE}" = "/var/lib/rancher/k3s/agent/etc/crictl.yaml"

  case ":${PATH}:" in
    *":/var/lib/rancher/k3s/data/cni:"*) ;;
    *)
      echo "error: PATH missing /var/lib/rancher/k3s/data/cni: ${PATH}" >&2
      exit 1
      ;;
  esac
  case ":${PATH}:" in
    *":/bin/aux:"*) ;;
    *)
      echo "error: PATH missing /bin/aux: ${PATH}" >&2
      exit 1
      ;;
  esac

  echo "All smoke checks passed."
' -- "${EXPECTED_K3S_VERSION}"

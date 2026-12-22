# syntax=docker/dockerfile:1

ARG K3S_IMAGE=docker.io/rancher/k3s:v1.37.4-k3s1@sha256:df13d70f3ae9f8b4fc60516ef6c78d6f7da7367e41016611ed9a7f2e9b804f9a
ARG CUDA_IMAGE=nvcr.io/nvidia/cuda:13.5.1-base-ubuntu26.04@sha256:60d3d6ccdb4693d4d03ddbbfad23aa49a230f4fe9811010e5d60f889966a85c8

# hadolint ignore=DL3006
FROM ${K3S_IMAGE} AS k3s
# hadolint ignore=DL3006
FROM ${CUDA_IMAGE}

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Install the NVIDIA Container Toolkit from NVIDIA's official signed APT repo.
# Packages are intentionally unpinned so builds pick up distro security updates
# across Ubuntu releases.
# hadolint ignore=DL3008
RUN set -eux; \
    nvidia_gpg_fpr="C95B321B61E88C1809C4F759DDCAE044F796ECB0"; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
      gnupg; \
    tmp_gpg_key="$(mktemp)"; \
    curl --proto '=https' --tlsv1.2 -fsSL https://nvidia.github.io/libnvidia-container/gpgkey -o "${tmp_gpg_key}"; \
    actual_fpr="$(gpg --show-keys --with-colons --with-fingerprint "${tmp_gpg_key}" | awk -F: '$1 == "pub" { seen_pub = 1; next } $1 == "fpr" && seen_pub { print $10; seen_pub = 0 }')"; \
    if [[ "${actual_fpr}" != "${nvidia_gpg_fpr}" ]]; then \
      echo "error: unexpected NVIDIA GPG key fingerprint: ${actual_fpr}" >&2; \
      exit 1; \
    fi; \
    gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg "${tmp_gpg_key}"; \
    rm -f "${tmp_gpg_key}"; \
    curl --proto '=https' --tlsv1.2 -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
      | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
      > /etc/apt/sources.list.d/nvidia-container-toolkit.list; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      nvidia-container-toolkit; \
    nvidia-ctk runtime configure --runtime=containerd; \
    rm -rf /var/lib/apt/lists/*

# Prepare K3s runtime directories without overwriting Ubuntu's usr-merge
# symlinks (/bin -> usr/bin, /lib -> usr/lib) or /etc/{passwd,group,os-release}.
RUN mkdir -p \
      /lib/modules \
      /lib/firmware \
      /var/lib/kubelet \
      /var/lib/rancher/k3s/server/manifests \
      /var/lib/cni \
      /var/log

COPY --from=k3s /bin /bin
COPY --from=k3s /var/lib/rancher/k3s /var/lib/rancher/k3s
COPY --from=k3s /usr/share/zoneinfo /usr/share/zoneinfo

# Must happen before declaring VOLUME /var/lib/rancher/k3s so the manifest is baked in.
COPY manifests/nvidia-device-plugin-daemonset.yaml /var/lib/rancher/k3s/server/manifests/nvidia-device-plugin-daemonset.yaml

VOLUME /var/lib/kubelet
VOLUME /var/lib/rancher/k3s
VOLUME /var/lib/cni
VOLUME /var/log

ENV PATH="/var/lib/rancher/k3s/data/cni:${PATH}:/bin/aux"
ENV CRI_CONFIG_FILE="/var/lib/rancher/k3s/agent/etc/crictl.yaml"

ENTRYPOINT ["/bin/k3s"]
CMD ["agent"]

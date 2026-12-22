# syntax=docker/dockerfile:1

ARG K3S_IMAGE=docker.io/rancher/k3s:v1.37.4-k3s1
ARG CUDA_IMAGE=nvcr.io/nvidia/cuda:13.5.1-base-ubuntu26.04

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
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
      gnupg; \
    curl --proto '=https' --tlsv1.2 -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
      | gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg; \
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

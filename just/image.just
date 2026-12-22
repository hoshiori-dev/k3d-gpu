# Image resolution, local build, and GPU-less runtime smoke checks.

# Resolve the latest NGC CUDA base and K3s candidates (pass e.g. --smoke).
resolve *args:
    python3 scripts/resolve_versions.py --repo hoshiori-dev/k3d-gpu "$@"

# Build a local image for the host architecture using digest-pinned bases.
build:
    bash scripts/build.sh

# Build k3d-gpu:local (linux/amd64, no push), run smoke checks, and remove the temp image.
smoke:
    #!/usr/bin/env bash
    set -euo pipefail
    image_tag="k3d-gpu:local"
    cleanup() { docker rmi -f "${image_tag}" >/dev/null 2>&1 || true; }
    trap cleanup EXIT
    IMAGE_TAG="${image_tag}" PLATFORMS="linux/amd64" PUSH="false" bash scripts/build.sh
    bash scripts/smoke-test.sh "${image_tag}"

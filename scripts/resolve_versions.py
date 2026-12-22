#!/usr/bin/env python3
"""Resolve the latest NGC CUDA base image and missing K3s GPU image builds.

Uses only the Python standard library so it runs identically in GitHub Actions,
Dev Containers, and Antigravity environments without extra dependencies.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping

REQUIRED_PLATFORMS = ("linux/amd64", "linux/arm64")

CUDA_BASE_TAG_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)-base-ubuntu(\d+)\.(\d+)$")
CUDA_MINOR_RE = re.compile(r"^(\d+)\.(\d+)$")
CUDA_TAG_MAJOR_MINOR_RE = re.compile(r"^(\d+)\.(\d+)\.")
SAFE_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SAFE_REPO_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,38}/[a-z0-9][a-z0-9._-]{0,99}$")
SAFE_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
K3S_MINOR_CHANNEL_RE = re.compile(r"^v(\d+)\.(\d+)$")
K3S_PRERELEASE_RE = re.compile(r"-(alpha|beta|rc)", re.IGNORECASE)
K3S_VERSION_MINOR_RE = re.compile(r"^(v\d+\.\d+)\.\d+-k3s\d+$")
DEVICE_PLUGIN_IMAGE_RE = re.compile(r"nvcr\.io/nvidia/k8s-device-plugin:([A-Za-z0-9._-]+)")

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "versions.json"
DEFAULT_CUDA_VERSIONS: tuple[str, ...] = ("13.2", "13.4", "13.5")
DEFAULT_K3S_MINOR_COUNT = 3

MANIFEST_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)

MULTIARCH_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
    ]
)

DEFAULT_MANIFEST_PATH = (
    Path(__file__).resolve().parent.parent
    / "manifests"
    / "nvidia-device-plugin-daemonset.yaml"
)

HttpResponse = tuple[int, dict[str, str], bytes]
HttpRequestFn = Callable[[str, str, Mapping[str, str] | None], HttpResponse]


def default_http_request(
    method: str,
    url: str,
    headers: Mapping[str, str] | None = None,
    timeout: int = 30,
) -> HttpResponse:
    """Perform an HTTPS request and return (status, lowercased_headers, body)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(f"Refusing non-HTTPS URL: {url}")
    req = urllib.request.Request(url, method=method, headers=dict(headers or {}))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, hdrs, resp.read()
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        body = exc.read() if exc.fp is not None else b""
        return exc.code, hdrs, body


def _get_json(
    http_request: HttpRequestFn,
    url: str,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, dict[str, str], Any]:
    status, hdrs, body = http_request("GET", url, headers)
    if status >= 400:
        return status, hdrs, None
    return status, hdrs, json.loads(body.decode("utf-8"))


def parse_cuda_base_tag(tag: str) -> tuple[int, int, int, int, int] | None:
    """Return numeric sort tuple for '<cuda>-base-ubuntu<ver>' tags, else None."""
    match = CUDA_BASE_TAG_RE.match(tag)
    if not match:
        return None
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def parse_cuda_minor(version: str) -> tuple[int, int]:
    """Parse a CUDA '<major>.<minor>' string into a numeric tuple."""
    cleaned = version.strip()
    match = CUDA_MINOR_RE.match(cleaned)
    if not match:
        raise ValueError(f"Invalid CUDA minor version (expected M.m): {version!r}")
    return int(match.group(1)), int(match.group(2))


def format_cuda_suffix(cuda_minor: str) -> str:
    """Format a CUDA '<major>.<minor>' version into its tag suffix (e.g. '13.2' -> 'cu132')."""
    major, minor = parse_cuda_minor(cuda_minor)
    return f"cu{major}{minor}"


def _validate_digest(digest: str, context: str) -> str:
    """Validate an OCI manifest digest header against the full 64-hex sha256 format."""
    cleaned = digest.strip()
    if not SAFE_DIGEST_RE.match(cleaned):
        raise RuntimeError(
            f"{context} did not include a valid sha256 digest header"
        )
    return cleaned


def _normalize_cuda_versions(versions: list[str] | tuple[str, ...]) -> list[str]:
    """Validate and deduplicate a sequence of CUDA '<major>.<minor>' versions."""
    normalized: list[str] = []
    seen: set[str] = set()
    seen_suffixes: dict[str, str] = {}
    for item in versions:
        if not isinstance(item, str):
            raise ValueError(f"CUDA version entry must be a string: {item!r}")
        major, minor = parse_cuda_minor(item)
        canonical = f"{major}.{minor}"
        if canonical not in seen:
            suffix = f"cu{major}{minor}"
            if suffix in seen_suffixes:
                raise ValueError(
                    f"CUDA versions {seen_suffixes[suffix]!r} and {canonical!r} "
                    f"collide on tag suffix {suffix!r}"
                )
            seen.add(canonical)
            seen_suffixes[suffix] = canonical
            normalized.append(canonical)
    if not normalized:
        raise ValueError("At least one CUDA minor version must be specified")
    return normalized


def parse_cuda_versions_arg(raw: str) -> list[str]:
    """Parse a comma-separated list of CUDA '<major>.<minor>' versions."""
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        raise ValueError(f"Empty CUDA versions list: {raw!r}")
    return _normalize_cuda_versions(parts)


def resolve_default_cuda(
    cuda_versions: list[str],
    default_cuda: str | None = None,
) -> str:
    """Resolve the default CUDA minor version from the supported list."""
    normalized = _normalize_cuda_versions(cuda_versions)
    if default_cuda is not None and default_cuda.strip():
        major, minor = parse_cuda_minor(default_cuda)
        canonical = f"{major}.{minor}"
        if canonical not in normalized:
            raise ValueError(
                f"Default CUDA version {canonical!r} is not in supported versions {normalized}"
            )
        return canonical
    return max(normalized, key=parse_cuda_minor)


def load_versions_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load and validate default matrix configuration from versions.json."""
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Config root must be a JSON object: {config_path}")

    k3s_cfg = raw.get("k3s")
    if not isinstance(k3s_cfg, dict):
        raise ValueError(f"Config missing 'k3s' object: {config_path}")
    minor_count = k3s_cfg.get("minor_count")
    if isinstance(minor_count, bool) or not isinstance(minor_count, int) or minor_count < 1:
        raise ValueError(f"Config 'k3s.minor_count' must be an integer >= 1: {minor_count!r}")

    cuda_cfg = raw.get("cuda")
    if not isinstance(cuda_cfg, dict):
        raise ValueError(f"Config missing 'cuda' object: {config_path}")
    versions_raw = cuda_cfg.get("versions")
    if not isinstance(versions_raw, list):
        raise ValueError(f"Config 'cuda.versions' must be a list: {versions_raw!r}")
    cuda_versions = _normalize_cuda_versions(versions_raw)

    default_raw = cuda_cfg.get("default")
    if default_raw is None:
        default_cuda = resolve_default_cuda(cuda_versions, None)
    elif isinstance(default_raw, str):
        default_cuda = resolve_default_cuda(cuda_versions, default_raw)
    else:
        raise ValueError(f"Config 'cuda.default' must be a string or null: {default_raw!r}")

    return {
        "minor_count": minor_count,
        "cuda_versions": cuda_versions,
        "default_cuda": default_cuda,
    }


def sort_cuda_base_tags(tags: list[str]) -> list[str]:
    """Filter to matching CUDA Ubuntu base tags and sort newest first."""
    scored: list[tuple[tuple[int, int, int, int, int], str]] = []
    for tag in tags:
        parsed = parse_cuda_base_tag(tag)
        if parsed is not None:
            scored.append((parsed, tag))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [tag for _, tag in scored]


def validate_repo(repo: str) -> str:
    """Normalize repository name to lowercase and validate owner/repo format."""
    normalized = repo.strip().lower()
    if not SAFE_REPO_RE.match(normalized):
        raise ValueError(f"Invalid repository name: {repo!r}")
    return normalized


def validate_tag(tag: str, label: str = "tag") -> str:
    """Validate an OCI image tag against safe characters."""
    cleaned = tag.strip()
    if not SAFE_TAG_RE.match(cleaned):
        raise ValueError(f"Invalid {label}: {tag!r}")
    return cleaned


def normalize_k3s_tag(version: str) -> str:
    """Convert K3s release tag ('+' separator) to OCI tag ('-' separator) and validate."""
    cleaned = version.strip().replace("+", "-")
    return validate_tag(cleaned, label="k3s tag")


def extract_k3s_minor(oci_tag: str) -> str | None:
    """Extract 'v<major>.<minor>' from a normalized K3s OCI tag."""
    match = K3S_VERSION_MINOR_RE.match(oci_tag)
    return match.group(1) if match else None


def read_device_plugin_version(manifest_path: Path = DEFAULT_MANIFEST_PATH) -> str:
    """Extract the NVIDIA device plugin image tag from the DaemonSet manifest."""
    if not manifest_path.is_file():
        return "unknown"
    text = manifest_path.read_text(encoding="utf-8")
    match = DEVICE_PLUGIN_IMAGE_RE.search(text)
    return match.group(1) if match else "unknown"


def _normalize_platform(os_name: str, arch: str, variant: str | None = None) -> str:
    """Normalize OCI baseline platform variants (e.g. linux/arm64/v8 -> linux/arm64)."""
    clean_variant = (variant or "").strip()
    if (arch == "arm64" and clean_variant == "v8") or (arch == "amd64" and clean_variant == "v1"):
        clean_variant = ""
    if clean_variant:
        return f"{os_name}/{arch}/{clean_variant}"
    return f"{os_name}/{arch}"


def _manifest_platforms(manifest_json: Mapping[str, Any]) -> set[str]:
    """Extract normalized '<os>/<arch>' platforms from an OCI index or manifest list."""
    platforms: set[str] = set()
    for entry in manifest_json.get("manifests", []):
        plat = entry.get("platform") or {}
        os_name = plat.get("os")
        arch = plat.get("architecture")
        if not os_name or not arch or os_name == "unknown" or arch == "unknown":
            continue
        platforms.add(_normalize_platform(os_name, arch, plat.get("variant")))
    return platforms


def _has_required_platforms(
    manifest_json: Mapping[str, Any],
    required_platforms: tuple[str, ...],
) -> bool:
    available = _manifest_platforms(manifest_json)
    normalized_required = []
    for req in required_platforms:
        parts = req.split("/")
        if len(parts) == 3:
            normalized_required.append(_normalize_platform(parts[0], parts[1], parts[2]))
        else:
            normalized_required.append(req)
    return all(req in available for req in normalized_required)


def resolve_cuda_bases(
    http_request: HttpRequestFn,
    *,
    cuda_versions: list[str] | tuple[str, ...] = DEFAULT_CUDA_VERSIONS,
    default_cuda: str | None = None,
    override_tag: str | None = None,
    required_platforms: tuple[str, ...] = REQUIRED_PLATFORMS,
) -> list[dict[str, Any]]:
    """Resolve the newest multi-arch NGC nvidia/cuda base tag for each requested minor."""
    status, _, token_data = _get_json(
        http_request,
        "https://nvcr.io/proxy_auth?scope=repository:nvidia/cuda:pull",
    )
    if status != 200 or not isinstance(token_data, dict) or not token_data.get("token"):
        raise RuntimeError(f"Failed to acquire NGC pull token (HTTP {status})")

    auth_headers = {
        "Authorization": f"Bearer {token_data['token']}",
        "Accept": MULTIARCH_ACCEPT,
    }

    if override_tag and override_tag.strip():
        tag = validate_tag(override_tag, label="cuda tag")
        mm_match = CUDA_TAG_MAJOR_MINOR_RE.match(tag)
        if not mm_match:
            raise ValueError(
                f"Cannot extract CUDA major.minor version from override tag: {override_tag!r}"
            )
        cuda_minor = f"{int(mm_match.group(1))}.{int(mm_match.group(2))}"
        status, hdrs, manifest = _get_json(
            http_request,
            f"https://nvcr.io/v2/nvidia/cuda/manifests/{urllib.parse.quote(tag, safe='')}",
            headers=auth_headers,
        )
        if status != 200 or not isinstance(manifest, dict):
            raise RuntimeError(f"NGC CUDA tag {tag!r} not found (HTTP {status})")
        if not _has_required_platforms(manifest, required_platforms):
            available = sorted(_manifest_platforms(manifest))
            raise RuntimeError(
                f"NGC CUDA tag {tag!r} is missing required platforms "
                f"{list(required_platforms)}; available: {available}"
            )
        digest = _validate_digest(
            hdrs.get("docker-content-digest", ""),
            f"NGC manifest for {tag!r}",
        )
        return [
            {
                "cuda_minor": cuda_minor,
                "cuda_suffix": format_cuda_suffix(cuda_minor),
                "tag": tag,
                "digest": digest,
                "is_default": True,
            }
        ]

    versions_list = _normalize_cuda_versions(list(cuda_versions))
    chosen_default = resolve_default_cuda(versions_list, default_cuda)

    status, _, tags_data = _get_json(
        http_request,
        "https://nvcr.io/v2/nvidia/cuda/tags/list",
        headers={"Authorization": f"Bearer {token_data['token']}"},
    )
    if status != 200 or not isinstance(tags_data, dict):
        raise RuntimeError(f"Failed to list NGC nvidia/cuda tags (HTTP {status})")

    sorted_tags = sort_cuda_base_tags(tags_data.get("tags") or [])
    by_minor: dict[str, list[str]] = {}
    for tag in sorted_tags:
        parsed = parse_cuda_base_tag(tag)
        if parsed is None:
            continue
        minor_key = f"{parsed[0]}.{parsed[1]}"
        by_minor.setdefault(minor_key, []).append(tag)

    resolved: list[dict[str, Any]] = []
    for cuda_minor in versions_list:
        candidate_tags = by_minor.get(cuda_minor) or []
        if not candidate_tags:
            raise RuntimeError(
                f"No matching NGC nvidia/cuda base Ubuntu tags found for CUDA {cuda_minor}"
            )
        matched: dict[str, Any] | None = None
        for tag in candidate_tags:
            status, hdrs, manifest = _get_json(
                http_request,
                f"https://nvcr.io/v2/nvidia/cuda/manifests/{urllib.parse.quote(tag, safe='')}",
                headers=auth_headers,
            )
            if status != 200 or not isinstance(manifest, dict):
                continue
            if not _has_required_platforms(manifest, required_platforms):
                continue
            digest = _validate_digest(
                hdrs.get("docker-content-digest", ""),
                f"NGC manifest for {tag!r}",
            )
            matched = {
                "cuda_minor": cuda_minor,
                "cuda_suffix": format_cuda_suffix(cuda_minor),
                "tag": tag,
                "digest": digest,
                "is_default": cuda_minor == chosen_default,
            }
            break
        if matched is None:
            raise RuntimeError(
                f"No NGC nvidia/cuda base tag for CUDA {cuda_minor} satisfies "
                f"platforms {list(required_platforms)}"
            )
        resolved.append(matched)

    return resolved


def resolve_latest_cuda_base(
    http_request: HttpRequestFn,
    required_platforms: tuple[str, ...] = REQUIRED_PLATFORMS,
    override_tag: str | None = None,
) -> dict[str, str]:
    """Resolve the newest multi-arch NGC nvidia/cuda Ubuntu base tag and digest."""
    status, _, token_data = _get_json(
        http_request,
        "https://nvcr.io/proxy_auth?scope=repository:nvidia/cuda:pull",
    )
    if status != 200 or not isinstance(token_data, dict) or not token_data.get("token"):
        raise RuntimeError(f"Failed to acquire NGC pull token (HTTP {status})")

    auth_headers = {
        "Authorization": f"Bearer {token_data['token']}",
        "Accept": MULTIARCH_ACCEPT,
    }

    if override_tag and override_tag.strip():
        candidate_tags = [validate_tag(override_tag, label="cuda tag")]
    else:
        status, _, tags_data = _get_json(
            http_request,
            "https://nvcr.io/v2/nvidia/cuda/tags/list",
            headers={"Authorization": f"Bearer {token_data['token']}"},
        )
        if status != 200 or not isinstance(tags_data, dict):
            raise RuntimeError(f"Failed to list NGC nvidia/cuda tags (HTTP {status})")
        candidate_tags = sort_cuda_base_tags(tags_data.get("tags") or [])
        if not candidate_tags:
            raise RuntimeError("No matching NGC nvidia/cuda base Ubuntu tags found")

    for tag in candidate_tags:
        status, hdrs, manifest = _get_json(
            http_request,
            f"https://nvcr.io/v2/nvidia/cuda/manifests/{urllib.parse.quote(tag, safe='')}",
            headers=auth_headers,
        )
        if status != 200 or not isinstance(manifest, dict):
            if override_tag and override_tag.strip():
                raise RuntimeError(f"NGC CUDA tag {tag!r} not found (HTTP {status})")
            continue
        if not _has_required_platforms(manifest, required_platforms):
            if override_tag and override_tag.strip():
                available = sorted(_manifest_platforms(manifest))
                raise RuntimeError(
                    f"NGC CUDA tag {tag!r} is missing required platforms "
                    f"{list(required_platforms)}; available: {available}"
                )
            continue
        digest = _validate_digest(
            hdrs.get("docker-content-digest", ""),
            f"NGC manifest for {tag!r}",
        )
        return {"tag": tag, "digest": digest}

    raise RuntimeError(
        f"No NGC nvidia/cuda base tag satisfies platforms {list(required_platforms)}"
    )


def discover_k3s_candidates(
    http_request: HttpRequestFn,
    minor_count: int = 3,
    override_k3s_tag: str | None = None,
) -> list[dict[str, Any]]:
    """Discover K3s candidate releases from update.k3s.io channels API."""
    if minor_count < 1:
        raise ValueError("minor_count must be >= 1")

    status, _, payload = _get_json(
        http_request,
        "https://update.k3s.io/v1-release/channels",
    )
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"Failed to query K3s channels API (HTTP {status})")

    channels = payload.get("data") or []
    stable_release = ""
    minor_entries: list[tuple[tuple[int, int], str, str]] = []

    for channel in channels:
        if not isinstance(channel, dict):
            continue
        cid = str(channel.get("id") or "").strip()
        latest = str(channel.get("latest") or "").strip()
        if not latest:
            continue
        if cid == "stable":
            if K3S_PRERELEASE_RE.search(latest):
                raise RuntimeError(f"Refusing prerelease K3s stable channel version: {latest}")
            stable_release = latest
            continue
        match = K3S_MINOR_CHANNEL_RE.match(cid)
        if not match:
            continue
        if K3S_PRERELEASE_RE.search(latest):
            continue
        minor_entries.append(((int(match.group(1)), int(match.group(2))), cid, latest))

    stable_oci_tag = normalize_k3s_tag(stable_release) if stable_release else ""

    if override_k3s_tag and override_k3s_tag.strip():
        oci_tag = normalize_k3s_tag(override_k3s_tag)
        release = override_k3s_tag.strip()
        return [
            {
                "release": release,
                "oci_tag": oci_tag,
                "minor_channel": extract_k3s_minor(oci_tag) or "",
                "is_stable": bool(stable_oci_tag and oci_tag == stable_oci_tag),
                "is_channel_latest": False,
            }
        ]

    minor_entries.sort(key=lambda item: item[0], reverse=True)
    selected = minor_entries[:minor_count]

    candidates: list[dict[str, Any]] = []
    seen_tags: set[str] = set()

    for _, cid, release in selected:
        oci_tag = normalize_k3s_tag(release)
        if oci_tag in seen_tags:
            continue
        seen_tags.add(oci_tag)
        candidates.append(
            {
                "release": release,
                "oci_tag": oci_tag,
                "minor_channel": cid,
                "is_stable": bool(stable_oci_tag and oci_tag == stable_oci_tag),
                "is_channel_latest": True,
            }
        )

    if stable_oci_tag and stable_oci_tag not in seen_tags:
        candidates.append(
            {
                "release": stable_release,
                "oci_tag": stable_oci_tag,
                "minor_channel": extract_k3s_minor(stable_oci_tag) or "",
                "is_stable": True,
                "is_channel_latest": False,
            }
        )

    if not candidates:
        raise RuntimeError("No stable K3s release candidates found")

    return candidates


def _acquire_ghcr_token(
    http_request: HttpRequestFn,
    validated_repo: str,
    ghcr_user: str | None = None,
    ghcr_token: str | None = None,
) -> str | None:
    """Acquire a GHCR pull Bearer token, returning None on anonymous 403 for new packages."""
    token_url = (
        f"https://ghcr.io/token?service=ghcr.io"
        f"&scope=repository:{urllib.parse.quote(validated_repo, safe='/')}:pull"
    )
    token_headers: dict[str, str] = {}
    if ghcr_token:
        user = ghcr_user or "x-access-token"
        basic = base64.b64encode(f"{user}:{ghcr_token}".encode("utf-8")).decode("ascii")
        token_headers["Authorization"] = f"Basic {basic}"

    status, _, body = http_request("GET", token_url, token_headers)
    if status == 401:
        raise RuntimeError("GHCR authentication failed (HTTP 401)")
    if status == 403 and not ghcr_token:
        # GHCR returns 403 on anonymous token requests for packages not yet created.
        return None
    if status != 200:
        raise RuntimeError(f"Failed to acquire GHCR pull token (HTTP {status})")

    token_data = json.loads(body.decode("utf-8"))
    bearer = token_data.get("token")
    if not bearer:
        raise RuntimeError("GHCR token response did not contain a token")
    return str(bearer)


def ghcr_tag_digest(
    http_request: HttpRequestFn,
    repo: str,
    tag: str,
    ghcr_user: str | None = None,
    ghcr_token: str | None = None,
    bearer_token: str | None = None,
) -> str | None:
    """Return the manifest digest for ghcr.io/<repo>:<tag>, or None if missing."""
    validated_repo = validate_repo(repo)
    validated_tag = validate_tag(tag)

    bearer = bearer_token
    if bearer is None:
        bearer = _acquire_ghcr_token(
            http_request,
            validated_repo,
            ghcr_user=ghcr_user,
            ghcr_token=ghcr_token,
        )
        if bearer is None:
            return None

    manifest_url = (
        f"https://ghcr.io/v2/{validated_repo}/manifests/"
        f"{urllib.parse.quote(validated_tag, safe='')}"
    )
    manifest_headers = {
        "Authorization": f"Bearer {bearer}",
        "Accept": MANIFEST_ACCEPT,
    }
    status, hdrs, _ = http_request("HEAD", manifest_url, manifest_headers)
    if status == 200:
        digest = hdrs.get("docker-content-digest", "").strip()
        if SAFE_DIGEST_RE.match(digest):
            return digest
        get_status, get_hdrs, _ = http_request("GET", manifest_url, manifest_headers)
        if get_status == 200:
            get_digest = get_hdrs.get("docker-content-digest", "").strip()
            if SAFE_DIGEST_RE.match(get_digest):
                return get_digest
        raise RuntimeError(
            f"GHCR returned HTTP 200 without a valid digest for {validated_repo}:{validated_tag}"
        )
    if status == 404:
        return None
    if status == 403:
        get_status, get_hdrs, get_body = http_request("GET", manifest_url, manifest_headers)
        if get_status == 200:
            get_digest = get_hdrs.get("docker-content-digest", "").strip()
            if SAFE_DIGEST_RE.match(get_digest):
                return get_digest
            raise RuntimeError(
                f"GHCR returned HTTP 200 without a valid digest for {validated_repo}:{validated_tag}"
            )
        if get_status == 404:
            return None
        try:
            err_data = json.loads(get_body.decode("utf-8"))
            codes = {
                str(err.get("code", ""))
                for err in (err_data.get("errors") or [])
                if isinstance(err, dict)
            }
        except (ValueError, UnicodeDecodeError):
            codes = set()
        if codes & {"NAME_UNKNOWN", "MANIFEST_UNKNOWN", "DENIED"}:
            return None
        raise RuntimeError(
            f"GHCR manifest check for {validated_repo}:{validated_tag} "
            f"returned HTTP {get_status}"
        )
    raise RuntimeError(
        f"GHCR manifest check for {validated_repo}:{validated_tag} "
        f"returned HTTP {status}"
    )


def ghcr_tag_exists(
    http_request: HttpRequestFn,
    repo: str,
    tag: str,
    ghcr_user: str | None = None,
    ghcr_token: str | None = None,
) -> bool:
    """Return True if ghcr.io/<repo>:<tag> already exists, False if missing."""
    return (
        ghcr_tag_digest(
            http_request,
            repo,
            tag,
            ghcr_user=ghcr_user,
            ghcr_token=ghcr_token,
        )
        is not None
    )


def resolve_k3s_digest(
    http_request: HttpRequestFn,
    k3s_oci_tag: str,
    required_platforms: tuple[str, ...] = REQUIRED_PLATFORMS,
) -> str:
    """Resolve the sha256 index digest for docker.io/rancher/k3s:<k3s_oci_tag>."""
    tag = validate_tag(k3s_oci_tag, label="k3s tag")
    status, _, token_data = _get_json(
        http_request,
        "https://auth.docker.io/token?service=registry.docker.io&scope=repository:rancher/k3s:pull",
    )
    if status != 200 or not isinstance(token_data, dict) or not token_data.get("token"):
        raise RuntimeError(f"Failed to acquire Docker Hub pull token (HTTP {status})")

    status, hdrs, manifest = _get_json(
        http_request,
        f"https://registry-1.docker.io/v2/rancher/k3s/manifests/{urllib.parse.quote(tag, safe='')}",
        headers={
            "Authorization": f"Bearer {token_data['token']}",
            "Accept": MULTIARCH_ACCEPT,
        },
    )
    if status != 200 or not isinstance(manifest, dict):
        raise RuntimeError(
            f"Failed to fetch Docker Hub manifest for rancher/k3s:{tag} (HTTP {status})"
        )
    if not _has_required_platforms(manifest, required_platforms):
        available = sorted(_manifest_platforms(manifest))
        raise RuntimeError(
            f"rancher/k3s:{tag} is missing required platforms "
            f"{list(required_platforms)}; available: {available}"
        )
    digest = _validate_digest(
        hdrs.get("docker-content-digest", ""),
        f"Docker Hub manifest for rancher/k3s:{tag}",
    )
    return digest


def matrix_primary_tag(k3s_oci_tag: str, cuda_suffix: str) -> str:
    """Build the canonical matrix primary tag '<k3s_oci_tag>-<cuda_suffix>'."""
    clean_k3s = validate_tag(k3s_oci_tag, label="k3s tag")
    clean_suffix = validate_tag(cuda_suffix, label="cuda suffix")
    return validate_tag(f"{clean_k3s}-{clean_suffix}", label="matrix primary tag")


def moving_alias_tags(
    candidate: Mapping[str, Any],
    cuda_base: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return bare alias tag names for a candidate (excluding its primary tag)."""
    aliases: list[str] = []
    minor_channel = str(candidate.get("minor_channel") or "").strip()
    exact = str(candidate.get("oci_tag") or "").strip()

    if cuda_base is None:
        if candidate.get("is_channel_latest") and minor_channel:
            aliases.append(minor_channel)
        if candidate.get("is_stable"):
            aliases.extend(["stable", "latest"])
        return [tag for tag in dict.fromkeys(aliases) if tag != exact]

    cu_suffix = str(cuda_base["cuda_suffix"]).strip()
    is_default_cuda = bool(cuda_base.get("is_default"))
    primary = matrix_primary_tag(exact, cu_suffix)

    if candidate.get("is_channel_latest") and minor_channel:
        aliases.append(f"{minor_channel}-{cu_suffix}")
    if candidate.get("is_stable"):
        aliases.extend([f"stable-{cu_suffix}", f"latest-{cu_suffix}"])

    if is_default_cuda:
        aliases.append(exact)
        if candidate.get("is_channel_latest") and minor_channel:
            aliases.append(minor_channel)
        if candidate.get("is_stable"):
            aliases.extend(["stable", "latest"])

    return [tag for tag in dict.fromkeys(aliases) if tag != primary]


def build_ghcr_tags(
    repo: str,
    candidate: Mapping[str, Any],
    cuda_base: Mapping[str, Any] | None = None,
) -> list[str]:
    """Build the ordered, deduplicated list of GHCR image tags for a candidate."""
    validated_repo = validate_repo(repo)
    prefix = f"ghcr.io/{validated_repo}"
    if cuda_base is None:
        primary = str(candidate["oci_tag"])
    else:
        primary = matrix_primary_tag(str(candidate["oci_tag"]), str(cuda_base["cuda_suffix"]))
    tags: list[str] = [f"{prefix}:{primary}"]
    for alias in moving_alias_tags(candidate, cuda_base):
        tags.append(f"{prefix}:{alias}")
    return list(dict.fromkeys(tags))


def resolve_plan(
    http_request: HttpRequestFn,
    *,
    repo: str,
    minor_count: int | None = None,
    cuda_versions: list[str] | tuple[str, ...] | None = None,
    default_cuda: str | None = None,
    k3s_tag_override: str | None = None,
    cuda_tag_override: str | None = None,
    force_rebuild: bool = False,
    smoke: bool = False,
    config_path: Path | None = DEFAULT_CONFIG_PATH,
    ghcr_user: str | None = None,
    ghcr_token: str | None = None,
    required_platforms: tuple[str, ...] = REQUIRED_PLATFORMS,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> dict[str, Any]:
    """Resolve CUDA base images and K3s × CUDA matrix build plan."""
    validated_repo = validate_repo(repo)

    config: dict[str, Any] | None = None
    if config_path is not None:
        config = load_versions_config(config_path)

    effective_minor_count = (
        minor_count
        if minor_count is not None
        else (config["minor_count"] if config is not None else DEFAULT_K3S_MINOR_COUNT)
    )
    if effective_minor_count < 1:
        raise ValueError("minor_count must be >= 1")

    if cuda_versions is not None:
        effective_cuda_versions = _normalize_cuda_versions(cuda_versions)
        requested_default = default_cuda
    elif config is not None:
        effective_cuda_versions = list(config["cuda_versions"])
        requested_default = default_cuda if (default_cuda and default_cuda.strip()) else config["default_cuda"]
    else:
        effective_cuda_versions = list(DEFAULT_CUDA_VERSIONS)
        requested_default = default_cuda

    effective_default_cuda = resolve_default_cuda(effective_cuda_versions, requested_default)

    if smoke and not (cuda_tag_override and cuda_tag_override.strip()):
        target_cuda_versions = [effective_default_cuda]
    else:
        target_cuda_versions = effective_cuda_versions

    cuda_bases = resolve_cuda_bases(
        http_request,
        cuda_versions=target_cuda_versions,
        default_cuda=effective_default_cuda,
        override_tag=cuda_tag_override,
        required_platforms=required_platforms,
    )
    default_base = next((b for b in cuda_bases if b.get("is_default")), cuda_bases[0])

    candidates = discover_k3s_candidates(
        http_request,
        minor_count=effective_minor_count,
        override_k3s_tag=k3s_tag_override,
    )
    if smoke:
        stable_candidates = [c for c in candidates if c.get("is_stable")]
        candidates = [stable_candidates[0]] if stable_candidates else [candidates[0]]

    check_ghcr = not smoke and not force_rebuild
    ghcr_bearer: str | None = None
    ghcr_available = False
    if check_ghcr:
        ghcr_bearer = _acquire_ghcr_token(
            http_request,
            validated_repo,
            ghcr_user=ghcr_user,
            ghcr_token=ghcr_token,
        )
        ghcr_available = ghcr_bearer is not None

    k3s_digest_cache: dict[str, str] = {}
    builds: list[dict[str, Any]] = []
    retags: list[dict[str, Any]] = []
    skipped: list[str] = []

    for candidate in candidates:
        oci_tag = candidate["oci_tag"]
        for cuda_base in cuda_bases:
            primary_tag = matrix_primary_tag(oci_tag, str(cuda_base["cuda_suffix"]))
            if check_ghcr:
                existing_digest = (
                    ghcr_tag_digest(
                        http_request,
                        validated_repo,
                        primary_tag,
                        ghcr_user=ghcr_user,
                        ghcr_token=ghcr_token,
                        bearer_token=ghcr_bearer,
                    )
                    if ghcr_available
                    else None
                )
                if existing_digest is not None:
                    skipped.append(primary_tag)
                    if SAFE_DIGEST_RE.match(existing_digest):
                        stale_aliases: list[str] = []
                        for alias in moving_alias_tags(candidate, cuda_base):
                            alias_digest = ghcr_tag_digest(
                                http_request,
                                validated_repo,
                                alias,
                                ghcr_user=ghcr_user,
                                ghcr_token=ghcr_token,
                                bearer_token=ghcr_bearer,
                            )
                            if alias_digest != existing_digest:
                                stale_aliases.append(f"ghcr.io/{validated_repo}:{alias}")
                        if stale_aliases:
                            retags.append(
                                {
                                    "id": primary_tag,
                                    "k3s_tag": oci_tag,
                                    "cuda_minor": cuda_base["cuda_minor"],
                                    "cuda_suffix": cuda_base["cuda_suffix"],
                                    "source": f"ghcr.io/{validated_repo}@{existing_digest}",
                                    "digest": existing_digest,
                                    "tags": stale_aliases,
                                }
                            )
                    continue

            if oci_tag not in k3s_digest_cache:
                k3s_digest_cache[oci_tag] = resolve_k3s_digest(
                    http_request,
                    oci_tag,
                    required_platforms=required_platforms,
                )
            k3s_digest = k3s_digest_cache[oci_tag]
            builds.append(
                {
                    "id": primary_tag,
                    "release": candidate["release"],
                    "k3s_tag": oci_tag,
                    "k3s_digest": k3s_digest,
                    "minor_channel": candidate["minor_channel"],
                    "is_stable": bool(candidate["is_stable"]),
                    "is_channel_latest": bool(candidate["is_channel_latest"]),
                    "cuda_minor": cuda_base["cuda_minor"],
                    "cuda_suffix": cuda_base["cuda_suffix"],
                    "cuda_tag": cuda_base["tag"],
                    "cuda_digest": cuda_base["digest"],
                    "is_default_cuda": bool(cuda_base["is_default"]),
                    "tags": build_ghcr_tags(validated_repo, candidate, cuda_base),
                }
            )

    return {
        "repo": validated_repo,
        "default_cuda": default_base["cuda_minor"],
        "cuda_tag": default_base["tag"],
        "cuda_digest": default_base["digest"],
        "cuda_bases": cuda_bases,
        "device_plugin_version": read_device_plugin_version(manifest_path),
        "has_builds": len(builds) > 0,
        "builds": builds,
        "has_retags": len(retags) > 0,
        "retags": retags,
        "skipped": skipped,
    }


def _write_github_output(path: str, plan: Mapping[str, Any]) -> None:
    lines = [
        f"default_cuda={plan['default_cuda']}",
        f"cuda_tag={plan['cuda_tag']}",
        f"cuda_digest={plan['cuda_digest']}",
        f"device_plugin_version={plan['device_plugin_version']}",
        f"has_builds={'true' if plan['has_builds'] else 'false'}",
        f"builds={json.dumps(plan['builds'], separators=(',', ':'))}",
        f"has_retags={'true' if plan['has_retags'] else 'false'}",
        f"retags={json.dumps(plan['retags'], separators=(',', ':'))}",
    ]
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def _write_step_summary(path: str, plan: Mapping[str, Any]) -> None:
    lines = [
        "### k3d-gpu Build Plan",
        "",
        f"- **Default CUDA version**: `{plan['default_cuda']}`",
        f"- **NVIDIA device plugin**: `{plan['device_plugin_version']}`",
        f"- **Builds queued**: `{len(plan['builds'])}`",
        f"- **Alias retags queued**: `{len(plan['retags'])}`",
        f"- **Skipped (already on GHCR)**: `{len(plan['skipped'])}`",
        "",
        "| CUDA Minor | Suffix | Default | NGC Base Image |",
        "| --- | --- | --- | --- |",
    ]
    for base in plan["cuda_bases"]:
        is_def = "yes" if base.get("is_default") else "no"
        lines.append(
            f"| `{base['cuda_minor']}` | `{base['cuda_suffix']}` | {is_def} | "
            f"`nvcr.io/nvidia/cuda:{base['tag']}@{base['digest']}` |"
        )
    lines.append("")
    if plan["builds"]:
        lines.extend(
            [
                "| Build ID | K3s Tag | CUDA Base | Tags to Push | K3s Digest |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for item in plan["builds"]:
            tags_str = ", ".join(f"`{t}`" for t in item["tags"])
            lines.append(
                f"| `{item['id']}` | `{item['k3s_tag']}` | `{item['cuda_tag']}` | "
                f"{tags_str} | `{item['k3s_digest'][:19]}...` |"
            )
        lines.append("")
    if plan["retags"]:
        lines.extend(
            [
                "| Build ID | Aliases to Retag | Existing Digest |",
                "| --- | --- | --- |",
            ]
        )
        for item in plan["retags"]:
            tags_str = ", ".join(f"`{t}`" for t in item["tags"])
            lines.append(
                f"| `{item['id']}` | {tags_str} | `{item['digest'][:19]}...` |"
            )
        lines.append("")
    if plan["skipped"]:
        skipped_str = ", ".join(f"`{t}`" for t in plan["skipped"])
        lines.append(f"Skipped existing tags: {skipped_str}\n")

    with open(path, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Resolve NGC CUDA bases and missing K3s × CUDA GPU matrix builds for GHCR."
    )
    parser.add_argument(
        "--repo",
        required=True,
        help="Target GitHub repository in owner/repo format (e.g. hoshiori-dev/k3d-gpu).",
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="Path to versions.json config file (default: repo root versions.json).",
    )
    parser.add_argument(
        "--minor-count",
        type=int,
        default=None,
        help="Number of latest active K3s minor channels to track (overrides versions.json).",
    )
    parser.add_argument(
        "--cuda-versions",
        default="",
        help="Optional comma-separated CUDA major.minor list override (e.g. 13.2,13.4,13.5).",
    )
    parser.add_argument(
        "--default-cuda",
        default="",
        help="Optional default CUDA major.minor override (must be in the active CUDA list).",
    )
    parser.add_argument(
        "--k3s-tag",
        default="",
        help="Optional K3s version override (e.g. v1.37.4+k3s1 or v1.37.4-k3s1).",
    )
    parser.add_argument(
        "--cuda-tag",
        default="",
        help="Optional exact NGC nvidia/cuda base tag override.",
    )
    parser.add_argument(
        "--force-rebuild",
        action="store_true",
        help="Rebuild even if the target matrix tag already exists on GHCR.",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Resolve only default NGC CUDA base and latest stable K3s (skip GHCR check).",
    )
    parser.add_argument(
        "--github-output",
        default="",
        help="Optional path to append GitHub Actions outputs.",
    )
    parser.add_argument(
        "--step-summary",
        default="",
        help="Optional path to append a Markdown summary.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cuda_versions = parse_cuda_versions_arg(args.cuda_versions) if args.cuda_versions.strip() else None
    config_path = Path(args.config) if args.config else None
    plan = resolve_plan(
        default_http_request,
        repo=args.repo,
        minor_count=args.minor_count,
        cuda_versions=cuda_versions,
        default_cuda=args.default_cuda or None,
        k3s_tag_override=args.k3s_tag or None,
        cuda_tag_override=args.cuda_tag or None,
        force_rebuild=args.force_rebuild,
        smoke=args.smoke,
        config_path=config_path,
        ghcr_user=os.environ.get("GHCR_USER") or None,
        ghcr_token=os.environ.get("GHCR_TOKEN") or None,
    )
    if args.github_output:
        _write_github_output(args.github_output, plan)
    if args.step_summary:
        _write_step_summary(args.step_summary, plan)
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)

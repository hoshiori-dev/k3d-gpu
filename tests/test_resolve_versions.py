"""Unit tests for scripts/resolve_versions.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import resolve_versions as rv  # noqa: E402


def _parse_url(url: str) -> tuple[str, str]:
    parsed = urllib.parse.urlparse(url)
    return parsed.hostname or "", parsed.path


def _json_response(
    status: int,
    payload: dict | None,
    headers: dict[str, str] | None = None,
) -> rv.HttpResponse:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    return status, dict(headers or {}), body


def _make_manifest(
    platforms: list[tuple[str, str]],
    digest: str = "sha256:" + "a" * 64,
) -> rv.HttpResponse:
    payload = {
        "schemaVersion": 2,
        "manifests": [
            {"platform": {"os": os_name, "architecture": arch}}
            for os_name, arch in platforms
        ]
        + [{"platform": {"os": "unknown", "architecture": "unknown"}}],
    }
    return _json_response(200, payload, {"docker-content-digest": digest})


class ResolveVersionsTest(unittest.TestCase):
    def test_sort_cuda_base_tags_filters_and_orders_numerically(self) -> None:
        tags = [
            "12.9.2-base-ubuntu22.04",
            "13.5.1-devel-ubuntu26.04",
            "13.5.1-runtime-ubuntu26.04",
            "13.5.1-cudnn-base-ubuntu26.04",
            "13.5.1-base-rockylinux9",
            "13.5.1-base-ubuntu24.04",
            "13.5.1-base-ubuntu26.04",
            "13.10.0-base-ubuntu24.04",
            "9.2.0-base-ubuntu18.04",
        ]
        self.assertEqual(
            rv.sort_cuda_base_tags(tags),
            [
                "13.10.0-base-ubuntu24.04",
                "13.5.1-base-ubuntu26.04",
                "13.5.1-base-ubuntu24.04",
                "12.9.2-base-ubuntu22.04",
                "9.2.0-base-ubuntu18.04",
            ],
        )

    def test_format_cuda_suffix_and_parse_versions_arg(self) -> None:
        self.assertEqual(rv.format_cuda_suffix("13.1"), "cu131")
        self.assertEqual(rv.format_cuda_suffix("13.2"), "cu132")
        self.assertEqual(rv.format_cuda_suffix(" 13.5 "), "cu135")
        self.assertEqual(
            rv.parse_cuda_versions_arg("13.2, 13.4,13.2,13.5"),
            ["13.2", "13.4", "13.5"],
        )
        for bad in ("", "13", "13.2.1", "cu132", "abc"):
            with self.assertRaises(ValueError):
                rv.parse_cuda_minor(bad)
        with self.assertRaises(ValueError):
            rv.parse_cuda_versions_arg(" , ")

    def test_load_versions_config_repo_file_and_validation(self) -> None:
        cfg = rv.load_versions_config(REPO_ROOT / "versions.json")
        self.assertEqual(cfg["minor_count"], 3)
        self.assertEqual(cfg["cuda_versions"], ["13.2", "13.4", "13.5"])
        self.assertEqual(cfg["default_cuda"], "13.5")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "versions.json"
            p.write_text(
                json.dumps({"k3s": {"minor_count": 2}, "cuda": {"versions": ["13.2", "13.10"]}}),
                encoding="utf-8",
            )
            loaded = rv.load_versions_config(p)
            self.assertEqual(loaded["default_cuda"], "13.10")

            p.write_text(
                json.dumps(
                    {
                        "k3s": {"minor_count": 2},
                        "cuda": {"versions": ["13.2", "13.4"], "default": "13.5"},
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                rv.load_versions_config(p)

            for bad_count in (0, -1, True, "3"):
                p.write_text(
                    json.dumps({"k3s": {"minor_count": bad_count}, "cuda": {"versions": ["13.2"]}}),
                    encoding="utf-8",
                )
                with self.assertRaises(ValueError):
                    rv.load_versions_config(p)

    def test_resolve_latest_cuda_base_falls_back_when_missing_arm64(self) -> None:
        digest_good = "sha256:" + "b" * 64

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            host, path = _parse_url(url)
            if host == "nvcr.io" and path == "/proxy_auth":
                return _json_response(200, {"token": "ngc-tok"})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                return _json_response(
                    200,
                    {
                        "tags": [
                            "13.5.1-base-ubuntu26.04",
                            "13.5.0-base-ubuntu24.04",
                        ]
                    },
                )
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.1-base-ubuntu26.04":
                return _make_manifest([("linux", "amd64")])
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.0-base-ubuntu24.04":
                return _make_manifest(
                    [("linux", "amd64"), ("linux", "arm64")],
                    digest=digest_good,
                )
            raise AssertionError(f"Unexpected request: {method} {url}")

        res = rv.resolve_latest_cuda_base(fake_http)
        self.assertEqual(res, {"tag": "13.5.0-base-ubuntu24.04", "digest": digest_good})

    def test_resolve_cuda_bases_fetches_tags_once_and_handles_fallback_and_override(self) -> None:
        d132 = "sha256:" + "2" * 64
        d134 = "sha256:" + "4" * 64
        d135 = "sha256:" + "5" * 64
        tags_list_calls = 0

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            nonlocal tags_list_calls
            host, path = _parse_url(url)
            if host == "nvcr.io" and path == "/proxy_auth":
                return _json_response(200, {"token": "ngc-tok"})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                tags_list_calls += 1
                return _json_response(
                    200,
                    {
                        "tags": [
                            "13.5.1-base-ubuntu26.04",
                            "13.4.3-base-ubuntu26.04",
                            "13.4.2-base-ubuntu24.04",
                            "13.2.1-base-ubuntu24.04",
                        ]
                    },
                )
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.1-base-ubuntu26.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=d135)
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.4.3-base-ubuntu26.04":
                return _make_manifest([("linux", "amd64")])
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.4.2-base-ubuntu24.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=d134)
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.2.1-base-ubuntu24.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=d132)
            raise AssertionError(f"Unexpected request: {method} {url}")

        bases = rv.resolve_cuda_bases(
            fake_http,
            cuda_versions=["13.2", "13.4", "13.5"],
            default_cuda="13.5",
        )
        self.assertEqual(tags_list_calls, 1)
        self.assertEqual(
            bases,
            [
                {
                    "cuda_minor": "13.2",
                    "cuda_suffix": "cu132",
                    "tag": "13.2.1-base-ubuntu24.04",
                    "digest": d132,
                    "is_default": False,
                },
                {
                    "cuda_minor": "13.4",
                    "cuda_suffix": "cu134",
                    "tag": "13.4.2-base-ubuntu24.04",
                    "digest": d134,
                    "is_default": False,
                },
                {
                    "cuda_minor": "13.5",
                    "cuda_suffix": "cu135",
                    "tag": "13.5.1-base-ubuntu26.04",
                    "digest": d135,
                    "is_default": True,
                },
            ],
        )

        overridden = rv.resolve_cuda_bases(fake_http, override_tag="13.2.1-base-ubuntu24.04")
        self.assertEqual(
            overridden,
            [
                {
                    "cuda_minor": "13.2",
                    "cuda_suffix": "cu132",
                    "tag": "13.2.1-base-ubuntu24.04",
                    "digest": d132,
                    "is_default": True,
                }
            ],
        )

        with self.assertRaises(RuntimeError):
            rv.resolve_cuda_bases(fake_http, cuda_versions=["13.1"])

        with self.assertRaises(ValueError):
            rv.resolve_cuda_bases(fake_http, override_tag="invalid-tag")

    def test_discover_k3s_candidates_excludes_prerelease_and_includes_stable(self) -> None:
        channels_payload = {
            "data": [
                {"id": "stable", "latest": "v1.34.13+k3s1"},
                {"id": "latest", "latest": "v1.37.4+k3s1"},
                {"id": "testing", "latest": "v1.38.0-rc1+k3s1"},
                {"id": "v1.38", "latest": "v1.38.0-rc1+k3s1"},
                {"id": "v1.37", "latest": "v1.37.4+k3s1"},
                {"id": "v1.36", "latest": "v1.36.8+k3s1"},
                {"id": "v1.35", "latest": "v1.35.12+k3s1"},
                {"id": "v1.34", "latest": "v1.34.13+k3s1"},
            ]
        }

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            self.assertEqual(method, "GET")
            return _json_response(200, channels_payload)

        candidates = rv.discover_k3s_candidates(fake_http, minor_count=3)
        self.assertEqual(
            [c["oci_tag"] for c in candidates],
            ["v1.37.4-k3s1", "v1.36.8-k3s1", "v1.35.12-k3s1", "v1.34.13-k3s1"],
        )
        self.assertFalse(candidates[0]["is_stable"])
        self.assertTrue(candidates[0]["is_channel_latest"])
        self.assertTrue(candidates[3]["is_stable"])
        self.assertFalse(candidates[3]["is_channel_latest"])

    def test_build_ghcr_tags_legacy_and_matrix(self) -> None:
        self.assertEqual(
            rv.build_ghcr_tags(
                "Hoshiori-Dev/k3d-gpu",
                {
                    "oci_tag": "v1.37.4-k3s1",
                    "minor_channel": "v1.37",
                    "is_stable": True,
                    "is_channel_latest": True,
                },
            ),
            [
                "ghcr.io/hoshiori-dev/k3d-gpu:v1.37.4-k3s1",
                "ghcr.io/hoshiori-dev/k3d-gpu:v1.37",
                "ghcr.io/hoshiori-dev/k3d-gpu:stable",
                "ghcr.io/hoshiori-dev/k3d-gpu:latest",
            ],
        )
        self.assertEqual(
            rv.build_ghcr_tags(
                "hoshiori-dev/k3d-gpu",
                {
                    "oci_tag": "v1.35.12-k3s1",
                    "minor_channel": "v1.35",
                    "is_stable": False,
                    "is_channel_latest": False,
                },
            ),
            ["ghcr.io/hoshiori-dev/k3d-gpu:v1.35.12-k3s1"],
        )

        # Default CUDA + stable + channel latest
        self.assertEqual(
            rv.build_ghcr_tags(
                "hoshiori-dev/k3d-gpu",
                {
                    "oci_tag": "v1.36.8-k3s1",
                    "minor_channel": "v1.36",
                    "is_stable": True,
                    "is_channel_latest": True,
                },
                {"cuda_suffix": "cu135", "is_default": True},
            ),
            [
                "ghcr.io/hoshiori-dev/k3d-gpu:v1.36.8-k3s1-cu135",
                "ghcr.io/hoshiori-dev/k3d-gpu:v1.36-cu135",
                "ghcr.io/hoshiori-dev/k3d-gpu:stable-cu135",
                "ghcr.io/hoshiori-dev/k3d-gpu:latest-cu135",
                "ghcr.io/hoshiori-dev/k3d-gpu:v1.36.8-k3s1",
                "ghcr.io/hoshiori-dev/k3d-gpu:v1.36",
                "ghcr.io/hoshiori-dev/k3d-gpu:stable",
                "ghcr.io/hoshiori-dev/k3d-gpu:latest",
            ],
        )

        # Non-default CUDA + stable + channel latest
        self.assertEqual(
            rv.build_ghcr_tags(
                "hoshiori-dev/k3d-gpu",
                {
                    "oci_tag": "v1.36.8-k3s1",
                    "minor_channel": "v1.36",
                    "is_stable": True,
                    "is_channel_latest": True,
                },
                {"cuda_suffix": "cu132", "is_default": False},
            ),
            [
                "ghcr.io/hoshiori-dev/k3d-gpu:v1.36.8-k3s1-cu132",
                "ghcr.io/hoshiori-dev/k3d-gpu:v1.36-cu132",
                "ghcr.io/hoshiori-dev/k3d-gpu:stable-cu132",
                "ghcr.io/hoshiori-dev/k3d-gpu:latest-cu132",
            ],
        )

        # Non-default CUDA + non-latest pinned release
        self.assertEqual(
            rv.build_ghcr_tags(
                "hoshiori-dev/k3d-gpu",
                {
                    "oci_tag": "v1.35.12-k3s1",
                    "minor_channel": "v1.35",
                    "is_stable": False,
                    "is_channel_latest": False,
                },
                {"cuda_suffix": "cu134", "is_default": False},
            ),
            ["ghcr.io/hoshiori-dev/k3d-gpu:v1.35.12-k3s1-cu134"],
        )

    def test_ghcr_tag_exists_statuses(self) -> None:
        valid_digest = "sha256:" + "a" * 64

        def make_http(token_status: int, head_status: int, digest_header: str | None = valid_digest):
            def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
                host, path = _parse_url(url)
                if host == "ghcr.io" and path == "/token":
                    if token_status == 200:
                        return _json_response(200, {"token": "ghcr-tok"})
                    return _json_response(token_status, {"errors": []})
                resp_headers = {"docker-content-digest": digest_header} if digest_header is not None else {}
                return head_status, resp_headers, b""

            return fake_http

        self.assertTrue(rv.ghcr_tag_exists(make_http(200, 200), "hoshiori-dev/k3d-gpu", "v1.37.4-k3s1"))
        self.assertFalse(rv.ghcr_tag_exists(make_http(200, 404), "hoshiori-dev/k3d-gpu", "v1.37.4-k3s1"))
        self.assertFalse(rv.ghcr_tag_exists(make_http(403, 0), "hoshiori-dev/k3d-gpu", "v1.37.4-k3s1"))
        with self.assertRaises(RuntimeError):
            rv.ghcr_tag_exists(make_http(200, 200, digest_header=""), "hoshiori-dev/k3d-gpu", "v1.37.4-k3s1")
        with self.assertRaises(RuntimeError):
            rv.ghcr_tag_exists(
                make_http(401, 0),
                "hoshiori-dev/k3d-gpu",
                "v1.37.4-k3s1",
                ghcr_user="bot",
                ghcr_token="bad",
            )

    def test_resolve_plan_matrix_skips_existing_caches_k3s_and_respects_force_rebuild(self) -> None:
        cuda_132_digest = "sha256:" + "2" * 64
        cuda_135_digest = "sha256:" + "5" * 64
        k3s_digest = "sha256:" + "d" * 64
        existing_digest = "sha256:" + "9" * 64
        dockerhub_calls: dict[str, int] = {}
        ghcr_token_calls = 0

        existing_tags = {
            "v1.37.4-k3s1-cu135",
            "v1.37-cu135",
            "stable-cu135",
            "latest-cu135",
            "v1.37.4-k3s1",
            "v1.37",
            "stable",
            "latest",
        }

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            nonlocal ghcr_token_calls
            host, path = _parse_url(url)
            if host == "nvcr.io" and path == "/proxy_auth":
                return _json_response(200, {"token": "ngc-tok"})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                return _json_response(
                    200,
                    {"tags": ["13.5.1-base-ubuntu26.04", "13.2.1-base-ubuntu24.04"]},
                )
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.1-base-ubuntu26.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=cuda_135_digest)
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.2.1-base-ubuntu24.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=cuda_132_digest)
            if host == "update.k3s.io" and path == "/v1-release/channels":
                return _json_response(
                    200,
                    {
                        "data": [
                            {"id": "stable", "latest": "v1.37.4+k3s1"},
                            {"id": "v1.37", "latest": "v1.37.4+k3s1"},
                            {"id": "v1.36", "latest": "v1.36.8+k3s1"},
                        ]
                    },
                )
            if host == "ghcr.io" and path == "/token":
                ghcr_token_calls += 1
                return _json_response(200, {"token": "ghcr-tok"})
            if host == "ghcr.io" and path.startswith("/v2/hoshiori-dev/k3d-gpu/manifests/"):
                tag = path.rsplit("/", 1)[-1]
                if tag in existing_tags:
                    return 200, {"docker-content-digest": existing_digest}, b""
                return 404, {}, b""
            if host == "auth.docker.io" and path == "/token":
                return _json_response(200, {"token": "dh-tok"})
            if host == "registry-1.docker.io" and path.startswith("/v2/rancher/k3s/manifests/"):
                tag = path.rsplit("/", 1)[-1]
                dockerhub_calls[tag] = dockerhub_calls.get(tag, 0) + 1
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=k3s_digest)
            raise AssertionError(f"Unexpected request: {method} {url}")

        plan = rv.resolve_plan(
            fake_http,
            repo="hoshiori-dev/k3d-gpu",
            minor_count=2,
            cuda_versions=["13.2", "13.5"],
            config_path=None,
        )
        self.assertTrue(plan["has_builds"])
        self.assertEqual(plan["default_cuda"], "13.5")
        self.assertEqual(plan["cuda_tag"], "13.5.1-base-ubuntu26.04")
        self.assertEqual(ghcr_token_calls, 1)
        self.assertEqual(plan["skipped"], ["v1.37.4-k3s1-cu135"])
        self.assertEqual(
            [b["id"] for b in plan["builds"]],
            ["v1.37.4-k3s1-cu132", "v1.36.8-k3s1-cu132", "v1.36.8-k3s1-cu135"],
        )
        self.assertEqual(dockerhub_calls, {"v1.37.4-k3s1": 1, "v1.36.8-k3s1": 1})

        forced = rv.resolve_plan(
            fake_http,
            repo="hoshiori-dev/k3d-gpu",
            minor_count=2,
            cuda_versions=["13.2", "13.5"],
            force_rebuild=True,
            config_path=None,
        )
        self.assertEqual(forced["skipped"], [])
        self.assertEqual(
            [b["id"] for b in forced["builds"]],
            [
                "v1.37.4-k3s1-cu132",
                "v1.37.4-k3s1-cu135",
                "v1.36.8-k3s1-cu132",
                "v1.36.8-k3s1-cu135",
            ],
        )

    def test_resolve_plan_smoke_returns_single_default_matrix_cell(self) -> None:
        cuda_135_digest = "sha256:" + "5" * 64
        k3s_digest = "sha256:" + "d" * 64

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            host, path = _parse_url(url)
            if host == "nvcr.io" and path == "/proxy_auth":
                return _json_response(200, {"token": "ngc-tok"})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                return _json_response(
                    200,
                    {
                        "tags": [
                            "13.5.1-base-ubuntu26.04",
                            "13.4.3-base-ubuntu26.04",
                            "13.2.1-base-ubuntu24.04",
                        ]
                    },
                )
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.1-base-ubuntu26.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=cuda_135_digest)
            if host == "update.k3s.io" and path == "/v1-release/channels":
                return _json_response(
                    200,
                    {
                        "data": [
                            {"id": "stable", "latest": "v1.36.8+k3s1"},
                            {"id": "v1.37", "latest": "v1.37.4+k3s1"},
                            {"id": "v1.36", "latest": "v1.36.8+k3s1"},
                        ]
                    },
                )
            if host == "auth.docker.io" and path == "/token":
                return _json_response(200, {"token": "dh-tok"})
            if host == "registry-1.docker.io" and path.startswith("/v2/rancher/k3s/manifests/"):
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=k3s_digest)
            raise AssertionError(f"Unexpected request: {method} {url}")

        plan = rv.resolve_plan(
            fake_http,
            repo="hoshiori-dev/k3d-gpu",
            smoke=True,
            config_path=REPO_ROOT / "versions.json",
        )
        self.assertEqual(len(plan["cuda_bases"]), 1)
        self.assertEqual(len(plan["builds"]), 1)
        self.assertEqual(plan["builds"][0]["id"], "v1.36.8-k3s1-cu135")
        self.assertTrue(plan["builds"][0]["is_default_cuda"])

    def test_resolve_plan_override_cuda_versions_picks_highest_when_default_omitted(self) -> None:
        d132 = "sha256:" + "2" * 64
        d134 = "sha256:" + "4" * 64
        k3s_digest = "sha256:" + "d" * 64

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            host, path = _parse_url(url)
            if host == "nvcr.io" and path == "/proxy_auth":
                return _json_response(200, {"token": "ngc-tok"})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                return _json_response(
                    200,
                    {"tags": ["13.4.3-base-ubuntu26.04", "13.2.1-base-ubuntu24.04"]},
                )
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.4.3-base-ubuntu26.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=d134)
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.2.1-base-ubuntu24.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=d132)
            if host == "update.k3s.io" and path == "/v1-release/channels":
                return _json_response(
                    200,
                    {"data": [{"id": "stable", "latest": "v1.36.8+k3s1"}, {"id": "v1.36", "latest": "v1.36.8+k3s1"}]},
                )
            if host == "auth.docker.io" and path == "/token":
                return _json_response(200, {"token": "dh-tok"})
            if host == "registry-1.docker.io" and path.startswith("/v2/rancher/k3s/manifests/"):
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=k3s_digest)
            raise AssertionError(f"Unexpected request: {method} {url}")

        # Repo versions.json sets default=13.5; passing cuda_versions=['13.2','13.4'] without default_cuda
        # must choose 13.4 instead of failing.
        plan = rv.resolve_plan(
            fake_http,
            repo="hoshiori-dev/k3d-gpu",
            cuda_versions=["13.2", "13.4"],
            force_rebuild=True,
            config_path=REPO_ROOT / "versions.json",
        )
        self.assertEqual(plan["default_cuda"], "13.4")
        self.assertEqual(
            [b["is_default_cuda"] for b in plan["builds"]],
            [False, True],
        )

    def test_input_validation_rejects_bad_values(self) -> None:
        for bad_repo in ["../evil", "owner/repo/extra", "owner/repo;rm -rf /", ""]:
            with self.assertRaises(ValueError):
                rv.validate_repo(bad_repo)
        for bad_tag in ["v1.37;id", "$(whoami)", "-leading-dash", "", "a" * 129]:
            with self.assertRaises(ValueError):
                rv.validate_tag(bad_tag)

    def test_manifest_platforms_normalizes_arm64_v8(self) -> None:
        cuda_digest = "sha256:" + "e" * 64
        k3s_digest = "sha256:" + "f" * 64
        variant_index = {
            "schemaVersion": 2,
            "manifests": [
                {"platform": {"os": "linux", "architecture": "amd64"}},
                {"platform": {"os": "linux", "architecture": "arm64", "variant": "v8"}},
            ],
        }

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            host, path = _parse_url(url)
            if host == "nvcr.io" and path == "/proxy_auth":
                return _json_response(200, {"token": "ngc-tok"})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                return _json_response(200, {"tags": ["13.5.1-base-ubuntu26.04"]})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.1-base-ubuntu26.04":
                return _json_response(200, variant_index, {"docker-content-digest": cuda_digest})
            if host == "auth.docker.io" and path == "/token":
                return _json_response(200, {"token": "dh-tok"})
            if host == "registry-1.docker.io" and path.startswith("/v2/rancher/k3s/manifests/"):
                return _json_response(200, variant_index, {"docker-content-digest": k3s_digest})
            raise AssertionError(f"Unexpected request: {method} {url}")

        cuda = rv.resolve_latest_cuda_base(fake_http)
        self.assertEqual(cuda, {"tag": "13.5.1-base-ubuntu26.04", "digest": cuda_digest})
        self.assertEqual(rv.resolve_k3s_digest(fake_http, "v1.37.4-k3s1"), k3s_digest)

    def test_resolve_plan_retags_stale_moving_and_default_aliases(self) -> None:
        cuda_digest = "sha256:" + "1" * 64
        exact_digest = "sha256:" + "2" * 64
        old_digest = "sha256:" + "3" * 64

        current_tags = {"v1.37.4-k3s1-cu135", "v1.37-cu135", "stable-cu135", "latest-cu135", "v1.37"}
        stale_tags = {"v1.37.4-k3s1", "stable", "latest"}

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            host, path = _parse_url(url)
            if host == "nvcr.io" and path == "/proxy_auth":
                return _json_response(200, {"token": "ngc-tok"})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                return _json_response(200, {"tags": ["13.5.1-base-ubuntu26.04"]})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.1-base-ubuntu26.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=cuda_digest)
            if host == "update.k3s.io" and path == "/v1-release/channels":
                return _json_response(
                    200,
                    {
                        "data": [
                            {"id": "stable", "latest": "v1.37.4+k3s1"},
                            {"id": "v1.37", "latest": "v1.37.4+k3s1"},
                        ]
                    },
                )
            if host == "ghcr.io" and path == "/token":
                return _json_response(200, {"token": "ghcr-tok"})
            if host == "ghcr.io" and path.startswith("/v2/hoshiori-dev/k3d-gpu/manifests/"):
                tag = path.rsplit("/", 1)[-1]
                if tag in current_tags:
                    return 200, {"docker-content-digest": exact_digest}, b""
                if tag in stale_tags:
                    return 200, {"docker-content-digest": old_digest}, b""
            raise AssertionError(f"Unexpected request: {method} {url}")

        plan = rv.resolve_plan(
            fake_http,
            repo="hoshiori-dev/k3d-gpu",
            minor_count=1,
            cuda_versions=["13.5"],
            config_path=None,
        )
        self.assertFalse(plan["has_builds"])
        self.assertEqual(plan["builds"], [])
        self.assertEqual(plan["skipped"], ["v1.37.4-k3s1-cu135"])
        self.assertTrue(plan["has_retags"])
        self.assertEqual(
            plan["retags"],
            [
                {
                    "id": "v1.37.4-k3s1-cu135",
                    "k3s_tag": "v1.37.4-k3s1",
                    "cuda_minor": "13.5",
                    "cuda_suffix": "cu135",
                    "source": f"ghcr.io/hoshiori-dev/k3d-gpu@{exact_digest}",
                    "digest": exact_digest,
                    "tags": [
                        "ghcr.io/hoshiori-dev/k3d-gpu:v1.37.4-k3s1",
                        "ghcr.io/hoshiori-dev/k3d-gpu:stable",
                        "ghcr.io/hoshiori-dev/k3d-gpu:latest",
                    ],
                }
            ],
        )

    def test_resolve_plan_skips_retags_when_aliases_already_match(self) -> None:
        cuda_digest = "sha256:" + "1" * 64
        exact_digest = "sha256:" + "2" * 64

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            host, path = _parse_url(url)
            if host == "nvcr.io" and path == "/proxy_auth":
                return _json_response(200, {"token": "ngc-tok"})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                return _json_response(200, {"tags": ["13.5.1-base-ubuntu26.04"]})
            if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.1-base-ubuntu26.04":
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=cuda_digest)
            if host == "update.k3s.io" and path == "/v1-release/channels":
                return _json_response(
                    200,
                    {
                        "data": [
                            {"id": "stable", "latest": "v1.37.4+k3s1"},
                            {"id": "v1.37", "latest": "v1.37.4+k3s1"},
                        ]
                    },
                )
            if host == "ghcr.io" and path == "/token":
                return _json_response(200, {"token": "ghcr-tok"})
            if host == "ghcr.io" and path.startswith("/v2/hoshiori-dev/k3d-gpu/manifests/"):
                return 200, {"docker-content-digest": exact_digest}, b""
            raise AssertionError(f"Unexpected request: {method} {url}")

        plan = rv.resolve_plan(
            fake_http,
            repo="hoshiori-dev/k3d-gpu",
            minor_count=1,
            cuda_versions=["13.5"],
            config_path=None,
        )
        self.assertFalse(plan["has_builds"])
        self.assertFalse(plan["has_retags"])
        self.assertEqual(plan["retags"], [])

    def test_read_device_plugin_version_handles_digest_pinned_image(self) -> None:
        manifest_path = Path(__file__).resolve().parent.parent / "manifests" / "nvidia-device-plugin-daemonset.yaml"
        content = manifest_path.read_text(encoding="utf-8")
        self.assertIn("image: nvcr.io/nvidia/k8s-device-plugin:v0.20.2@sha256:", content)
        self.assertEqual(rv.read_device_plugin_version(manifest_path), "v0.20.2")

    def test_discover_k3s_candidates_rejects_prerelease_stable_channel(self) -> None:
        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            return _json_response(
                200,
                {
                    "data": [
                        {"id": "stable", "latest": "v1.38.0-rc1+k3s1"},
                        {"id": "v1.37", "latest": "v1.37.4+k3s1"},
                    ]
                },
            )

        with self.assertRaises(RuntimeError):
            rv.discover_k3s_candidates(fake_http, minor_count=1)

    def test_ghcr_tag_digest_rejects_200_without_valid_digest(self) -> None:
        valid_digest = "sha256:" + "b" * 64

        def make_http(head_digest: str | None, get_digest: str | None):
            def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
                host, path = _parse_url(url)
                if host == "ghcr.io" and path == "/token":
                    return _json_response(200, {"token": "ghcr-tok"})
                chosen = head_digest if method == "HEAD" else get_digest
                resp_headers = {"docker-content-digest": chosen} if chosen is not None else {}
                return 200, resp_headers, b""

            return fake_http

        # HEAD missing digest falls back to GET and returns valid digest.
        self.assertEqual(
            rv.ghcr_tag_digest(make_http(None, valid_digest), "hoshiori-dev/k3d-gpu", "v1.37.4-k3s1"),
            valid_digest,
        )
        # Empty or malformed digest on both HEAD and GET fails closed.
        for bad in (None, "", "sha256:not-a-digest"):
            with self.assertRaises(RuntimeError):
                rv.ghcr_tag_digest(make_http(bad, bad), "hoshiori-dev/k3d-gpu", "v1.37.4-k3s1")

    def test_cuda_versions_rejects_suffix_collision(self) -> None:
        self.assertEqual(rv.parse_cuda_versions_arg("13.2, 13.2"), ["13.2"])
        with self.assertRaises(ValueError):
            rv.parse_cuda_versions_arg("1.23,12.3")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "versions.json"
            p.write_text(
                json.dumps({"k3s": {"minor_count": 3}, "cuda": {"versions": ["1.23", "12.3"]}}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                rv.load_versions_config(p)

    def test_registry_digests_reject_malformed_sha256_headers(self) -> None:
        for bad_digest in ("sha256:not-a-digest", "sha256:" + "A" * 64, "sha256:1234", ""):
            def make_http(digest_value: str) -> rv.HttpRequestFn:
                def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
                    host, path = _parse_url(url)
                    if host == "nvcr.io" and path == "/proxy_auth":
                        return _json_response(200, {"token": "ngc-tok"})
                    if host == "nvcr.io" and path == "/v2/nvidia/cuda/tags/list":
                        return _json_response(200, {"tags": ["13.5.1-base-ubuntu26.04"]})
                    if host == "nvcr.io" and path == "/v2/nvidia/cuda/manifests/13.5.1-base-ubuntu26.04":
                        return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=digest_value)
                    if host == "auth.docker.io" and path == "/token":
                        return _json_response(200, {"token": "dh-tok"})
                    if host == "registry-1.docker.io" and path.startswith("/v2/rancher/k3s/manifests/"):
                        return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=digest_value)
                    raise AssertionError(f"Unexpected request: {method} {url}")

                return fake_http

            fake_http = make_http(bad_digest)
            with self.assertRaises(RuntimeError):
                rv.resolve_cuda_bases(fake_http, cuda_versions=["13.5"])
            with self.assertRaises(RuntimeError):
                rv.resolve_cuda_bases(fake_http, override_tag="13.5.1-base-ubuntu26.04")
            with self.assertRaises(RuntimeError):
                rv.resolve_latest_cuda_base(fake_http)
            with self.assertRaises(RuntimeError):
                rv.resolve_k3s_digest(fake_http, "v1.37.4-k3s1")


if __name__ == "__main__":
    unittest.main()

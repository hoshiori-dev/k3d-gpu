"""Unit tests for scripts/resolve_versions.py."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import resolve_versions as rv  # noqa: E402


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

    def test_resolve_latest_cuda_base_falls_back_when_missing_arm64(self) -> None:
        digest_good = "sha256:" + "b" * 64

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            if "proxy_auth" in url:
                return _json_response(200, {"token": "ngc-tok"})
            if url.endswith("/tags/list"):
                return _json_response(
                    200,
                    {
                        "tags": [
                            "13.5.1-base-ubuntu26.04",
                            "13.5.0-base-ubuntu24.04",
                        ]
                    },
                )
            if url.endswith("/13.5.1-base-ubuntu26.04"):
                return _make_manifest([("linux", "amd64")])
            if url.endswith("/13.5.0-base-ubuntu24.04"):
                return _make_manifest(
                    [("linux", "amd64"), ("linux", "arm64")],
                    digest=digest_good,
                )
            raise AssertionError(f"Unexpected request: {method} {url}")

        res = rv.resolve_latest_cuda_base(fake_http)
        self.assertEqual(res, {"tag": "13.5.0-base-ubuntu24.04", "digest": digest_good})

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

    def test_build_ghcr_tags(self) -> None:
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

    def test_ghcr_tag_exists_statuses(self) -> None:
        valid_digest = "sha256:" + "a" * 64

        def make_http(token_status: int, head_status: int, digest_header: str | None = valid_digest):
            def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
                if "ghcr.io/token" in url:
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

    def test_resolve_plan_skips_existing_and_respects_force_rebuild(self) -> None:
        cuda_digest = "sha256:" + "c" * 64
        k3s_digest = "sha256:" + "d" * 64
        existing_digest = "sha256:" + "9" * 64

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            if "nvcr.io/proxy_auth" in url:
                return _json_response(200, {"token": "ngc-tok"})
            if "nvcr.io/v2/nvidia/cuda/tags/list" in url:
                return _json_response(200, {"tags": ["13.5.1-base-ubuntu26.04"]})
            if "nvcr.io/v2/nvidia/cuda/manifests/" in url:
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=cuda_digest)
            if "update.k3s.io" in url:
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
            if "ghcr.io/token" in url:
                return _json_response(200, {"token": "ghcr-tok"})
            if any(
                f"ghcr.io/v2/hoshiori-dev/k3d-gpu/manifests/{tag}" in url
                for tag in ("v1.37.4-k3s1", "v1.37", "stable", "latest")
            ):
                return 200, {"docker-content-digest": existing_digest}, b""
            if "ghcr.io/v2/hoshiori-dev/k3d-gpu/manifests/v1.36.8-k3s1" in url:
                return 404, {}, b""
            if "auth.docker.io/token" in url:
                return _json_response(200, {"token": "dh-tok"})
            if "registry-1.docker.io/v2/rancher/k3s/manifests/" in url:
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=k3s_digest)
            raise AssertionError(f"Unexpected request: {method} {url}")

        plan = rv.resolve_plan(fake_http, repo="hoshiori-dev/k3d-gpu", minor_count=2)
        self.assertTrue(plan["has_builds"])
        self.assertEqual(plan["skipped"], ["v1.37.4-k3s1"])
        self.assertEqual([b["k3s_tag"] for b in plan["builds"]], ["v1.36.8-k3s1"])

        forced = rv.resolve_plan(
            fake_http,
            repo="hoshiori-dev/k3d-gpu",
            minor_count=2,
            force_rebuild=True,
        )
        self.assertEqual(forced["skipped"], [])
        self.assertEqual(
            [b["k3s_tag"] for b in forced["builds"]],
            ["v1.37.4-k3s1", "v1.36.8-k3s1"],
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
            if "nvcr.io/proxy_auth" in url:
                return _json_response(200, {"token": "ngc-tok"})
            if "nvcr.io/v2/nvidia/cuda/tags/list" in url:
                return _json_response(200, {"tags": ["13.5.1-base-ubuntu26.04"]})
            if "nvcr.io/v2/nvidia/cuda/manifests/" in url:
                return _json_response(200, variant_index, {"docker-content-digest": cuda_digest})
            if "auth.docker.io/token" in url:
                return _json_response(200, {"token": "dh-tok"})
            if "registry-1.docker.io/v2/rancher/k3s/manifests/" in url:
                return _json_response(200, variant_index, {"docker-content-digest": k3s_digest})
            raise AssertionError(f"Unexpected request: {method} {url}")

        cuda = rv.resolve_latest_cuda_base(fake_http)
        self.assertEqual(cuda, {"tag": "13.5.1-base-ubuntu26.04", "digest": cuda_digest})
        self.assertEqual(rv.resolve_k3s_digest(fake_http, "v1.37.4-k3s1"), k3s_digest)

    def test_resolve_plan_retags_stale_moving_aliases_for_existing_release(self) -> None:
        cuda_digest = "sha256:" + "1" * 64
        exact_digest = "sha256:" + "2" * 64
        old_digest = "sha256:" + "3" * 64

        def fake_http(method: str, url: str, headers=None) -> rv.HttpResponse:
            if "nvcr.io/proxy_auth" in url:
                return _json_response(200, {"token": "ngc-tok"})
            if "nvcr.io/v2/nvidia/cuda/tags/list" in url:
                return _json_response(200, {"tags": ["13.5.1-base-ubuntu26.04"]})
            if "nvcr.io/v2/nvidia/cuda/manifests/" in url:
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=cuda_digest)
            if "update.k3s.io" in url:
                return _json_response(
                    200,
                    {
                        "data": [
                            {"id": "stable", "latest": "v1.37.4+k3s1"},
                            {"id": "v1.37", "latest": "v1.37.4+k3s1"},
                        ]
                    },
                )
            if "ghcr.io/token" in url:
                return _json_response(200, {"token": "ghcr-tok"})
            if url.endswith("/manifests/v1.37.4-k3s1") or url.endswith("/manifests/v1.37"):
                return 200, {"docker-content-digest": exact_digest}, b""
            if url.endswith("/manifests/stable") or url.endswith("/manifests/latest"):
                return 200, {"docker-content-digest": old_digest}, b""
            raise AssertionError(f"Unexpected request: {method} {url}")

        plan = rv.resolve_plan(fake_http, repo="hoshiori-dev/k3d-gpu", minor_count=1)
        self.assertFalse(plan["has_builds"])
        self.assertEqual(plan["builds"], [])
        self.assertEqual(plan["skipped"], ["v1.37.4-k3s1"])
        self.assertTrue(plan["has_retags"])
        self.assertEqual(
            plan["retags"],
            [
                {
                    "k3s_tag": "v1.37.4-k3s1",
                    "source": f"ghcr.io/hoshiori-dev/k3d-gpu@{exact_digest}",
                    "digest": exact_digest,
                    "tags": [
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
            if "nvcr.io/proxy_auth" in url:
                return _json_response(200, {"token": "ngc-tok"})
            if "nvcr.io/v2/nvidia/cuda/tags/list" in url:
                return _json_response(200, {"tags": ["13.5.1-base-ubuntu26.04"]})
            if "nvcr.io/v2/nvidia/cuda/manifests/" in url:
                return _make_manifest([("linux", "amd64"), ("linux", "arm64")], digest=cuda_digest)
            if "update.k3s.io" in url:
                return _json_response(
                    200,
                    {
                        "data": [
                            {"id": "stable", "latest": "v1.37.4+k3s1"},
                            {"id": "v1.37", "latest": "v1.37.4+k3s1"},
                        ]
                    },
                )
            if "ghcr.io/token" in url:
                return _json_response(200, {"token": "ghcr-tok"})
            if "ghcr.io/v2/hoshiori-dev/k3d-gpu/manifests/" in url:
                return 200, {"docker-content-digest": exact_digest}, b""
            raise AssertionError(f"Unexpected request: {method} {url}")

        plan = rv.resolve_plan(fake_http, repo="hoshiori-dev/k3d-gpu", minor_count=1)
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
                if "ghcr.io/token" in url:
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


if __name__ == "__main__":
    unittest.main()

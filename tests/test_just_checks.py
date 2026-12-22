"""Unit tests for custom checks defined in just/*.just."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VALID_SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def _run_just(recipe: str, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["just", recipe, str(root)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _write_valid_structure_fixture(root: Path) -> None:
    wf_dir = root / ".github" / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "ci.yml").write_text(
        f"""name: CI
on: [push]
permissions: {{}}
jobs:
  test:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@{VALID_SHA} # v7.0.1
        with:
          persist-credentials: false
""",
        encoding="utf-8",
    )
    (root / "mise.toml").write_text(
        '[tools]\njq = "1.8.2"\njust = "1.60.0"\n',
        encoding="utf-8",
    )
    (root / "flake.nix").write_text(
        """{
  outputs = { nixpkgs, ... }: {
    devShells.default = pkgs.mkShell {
      packages = with pkgs; [
        jq
        just
      ];
    };
  };
}
""",
        encoding="utf-8",
    )


class CheckStructureTest(unittest.TestCase):
    def test_valid_fixture_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_structure_fixture(root)
            res = _run_just("check-structure", root)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(json.loads(res.stdout)["count"], 0)

    def test_missing_top_level_permissions_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_structure_fixture(root)
            wf = root / ".github" / "workflows" / "ci.yml"
            wf.write_text(wf.read_text(encoding="utf-8").replace("permissions: {}\n", ""), encoding="utf-8")
            res = _run_just("check-structure", root)
            self.assertEqual(res.returncode, 1)
            self.assertIn("workflow-permissions", res.stderr)

    def test_unpinned_action_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_structure_fixture(root)
            wf = root / ".github" / "workflows" / "ci.yml"
            wf.write_text(
                wf.read_text(encoding="utf-8").replace(f"actions/checkout@{VALID_SHA}", "actions/checkout@v4"),
                encoding="utf-8",
            )
            res = _run_just("check-structure", root)
            self.assertEqual(res.returncode, 1)
            self.assertIn("workflow-sha-pin", res.stderr)

    def test_checkout_missing_persist_credentials_false_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_structure_fixture(root)
            wf = root / ".github" / "workflows" / "ci.yml"
            wf.write_text(
                wf.read_text(encoding="utf-8").replace("        with:\n          persist-credentials: false\n", ""),
                encoding="utf-8",
            )
            res = _run_just("check-structure", root)
            self.assertEqual(res.returncode, 1)
            self.assertIn("checkout-persist-credentials", res.stderr)

    def test_mise_flake_parity_mismatch_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_structure_fixture(root)
            (root / "mise.toml").write_text(
                '[tools]\njq = "1.8.2"\njust = "1.60.0"\nk3d = "5.9.0"\n',
                encoding="utf-8",
            )
            res = _run_just("check-structure", root)
            self.assertEqual(res.returncode, 1)
            self.assertIn("tool-parity", res.stderr)
            self.assertIn("k3d", res.stderr)


def _write_valid_harness_fixture(root: Path) -> None:
    for rel in [
        ".agents/environment.json",
        ".agents/setup_environment.sh",
        "mise.toml",
        "flake.nix",
        "just/checks.just",
        "just/harness.just",
        "just/image.just",
        "lefthook.yml",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/workflows/ci.yml",
        ".github/workflows/build-and-push.yml",
        ".github/workflows/secret-scan.yml",
    ]:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# stub\n", encoding="utf-8")

    (root / "justfile").write_text("check:\n    @true\n", encoding="utf-8")
    knowledge = root / ".agents" / "knowledge"
    knowledge.mkdir(parents=True, exist_ok=True)
    for name in [
        "harness-decisions.md",
        "environment.md",
        "verification.md",
        "checks.md",
        "authority.md",
        "threat-model.md",
        "code-review.md",
    ]:
        (knowledge / name).write_text(f"Read this when working on {name}.\n", encoding="utf-8")

    (root / "AGENTS.md").write_text(
        "\n".join(
            [
                "# fixture",
                "Run `just check`.",
                ".agents/knowledge/harness-decisions.md",
                ".agents/knowledge/environment.md",
                ".agents/knowledge/verification.md",
                ".agents/knowledge/checks.md",
                ".agents/knowledge/authority.md",
                ".agents/knowledge/threat-model.md",
                ".agents/knowledge/code-review.md",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text("## Usage\n\n[ZH](README.zh.md)\n\n```sh\necho hi\n```\n", encoding="utf-8")
    (root / "README.zh.md").write_text("## 用法\n\n[EN](README.md)\n\n```sh\necho hi\n```\n", encoding="utf-8")


class CheckHarnessTest(unittest.TestCase):
    def test_valid_fixture_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_harness_fixture(root)
            res = _run_just("check-harness", root)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(json.loads(res.stdout)["count"], 0)

    def test_entrypoint_over_budget_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_harness_fixture(root)
            agents = root / "AGENTS.md"
            agents.write_text(agents.read_text(encoding="utf-8") + ("line\n" * 120), encoding="utf-8")
            res = _run_just("check-harness", root)
            self.assertEqual(res.returncode, 1)
            self.assertIn("entrypoint-budget", res.stderr)

    def test_unrouted_knowledge_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_harness_fixture(root)
            (root / ".agents" / "knowledge" / "orphan.md").write_text(
                "Read this when orphaned.\n", encoding="utf-8"
            )
            res = _run_just("check-harness", root)
            self.assertEqual(res.returncode, 1)
            self.assertIn("knowledge-unrouted", res.stderr)

    def test_missing_just_recipe_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_harness_fixture(root)
            agents = root / "AGENTS.md"
            agents.write_text(agents.read_text(encoding="utf-8") + "Run `just nope`.\n", encoding="utf-8")
            res = _run_just("check-harness", root)
            self.assertEqual(res.returncode, 1)
            self.assertIn("missing-recipe", res.stderr)

    def test_readme_mirror_mismatch_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_valid_harness_fixture(root)
            (root / "README.zh.md").write_text("## 用法\n\n[EN](README.md)\n", encoding="utf-8")
            res = _run_just("check-harness", root)
            self.assertEqual(res.returncode, 1)
            self.assertIn("mirror-mismatch", res.stderr)


if __name__ == "__main__":
    unittest.main()

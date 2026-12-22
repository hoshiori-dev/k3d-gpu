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


if __name__ == "__main__":
    unittest.main()

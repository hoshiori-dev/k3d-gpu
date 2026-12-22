# Test, lint, structure, and secret-scan recipes shared by agents, hooks, and CI.

# Run the full Python unit test suite.
test:
    python3 -m unittest discover -s tests -v

# Run a single Python test module or test case (e.g. tests.test_resolve_versions).
test-one target:
    python3 -m unittest "$1" -v

# Lint shell scripts, Dockerfile, GitHub Actions workflows, and JSON configs.
lint:
    shellcheck scripts/*.sh .agents/setup_environment.sh
    hadolint Dockerfile
    actionlint
    jq empty versions.json .devcontainer/devcontainer.json .agents/environment.json

# Scan the working tree for leaked credentials.
secret-scan:
    betterleaks fs --redact .

# Enforce workflow least-privilege/SHA-pinning rules and mise.toml <-> flake.nix parity.
check-structure root=".":
    #!/usr/bin/env python3
    import json
    import re
    import sys
    from pathlib import Path

    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print("usage: just check-structure [root]", file=sys.stderr)
        sys.exit(0 if len(sys.argv) == 2 else 2)

    repo = Path(sys.argv[1])
    if not repo.is_dir():
        print(f"error: root directory not found: {repo}", file=sys.stderr)
        sys.exit(2)

    findings = []

    def add(path, line, rule, problem, fix):
        findings.append({
            "file": str(path.relative_to(repo)),
            "line": line,
            "rule": rule,
            "problem": problem,
            "fix": fix,
        })

    sha_uses_re = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?)@([0-9a-f]{40})$")
    uses_line_re = re.compile(r"^(\s*(?:-\s*)?)uses:\s*['\"]?([^'\"\s#]+)['\"]?")
    top_perm_re = re.compile(r"^permissions:\s*\{\s*\}\s*(?:#.*)?$")
    tool_line_re = re.compile(r"^([A-Za-z0-9_-]+)\s*=")

    workflows_dir = repo / ".github" / "workflows"
    if workflows_dir.is_dir():
        wf_files = sorted(list(workflows_dir.glob("*.yml")) + list(workflows_dir.glob("*.yaml")))
        for wf in wf_files:
            lines = wf.read_text(encoding="utf-8").splitlines()
            if not any(top_perm_re.match(ln) for ln in lines):
                add(
                    wf,
                    1,
                    "workflow-permissions",
                    "missing top-level `permissions: {}`",
                    "add `permissions: {}` at top level and grant minimal permissions per job",
                )
            for idx, line in enumerate(lines, start=1):
                stripped = line.lstrip()
                if stripped.startswith("#"):
                    continue
                match = uses_line_re.match(line)
                if not match:
                    continue
                target = match.group(2)
                if target.startswith("./") or target.startswith("docker://"):
                    continue
                if not sha_uses_re.match(target):
                    add(
                        wf,
                        idx,
                        "workflow-sha-pin",
                        f"unpinned action reference `{target}`",
                        "pin to a 40-character lowercase commit SHA (owner/repo@<sha> # vX.Y.Z)",
                    )
                if target.startswith("actions/checkout@"):
                    base_indent = len(line) - len(line.lstrip())
                    if line.lstrip().startswith("- "):
                        base_indent += 2
                    block = []
                    for nxt in lines[idx:]:
                        if not nxt.strip() or nxt.lstrip().startswith("#"):
                            continue
                        nxt_indent = len(nxt) - len(nxt.lstrip())
                        if nxt_indent < base_indent or (nxt_indent == base_indent and nxt.lstrip().startswith("- ")):
                            break
                        if nxt_indent <= base_indent and not nxt.lstrip().startswith("with:"):
                            break
                        block.append(nxt.strip())
                    if not any(re.match(r"^persist-credentials:\s*false\b", b) for b in block):
                        add(
                            wf,
                            idx,
                            "checkout-persist-credentials",
                            "`actions/checkout` does not set `persist-credentials: false`",
                            "add `with: { persist-credentials: false }` to the checkout step",
                        )

    mise_path = repo / "mise.toml"
    flake_path = repo / "flake.nix"
    if mise_path.is_file() and flake_path.is_file():
        mise_tools = []
        in_tools = False
        for idx, line in enumerate(mise_path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("["):
                in_tools = stripped == "[tools]"
                continue
            if not in_tools or not stripped or stripped.startswith("#"):
                continue
            m = tool_line_re.match(stripped)
            if m:
                mise_tools.append((idx, m.group(1)))

        flake_text = flake_path.read_text(encoding="utf-8")
        pkg_match = re.search(r"packages\s*=\s*with\s+pkgs;\s*\[(.*?)\];", flake_text, re.DOTALL)
        flake_pkgs = set()
        if pkg_match:
            for raw in pkg_match.group(1).splitlines():
                token = raw.split("#", 1)[0].strip()
                if token:
                    flake_pkgs.add(token)
        for idx, tool in mise_tools:
            if tool not in flake_pkgs:
                add(
                    mise_path,
                    idx,
                    "tool-parity",
                    f"tool `{tool}` in mise.toml is missing from flake.nix packages",
                    f"add `{tool}` to `devShells.default.packages` in flake.nix",
                )

    print(json.dumps({"count": len(findings), "findings": findings}))
    for item in findings:
        print(
            f"{item['file']}:{item['line']}: {item['rule']}: {item['problem']} | Fix: {item['fix']}",
            file=sys.stderr,
        )
    sys.exit(1 if findings else 0)

# Advisory harness integrity self-check (routes, budget, paths, recipes, README mirror).

# Check that AGENTS.md, knowledge docs, just recipes, and README mirrors stay aligned.
check-harness root=".":
    #!/usr/bin/env python3
    import json
    import re
    import sys
    from pathlib import Path

    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print("usage: just check-harness [root]", file=sys.stderr)
        sys.exit(0 if len(sys.argv) == 2 else 2)

    repo = Path(sys.argv[1])
    if not repo.is_dir():
        print(f"error: root directory not found: {repo}", file=sys.stderr)
        sys.exit(2)

    ENTRYPOINT = "AGENTS.md"
    ENTRYPOINT_BUDGET = 120
    KNOWLEDGE_DIR = ".agents/knowledge"
    REQUIRED_PATHS = [
        "AGENTS.md",
        ".agents/environment.json",
        ".agents/setup_environment.sh",
        ".agents/knowledge/",
        ".agents/knowledge/harness-decisions.md",
        ".agents/knowledge/environment.md",
        ".agents/knowledge/verification.md",
        ".agents/knowledge/checks.md",
        ".agents/knowledge/authority.md",
        ".agents/knowledge/threat-model.md",
        ".agents/knowledge/code-review.md",
        "mise.toml",
        "flake.nix",
        "justfile",
        "just/checks.just",
        "just/harness.just",
        "just/image.just",
        "lefthook.yml",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/workflows/ci.yml",
        ".github/workflows/build-and-push.yml",
        ".github/workflows/secret-scan.yml",
        "README.md",
        "README.zh.md",
    ]
    MIRROR_PAIRS = [("README.md", "README.zh.md")]

    findings = []

    def add(rel_file, line, rule, problem, fix):
        findings.append({
            "file": rel_file,
            "line": line,
            "rule": rule,
            "problem": problem,
            "fix": fix,
        })

    # 1. Required paths.
    for req in REQUIRED_PATHS:
        target = repo / req.rstrip("/")
        if req.endswith("/"):
            if not target.is_dir():
                add(req, 1, "required-path", f"required directory `{req}` is missing", f"create `{req}` or update REQUIRED_PATHS in just/harness.just")
        elif not target.exists():
            add(req, 1, "required-path", f"required file `{req}` is missing", f"create `{req}` or update REQUIRED_PATHS in just/harness.just")

    # 2. Entrypoint budget.
    entry_path = repo / ENTRYPOINT
    entry_text = ""
    if entry_path.is_file():
        entry_text = entry_path.read_text(encoding="utf-8")
        entry_lines = entry_text.splitlines()
        if len(entry_lines) > ENTRYPOINT_BUDGET:
            add(
                ENTRYPOINT,
                ENTRYPOINT_BUDGET + 1,
                "entrypoint-budget",
                f"{ENTRYPOINT} has {len(entry_lines)} lines (limit {ENTRYPOINT_BUDGET})",
                "move detail into an on-demand file under .agents/knowledge/ and keep a routing row",
            )

    # 3. Knowledge docs routing and line-1 contract.
    knowledge_path = repo / KNOWLEDGE_DIR
    harness_docs = []
    if entry_path.is_file():
        harness_docs.append(entry_path)
    if knowledge_path.is_dir():
        for kfile in sorted(knowledge_path.glob("*.md")):
            harness_docs.append(kfile)
            rel = str(kfile.relative_to(repo))
            first_line = (kfile.read_text(encoding="utf-8").splitlines() or [""])[0]
            if not first_line.startswith("Read this when "):
                add(
                    rel,
                    1,
                    "knowledge-first-line",
                    "first line must start with `Read this when `",
                    "add a `Read this when ...` opening line matching its AGENTS.md routing row",
                )
            if rel not in entry_text and kfile.name not in entry_text:
                add(
                    rel,
                    1,
                    "knowledge-unrouted",
                    f"`{rel}` is not referenced from {ENTRYPOINT}",
                    f"add a routing row for `{rel}` in {ENTRYPOINT} `## When To Read What`",
                )

    # 4. Collect defined just recipes from justfile + imported files.
    recipe_re = re.compile(r"^([a-zA-Z][a-zA-Z0-9_-]*)(?:\s[^:]*)?:(?!=)")
    import_re = re.compile(r"^import\s+['\"]([^'\"]+)['\"]")
    defined_recipes = set()
    just_root = repo / "justfile"
    if just_root.is_file():
        queue = [just_root]
        seen = set()
        while queue:
            jf = queue.pop(0)
            if jf in seen or not jf.is_file():
                continue
            seen.add(jf)
            for line in jf.read_text(encoding="utf-8").splitlines():
                if not line or line[0].isspace() or line.lstrip().startswith("#"):
                    continue
                im = import_re.match(line)
                if im:
                    queue.append((jf.parent / im.group(1)).resolve())
                    continue
                if line.startswith(("set ", "export ", "alias ", "mod ")):
                    continue
                rm = recipe_re.match(line)
                if rm:
                    defined_recipes.add(rm.group(1))

    # 5. Check markdown links, backticked repo paths, and `just <recipe>` mentions in harness docs.
    link_re = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
    code_span_re = re.compile(r"`([^`\n]+)`")
    fence_re = re.compile(r"^\s*(```|~~~)")
    just_mention_re = re.compile(r"^just\s+([a-zA-Z][a-zA-Z0-9_-]*)(?:\s|$)")
    bad_path_chars = re.compile(r"[\s<>{}*?$|()\[\]=,;'\"]|://")
    top_entries = {p.name for p in repo.iterdir()}

    for doc in harness_docs:
        rel_doc = str(doc.relative_to(repo))
        in_fence = False
        for idx, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), start=1):
            if fence_re.match(line):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for m in link_re.finditer(line):
                href = m.group(1)
                if href.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target_path = href.split("#", 1)[0]
                if not target_path:
                    continue
                resolved = (doc.parent / target_path).resolve()
                if not resolved.exists():
                    add(rel_doc, idx, "broken-link", f"link target `{href}` does not exist", "fix or remove the link")
            for m in code_span_re.finditer(line):
                span = m.group(1).strip()
                jm = just_mention_re.match(span)
                if jm and defined_recipes:
                    recipe = jm.group(1)
                    if recipe not in defined_recipes:
                        add(
                            rel_doc,
                            idx,
                            "missing-recipe",
                            f"referenced recipe `just {recipe}` is not defined in justfile",
                            f"add `{recipe}` to justfile/just/*.just or fix the reference",
                        )
                    continue
                if bad_path_chars.search(span):
                    continue
                if span.startswith(("/", "~", "-", ".")):
                    if not (span.startswith(".agents/") or span.startswith(".github/") or span.startswith(".devcontainer/")):
                        continue
                if "/" not in span:
                    continue
                top = span.split("/", 1)[0]
                if top not in top_entries:
                    continue
                if not (repo / span.rstrip("/")).exists():
                    add(
                        rel_doc,
                        idx,
                        "broken-path",
                        f"backticked path `{span}` does not exist",
                        f"fix or remove `{span}`",
                    )

    # 6. Mirror pair structural checks (README.md <-> README.zh.md).
    def readme_metrics(path):
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        h2_count = sum(1 for ln in lines if ln.startswith("## "))
        fence_count = sum(1 for ln in lines if fence_re.match(ln))
        table_rows = sum(1 for ln in lines if ln.startswith("|"))
        urls = []
        for m in link_re.finditer(text):
            href = m.group(1)
            if href.startswith("#") or href in ("README.md", "README.zh.md"):
                continue
            urls.append(href)
        return {
            "h2": h2_count,
            "fences": fence_count // 2,
            "table_rows": table_rows,
            "urls": sorted(urls),
        }

    for src, dst in MIRROR_PAIRS:
        src_p = repo / src
        dst_p = repo / dst
        if not (src_p.is_file() and dst_p.is_file()):
            continue
        ms = readme_metrics(src_p)
        md = readme_metrics(dst_p)
        for key in ("h2", "fences", "table_rows"):
            if ms[key] != md[key]:
                add(
                    dst,
                    1,
                    "mirror-mismatch",
                    f"{dst} {key} count ({md[key]}) differs from {src} ({ms[key]})",
                    f"align {dst} with {src} ({src} is authoritative)",
                )
        if ms["urls"] != md["urls"]:
            missing = sorted(set(ms["urls"]) - set(md["urls"]))
            extra = sorted(set(md["urls"]) - set(ms["urls"]))
            add(
                dst,
                1,
                "mirror-links",
                f"{dst} links differ from {src} (missing={missing}, extra={extra})",
                f"update links in {dst} to match {src}",
            )

    print(json.dumps({"count": len(findings), "findings": findings}))
    for item in findings:
        print(
            f"{item['file']}:{item['line']}: {item['rule']}: {item['problem']} | Fix: {item['fix']}",
            file=sys.stderr,
        )
    sys.exit(1 if findings else 0)

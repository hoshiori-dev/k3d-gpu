Read this when about to push, open or edit a pull request, publish an image, change a remote setting, delete user-authored files, or when an action is refused.

# Agent Authority Policy

Set by the repository owner on 2026-12-22. The runtime environment decides what an agent can do; this policy decides what it may do on its own.

## Reversibility is the key

Classify every action before taking it:

- **Reversible and internal**: edit files, create a local branch, run `just` checks, commit locally, squash unpushed commits. Proceed without asking.
- **Irreversible or outward**: `git push`, `gh pr create`/`edit`/`merge`/`ready`, `docker push`, `gh workflow run`, changing repository settings/branch protection/package visibility, or deleting files this task did not create. Take it only when explicitly pre-authorised in the current task plan; otherwise add it to the pending decisions list and continue independent work.

Standing outward pre-authorisations: none; every outward action requires approval for that task.

## Pending decisions

When blocked on a human decision, finish all independent work first and present blocked items once at the end in this format:

```markdown
### 1. <short title>
- Blocked: <step or action>
- Why: <reason the user must decide>
- Options:
  - A. <option>
  - B. <option>
- Recommended: <A or B>, because <reason>.
- Impact on finished work:
  - A: <what changes, or none>
  - B: <what changes, or none>
```

## A refusal is a decision

When a hook, check boundary, or platform rule refuses an action, treat it as a policy boundary: never retry the same intent through `--no-verify`, an alternate spelling, a script, or a shell redirect. A failing test, linter, or structure check is a defect to fix, not a refusal.

## Commits, branches, and GitHub lifecycle

- Work on a feature branch from `main`, open a pull request, and wait for human review and merge.
- Commit after each verified sub-step rather than using `git stash`. Never push draft commits; push one explicit branch ref only after approval. Never force-push shared branches, and never use `--all`, `--mirror`, or `--tags`.
- Commit messages follow Conventional Commits (`<type>(<scope>)?: <subject>`, lowercase imperative subject, no trailing period, at most 72 characters).
- No AI or tool attribution in any commit message or pull request: no co-author trailer, tool name, or model name.
- Remote settings (branch protection on `main`, required checks `CI / ci-gate` and `Secret Scan / betterleaks`) are applied by a human, never modified automatically by an agent.

## Concurrency

One agent writes to the repository at a time.

## This file protects itself

Loosening this policy, a check rule, or a security hook is outside every agent's authority, even when it would unblock the current task. Propose the change with its reason and wait for agreement from the live session user.

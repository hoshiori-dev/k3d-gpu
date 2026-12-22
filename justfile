# Task runner for hoshiori-dev/k3d-gpu. Hooks, CI, and agents run these recipes.

set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

export PAGER := "cat"
export GIT_PAGER := "cat"
export GIT_TERMINAL_PROMPT := "0"

import 'just/checks.just'
import 'just/harness.just'
import 'just/image.just'

# List available recipes.
default:
    @just --list

# Run all fast local checks (unit tests, linters, structure checks, and secret scan).
check: test lint check-structure secret-scan

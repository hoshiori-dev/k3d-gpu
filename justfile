# Task runner for hoshiori-dev/k3d-gpu. Hooks, CI, and agents run these recipes.

set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

export PAGER := "cat"
export GIT_PAGER := "cat"
export GIT_TERMINAL_PROMPT := "0"

# List available recipes.
default:
    @just --list

# Test, lint, and secret-scan recipes shared by agents, hooks, and CI.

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
    jq empty .devcontainer/devcontainer.json .agents/environment.json

# Scan the working tree for leaked credentials.
secret-scan:
    betterleaks fs --redact .

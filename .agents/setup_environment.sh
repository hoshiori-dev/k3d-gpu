#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
BIN_DIR="${HOME}/.local/bin"
MISE_SHIMS_DIR="${MISE_DATA_DIR:-${HOME}/.local/share/mise}/shims"
BASHRC_FILE="${HOME}/.bashrc"

MISE_VERSION="2026.12.15"
HARNESS_MD_PLUGIN_NAME="harness-md"
HARNESS_MD_PLUGIN_URL="https://github.com/hoshiori-dev/harness.md"
HARNESS_MD_PLUGIN_COMMIT="8aec1d371806ee30b96f09831f0327d1469eff90"
PLUGINS_DIR="${HOME}/.gemini/config/plugins"

tmp_dir=""
cleanup() {
  if [[ -n "${tmp_dir}" && -d "${tmp_dir}" ]]; then
    rm -rf "${tmp_dir}"
  fi
}

fail() {
  echo "error: $*" >&2
  exit 1
}

configure_shell() {
  mkdir -p "${BIN_DIR}"
  # shellcheck disable=SC2016
  local export_line='export PATH="${HOME}/.local/share/mise/shims:${HOME}/.local/bin:${PATH}"'
  local rc_file
  for rc_file in "${BASHRC_FILE}" "${HOME}/.profile"; do
    grep -qxF "${export_line}" "${rc_file}" 2>/dev/null || printf '%s\n' "${export_line}" >> "${rc_file}"
  done
  export PATH="${MISE_SHIMS_DIR}:${BIN_DIR}:${PATH}"
}

ensure_mise() {
  if command -v mise >/dev/null 2>&1; then
    return 0
  fi

  local archive sha256
  case "$(uname -m)" in
    x86_64)
      archive="mise-v${MISE_VERSION}-linux-x64.tar.gz"
      sha256="9dc994017cf6af3c8f73cd9ab06539bc76282561259d6b34af4577e36a08eaec"
      ;;
    aarch64 | arm64)
      archive="mise-v${MISE_VERSION}-linux-arm64.tar.gz"
      sha256="325f3dc74db7a37945af0468d0a37b08af5fa30f29c81b765c53e1d4e812488b"
      ;;
    *) fail "unsupported architecture: $(uname -m)" ;;
  esac

  local url="https://github.com/jdx/mise/releases/download/v${MISE_VERSION}/${archive}"
  curl --proto '=https' --proto-redir '=https' --tlsv1.2 --fail --silent --show-error \
    --location --retry 3 --connect-timeout 30 --output "${tmp_dir}/${archive}" "${url}"

  local actual_sha256
  actual_sha256="$(sha256sum "${tmp_dir}/${archive}" | awk '{print $1}')"
  if [[ "${actual_sha256}" != "${sha256}" ]]; then
    fail "checksum mismatch for ${url}: expected ${sha256}, got ${actual_sha256}"
  fi

  tar -xzf "${tmp_dir}/${archive}" -C "${tmp_dir}" mise/bin/mise
  local staged
  staged="$(mktemp "${BIN_DIR}/.mise.XXXXXX")"
  cp "${tmp_dir}/mise/bin/mise" "${staged}"
  chmod 0755 "${staged}"
  mv -f "${staged}" "${BIN_DIR}/mise"
}

install_tools_and_hooks() {
  mise trust "${REPO_ROOT}/mise.toml"
  (cd "${REPO_ROOT}" && mise install)
  if [[ -f "${REPO_ROOT}/lefthook.yml" ]] && git -C "${REPO_ROOT}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    (cd "${REPO_ROOT}" && mise exec -- lefthook install)
  fi
}

install_antigravity_plugins() {
  if [[ "${CI:-}" == "true" || "${GITHUB_ACTIONS:-}" == "true" ]]; then
    return 0
  fi

  local plugin_dest="${PLUGINS_DIR}/${HARNESS_MD_PLUGIN_NAME}"
  if [[ -f "${plugin_dest}/plugin.json" ]]; then
    return 0
  fi

  command -v git >/dev/null 2>&1 || fail "git is required to install ${HARNESS_MD_PLUGIN_NAME} plugin"
  local clone_dir="${tmp_dir}/${HARNESS_MD_PLUGIN_NAME}"
  mkdir -p "${clone_dir}"
  git -C "${clone_dir}" init --quiet
  git -C "${clone_dir}" remote add origin "${HARNESS_MD_PLUGIN_URL}"
  git -C "${clone_dir}" fetch --depth 1 origin "${HARNESS_MD_PLUGIN_COMMIT}"
  git -C "${clone_dir}" checkout --quiet --detach FETCH_HEAD
  local actual_commit
  actual_commit="$(git -C "${clone_dir}" rev-parse HEAD)"
  if [[ "${actual_commit}" != "${HARNESS_MD_PLUGIN_COMMIT}" ]]; then
    fail "commit mismatch for ${HARNESS_MD_PLUGIN_URL}: expected ${HARNESS_MD_PLUGIN_COMMIT}, got ${actual_commit}"
  fi
  [[ -f "${clone_dir}/plugin.json" ]] || fail "${HARNESS_MD_PLUGIN_URL} does not contain plugin.json"
  rm -rf "${clone_dir}/.git"

  if command -v agy >/dev/null 2>&1; then
    agy plugin install "${clone_dir}"
    return 0
  fi

  mkdir -p "${PLUGINS_DIR}"
  rm -rf "${plugin_dest}"
  mv "${clone_dir}" "${plugin_dest}"
}

main() {
  tmp_dir="$(mktemp -d)"
  trap cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  configure_shell
  ensure_mise
  install_tools_and_hooks
  install_antigravity_plugins
}

main "$@"

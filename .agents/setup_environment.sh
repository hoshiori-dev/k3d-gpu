#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
BIN_DIR="${HOME}/.local/bin"
BASHRC_FILE="${HOME}/.bashrc"

ACTIONLINT_VERSION="1.7.12"
HADOLINT_VERSION="2.17.0"
BETTERLEAKS_VERSION="2.0.3"
LEFTHOOK_VERSION="2.3.3"

HARNESS_MD_PLUGIN_NAME="harness-md"
HARNESS_MD_PLUGIN_URL="https://github.com/hoshiori-dev/harness.md"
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
  if [[ -f "${BASHRC_FILE}" ]]; then
    sed -i '/case \$- in/,/esac/d' "${BASHRC_FILE}" 2>/dev/null || true
  fi
  # shellcheck disable=SC2016
  local export_line='export PATH="${HOME}/.local/bin:${PATH}"'
  grep -qxF "${export_line}" "${BASHRC_FILE}" 2>/dev/null || printf '%s\n' "${export_line}" >> "${BASHRC_FILE}"
  export PATH="${BIN_DIR}:${PATH}"
}

detect_arch() {
  case "$(uname -m)" in
    x86_64) echo "amd64" ;;
    aarch64 | arm64) echo "arm64" ;;
    *) fail "unsupported architecture: $(uname -m)" ;;
  esac
}

install_apt_packages() {
  local -a missing=()
  local pkg
  for pkg in shellcheck jq curl ca-certificates python3 tar gzip; do
    case "${pkg}" in
      ca-certificates)
        [[ -f /etc/ssl/certs/ca-certificates.crt ]] || missing+=("${pkg}")
        ;;
      *)
        command -v "${pkg}" >/dev/null 2>&1 || missing+=("${pkg}")
        ;;
    esac
  done

  if (( ${#missing[@]} == 0 )); then
    return 0
  fi

  local -a prefix=()
  if (( "$(id -u)" != 0 )); then
    command -v sudo >/dev/null 2>&1 || fail "sudo is required to install: ${missing[*]}"
    prefix=(sudo -n)
  fi

  "${prefix[@]}" env DEBIAN_FRONTEND=noninteractive apt-get update -qq
  "${prefix[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing[@]}"
}

fetch_and_verify() {
  local url="$1"
  local expected_sha256="$2"
  local dest="$3"

  curl --proto '=https' --proto-redir '=https' --tlsv1.2 --fail --silent --show-error \
    --location --retry 3 --connect-timeout 30 --output "${dest}" "${url}"

  local actual_sha256
  actual_sha256="$(sha256sum "${dest}" | awk '{print $1}')"
  if [[ "${actual_sha256}" != "${expected_sha256}" ]]; then
    fail "checksum mismatch for ${url}: expected ${expected_sha256}, got ${actual_sha256}"
  fi
}

install_binary() {
  local src="$1"
  local name="$2"
  local staged
  staged="$(mktemp "${BIN_DIR}/.${name}.XXXXXX")"
  cp "${src}" "${staged}"
  chmod 0755 "${staged}"
  mv -f "${staged}" "${BIN_DIR}/${name}"
}

install_actionlint() {
  local arch="$1"
  local current
  current="$(actionlint -version 2>/dev/null | head -n 1 || true)"
  if [[ "${current}" == "${ACTIONLINT_VERSION}" ]]; then
    return 0
  fi

  local archive sha256
  case "${arch}" in
    amd64)
      archive="actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz"
      sha256="8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8"
      ;;
    arm64)
      archive="actionlint_${ACTIONLINT_VERSION}_linux_arm64.tar.gz"
      sha256="325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6"
      ;;
  esac

  local url="https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}/${archive}"
  fetch_and_verify "${url}" "${sha256}" "${tmp_dir}/${archive}"
  tar -xzf "${tmp_dir}/${archive}" -C "${tmp_dir}" actionlint
  install_binary "${tmp_dir}/actionlint" actionlint
}

install_hadolint() {
  local arch="$1"
  local current
  current="$(hadolint --version 2>/dev/null || true)"
  if [[ "${current}" == *"${HADOLINT_VERSION}"* ]]; then
    return 0
  fi

  local asset sha256
  case "${arch}" in
    amd64)
      asset="hadolint-linux-x86_64"
      sha256="f6b18723466c74b16396a3d9a7018a7822592978a7246ddb6f4e2de1357706b3"
      ;;
    arm64)
      asset="hadolint-linux-arm64"
      sha256="10253e832d05a2a0abeae267260d2b046517b7e6249340f55672b6eb300f6ecf"
      ;;
  esac

  local url="https://github.com/hadolint/hadolint/releases/download/v${HADOLINT_VERSION}/${asset}"
  fetch_and_verify "${url}" "${sha256}" "${tmp_dir}/${asset}"
  install_binary "${tmp_dir}/${asset}" hadolint
}

install_betterleaks() {
  local arch="$1"
  if command -v betterleaks >/dev/null 2>&1; then
    return 0
  fi

  local archive sha256
  case "${arch}" in
    amd64)
      archive="betterleaks_${BETTERLEAKS_VERSION}_linux_x64.tar.gz"
      sha256="08300905d9c526a19712779ba05084a734ed9fdcc633da72a8ec4a708a6ba2ac"
      ;;
    arm64)
      archive="betterleaks_${BETTERLEAKS_VERSION}_linux_arm64.tar.gz"
      sha256="8790663ed57553f56aa8b750773c745fc900a5bf88055a224317fea37f096927"
      ;;
  esac

  local url="https://github.com/betterleaks/betterleaks/releases/download/v${BETTERLEAKS_VERSION}/${archive}"
  fetch_and_verify "${url}" "${sha256}" "${tmp_dir}/${archive}"
  tar -xzf "${tmp_dir}/${archive}" -C "${tmp_dir}" betterleaks
  install_binary "${tmp_dir}/betterleaks" betterleaks
}

install_lefthook() {
  local arch="$1"
  if command -v lefthook >/dev/null 2>&1; then
    return 0
  fi

  local asset sha256
  case "${arch}" in
    amd64)
      asset="lefthook_${LEFTHOOK_VERSION}_Linux_x86_64.gz"
      sha256="bea48e8c288466c8cd8a4dfbda120ccbab011c69d1b567f799f9f439f1df62f8"
      ;;
    arm64)
      asset="lefthook_${LEFTHOOK_VERSION}_Linux_arm64.gz"
      sha256="d36fc356dc23507eff3f414906fa14a6a2c4a5a869ca2db971fcdf6d40150a20"
      ;;
  esac

  local url="https://github.com/evilmartians/lefthook/releases/download/v${LEFTHOOK_VERSION}/${asset}"
  fetch_and_verify "${url}" "${sha256}" "${tmp_dir}/${asset}"
  gzip -dc "${tmp_dir}/${asset}" > "${tmp_dir}/lefthook"
  install_binary "${tmp_dir}/lefthook" lefthook
}

install_git_hooks() {
  if [[ -f "${REPO_ROOT}/lefthook.yml" ]] && git -C "${REPO_ROOT}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    (cd "${REPO_ROOT}" && lefthook install)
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

  if command -v agy >/dev/null 2>&1; then
    agy plugin install "${HARNESS_MD_PLUGIN_URL}"
    return 0
  fi

  command -v git >/dev/null 2>&1 || fail "git is required to install ${HARNESS_MD_PLUGIN_NAME} plugin"
  local clone_dir="${tmp_dir}/${HARNESS_MD_PLUGIN_NAME}"
  git clone --depth 1 "${HARNESS_MD_PLUGIN_URL}" "${clone_dir}"
  [[ -f "${clone_dir}/plugin.json" ]] || fail "${HARNESS_MD_PLUGIN_URL} does not contain plugin.json"
  rm -rf "${clone_dir}/.git"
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
  local arch
  arch="$(detect_arch)"

  install_apt_packages
  install_actionlint "${arch}"
  install_hadolint "${arch}"
  install_betterleaks "${arch}"
  install_lefthook "${arch}"
  install_git_hooks
  install_antigravity_plugins
}

main "$@"

#!/usr/bin/env bash
# Idempotent WSL2 Miniforge/conda environment setup for Reactor Sim v2.
# Pins come from docs/ENVIRONMENT_LOCK.md and physics/conda-lock-linux-64.txt.
# Does not invent package versions, download URLs, or checksums.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
LOCK_FILE="${REPO_ROOT}/docs/ENVIRONMENT_LOCK.md"
CONDA_LOCK="${REPO_ROOT}/physics/conda-lock-linux-64.txt"
ENV_NAME="reactor_sim_v2"
MINIFORGE_PREFIX="${HOME}/miniforge3"
DRY_RUN=0
LOG_FILE="${REACTOR_SIM_V2_BOOTSTRAP_LOG:-${HOME}/reactor_sim_v2_bootstrap.log}"

usage() {
  cat <<'EOF'
Usage: setup_wsl_env.sh [--dry-run] [--repo-root PATH] [--miniforge-prefix PATH]

Create or verify the isolated reactor_sim_v2 conda environment using the
committed conda lockfile. Fail closed if required pins cannot be read.
EOF
}

log() {
  local line
  line="$(date -u +"%Y-%m-%dT%H:%M:%SZ") $*"
  printf '%s\n' "${line}"
  printf '%s\n' "${line}" >> "${LOG_FILE}"
}

fail() {
  log "ERROR: $*"
  exit 1
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --dry-run)
        DRY_RUN=1
        shift
        ;;
      --repo-root)
        REPO_ROOT="$2"
        LOCK_FILE="${REPO_ROOT}/docs/ENVIRONMENT_LOCK.md"
        CONDA_LOCK="${REPO_ROOT}/physics/conda-lock-linux-64.txt"
        shift 2
        ;;
      --miniforge-prefix)
        MINIFORGE_PREFIX="$2"
        shift 2
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        fail "Unknown argument: $1"
        ;;
    esac
  done
}

require_file() {
  local path="$1"
  [[ -f "${path}" ]] || fail "Required file not found: ${path}"
}

read_lock_version() {
  local tool="$1"
  local line
  line="$(grep -E "^\\| ${tool} \\|" "${LOCK_FILE}" | awk 'NR==1 {print; exit}')"
  [[ -n "${line}" ]] || fail "Could not find ${tool} in ${LOCK_FILE}"
  # Table columns: Tool | Exact Verified Version | ...
  printf '%s\n' "${line}" | awk -F'|' '{gsub(/^[[:space:]]+|[[:space:]]+$/, "", $3); print $3}'
}

read_support_version() {
  local tool="$1"
  local line
  line="$(grep -E "^\\| ${tool} \\|" "${LOCK_FILE}" | awk 'NR==1 {print; exit}')"
  [[ -n "${line}" ]] || fail "Could not find ${tool} in ${LOCK_FILE}"
  printf '%s\n' "${line}" | awk -F'|' '{gsub(/^[[:space:]]+|[[:space:]]+$/, "", $3); print $3}'
}

conda_bin() {
  if [[ -x "${MINIFORGE_PREFIX}/bin/conda" ]]; then
    printf '%s\n' "${MINIFORGE_PREFIX}/bin/conda"
    return 0
  fi
  if [[ -x "${MINIFORGE_PREFIX}/bin/mamba" ]]; then
    printf '%s\n' "${MINIFORGE_PREFIX}/bin/mamba"
    return 0
  fi
  return 1
}

ensure_miniforge() {
  if conda_bin >/dev/null; then
    log "Miniforge/conda already present at ${MINIFORGE_PREFIX}"
    return 0
  fi

  local installer="${REACTOR_SIM_V2_MINIFORGE_INSTALLER:-}"
  if [[ -z "${installer}" ]]; then
    fail "Miniforge is not installed at ${MINIFORGE_PREFIX}, and docs/ENVIRONMENT_LOCK.md does not record a Miniforge installer URL or SHA-256. Refusing to download an unpinned installer. Provide a local installer via REACTOR_SIM_V2_MINIFORGE_INSTALLER after Astra records the official URL and checksum."
  fi
  [[ -f "${installer}" ]] || fail "REACTOR_SIM_V2_MINIFORGE_INSTALLER does not exist: ${installer}"

  local expected="${REACTOR_SIM_V2_MINIFORGE_SHA256:-}"
  if [[ -z "${expected}" ]]; then
    fail "REACTOR_SIM_V2_MINIFORGE_INSTALLER is set but REACTOR_SIM_V2_MINIFORGE_SHA256 is empty. Refusing to run an installer without a recorded SHA-256."
  fi
  local actual
  actual="$(sha256sum "${installer}" | awk '{print $1}')"
  if [[ "${actual}" != "${expected}" ]]; then
    fail "Miniforge installer SHA-256 mismatch (expected ${expected}, got ${actual})"
  fi

  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "DRY-RUN: would install Miniforge from ${installer} into ${MINIFORGE_PREFIX}"
    return 0
  fi

  log "Installing Miniforge from verified local installer ${installer}"
  bash "${installer}" -b -p "${MINIFORGE_PREFIX}"
  conda_bin >/dev/null || fail "Miniforge installer completed but conda was not found at ${MINIFORGE_PREFIX}"
}

env_python() {
  printf '%s\n' "${MINIFORGE_PREFIX}/envs/${ENV_NAME}/bin/python"
}

verify_env_versions() {
  local python_bin openmc_ver coolprop_ver python_ver
  local expect_openmc expect_coolprop expect_python
  python_bin="$(env_python)"
  [[ -x "${python_bin}" ]] || fail "Environment Python not found: ${python_bin}"

  expect_openmc="$(read_lock_version "OpenMC")"
  expect_coolprop="$(read_lock_version "CoolProp")"
  expect_python="$(read_lock_version "Python")"
  expect_openmc="${expect_openmc%% *}"
  expect_coolprop="${expect_coolprop%% *}"
  expect_python="${expect_python%% *}"

  openmc_ver="$("${python_bin}" -c 'import openmc; print(openmc.__version__)')"
  coolprop_ver="$("${python_bin}" -c 'import CoolProp; print(CoolProp.__version__)')"
  python_ver="$("${python_bin}" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))')"

  [[ "${openmc_ver}" == "${expect_openmc}" ]] || fail "OpenMC version ${openmc_ver} does not match lock ${expect_openmc}"
  [[ "${coolprop_ver}" == "${expect_coolprop}" ]] || fail "CoolProp version ${coolprop_ver} does not match lock ${expect_coolprop}"
  [[ "${python_ver}" == "${expect_python}" ]] || fail "Python version ${python_ver} does not match lock ${expect_python}"
  log "Verified OpenMC ${openmc_ver}, CoolProp ${coolprop_ver}, Python ${python_ver}"
}

create_or_verify_env() {
  local conda
  conda="$(conda_bin)" || fail "conda/mamba not available under ${MINIFORGE_PREFIX}"

  if [[ -x "$(env_python)" ]]; then
    log "Environment ${ENV_NAME} already exists; verifying pinned versions"
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "DRY-RUN: would verify existing environment ${ENV_NAME}"
      return 0
    fi
    verify_env_versions
    return 0
  fi

  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "DRY-RUN: would create ${ENV_NAME} from ${CONDA_LOCK}"
    return 0
  fi

  log "Creating isolated environment ${ENV_NAME} from ${CONDA_LOCK}"
  "${conda}" create --yes --name "${ENV_NAME}" --file "${CONDA_LOCK}"
  verify_env_versions
}

main() {
  parse_args "$@"
  mkdir -p "$(dirname "${LOG_FILE}")"
  touch "${LOG_FILE}"

  require_file "${LOCK_FILE}"
  require_file "${CONDA_LOCK}"
  grep -q "@EXPLICIT" "${CONDA_LOCK}" || fail "Conda lockfile is not an explicit pin file: ${CONDA_LOCK}"
  grep -q "openmc-0.16.0" "${CONDA_LOCK}" || fail "Conda lockfile does not pin openmc-0.16.0"
  grep -q "coolprop-8.1.0" "${CONDA_LOCK}" || fail "Conda lockfile does not pin coolprop-8.1.0"
  grep -q "python-3.13.18" "${CONDA_LOCK}" || fail "Conda lockfile does not pin python-3.13.18"

  local openmc_ver python_ver coolprop_ver mamba_ver
  openmc_ver="$(read_lock_version "OpenMC")"
  python_ver="$(read_lock_version "Python")"
  coolprop_ver="$(read_lock_version "CoolProp")"
  mamba_ver="$(read_support_version "mamba")"
  log "Lock pins: OpenMC ${openmc_ver}; Python ${python_ver}; CoolProp ${coolprop_ver}; mamba ${mamba_ver}"
  log "Environment name ${ENV_NAME}; Miniforge prefix ${MINIFORGE_PREFIX}"

  ensure_miniforge
  create_or_verify_env
  log "WSL environment setup complete"
}

main "$@"

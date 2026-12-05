#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"

# Python needs a native path when this runs from Git Bash on Windows.
ROOT_PY="$ROOT"
if command -v cygpath >/dev/null 2>&1; then
  ROOT_PY="$(cygpath -m "$ROOT")"
fi

read_app_version() {
  python - <<PY
import importlib.util
import pathlib

path = pathlib.Path(r"${ROOT_PY}") / "playpalace_version.py"
spec = importlib.util.spec_from_file_location("playpalace_version", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(module.__version__)
PY
}

maybe_append_sha() {
  local base="$1"
  if [[ "${PLAYPALACE_APPEND_SHA:-0}" == "1" ]]; then
    local sha
    sha=$(git -C "$ROOT" rev-parse --short HEAD)
    echo "${base}+g${sha}"
  else
    echo "$base"
  fi
}

get_client_version() {
  maybe_append_sha "$(read_app_version)"
}

get_server_version() {
  maybe_append_sha "$(read_app_version)"
}

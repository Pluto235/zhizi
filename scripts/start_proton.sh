#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="/home/server/zhizi"
CONDA_ENV_NAME="${CONDA_ENV_NAME:-proton_env}"
CONDA_ENV_PREFIX="${CONDA_ENV_PREFIX:-/home/server/anaconda3/envs/proton_env}"
CONDA_SH="${CONDA_SH:-/home/server/anaconda3/etc/profile.d/conda.sh}"

cd "$ROOT_DIR"
mkdir -p "$ROOT_DIR/logs"
source "$CONDA_SH"

if conda env list | awk '{print $1}' | grep -Fxq "$CONDA_ENV_NAME"; then
  conda activate "$CONDA_ENV_NAME"
else
  conda activate "$CONDA_ENV_PREFIX"
fi

export PYTHONUNBUFFERED=1
export PROTON_LOG_DIR="${PROTON_LOG_DIR:-$ROOT_DIR/logs}"

python - <<'PY'
from importlib.util import find_spec
import sys

required = ("flask", "flask_login", "psutil", "pam", "waitress")
missing = [name for name in required if find_spec(name) is None]
if missing:
    sys.stderr.write(
        "Proton startup aborted. Missing Python modules: "
        + ", ".join(missing)
        + "\nInstall them in the active conda environment before retrying.\n"
    )
    raise SystemExit(1)
PY

exec python start_proton.py

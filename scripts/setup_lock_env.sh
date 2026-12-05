#!/usr/bin/env bash
# Create .venv-lock: Python 3.10.12 with the exact package versions of requirements-lock.txt (ADR 0010, D104).
# It sits beside your everyday .venv and does not touch it. Run from anywhere: bash scripts/setup_lock_env.sh
#
# Python 3.10 comes from uv (brew install uv) if it is installed; otherwise from a python3.10 on your PATH
# (python.org installer). If importing LightGBM or XGBoost then fails with a message about libomp, run: brew install libomp
set -euo pipefail
cd "$(dirname "$0")/.."
ENV=.venv-lock
PYV=3.10.12

if command -v uv >/dev/null 2>&1; then
  uv venv --python "$PYV" "$ENV"
  install() { uv pip install --python "$ENV/bin/python" "$@"; }
else
  PY=$(command -v python3.10 || true)
  if [ -z "$PY" ]; then
    echo "Python 3.10 is needed: install uv (brew install uv) and run this again, or install Python 3.10 from python.org." >&2
    exit 1
  fi
  "$PY" -m venv "$ENV"
  "$ENV/bin/python" -m pip install --quiet --upgrade pip
  install() { "$ENV/bin/python" -m pip install "$@"; }
fi

# nvidia-nccl-cu12 is a Linux-only GPU library that XGBoost requires on Linux; no other platform has or needs it.
grep -v -i '^nvidia-' requirements-lock.txt > "$ENV/requirements-this-platform.txt"
install -r "$ENV/requirements-this-platform.txt"
install -e ".[dev,models]" --no-deps

"$ENV/bin/python" - <<'EOF'
import platform, sys
try:
    import catboost, lightgbm, mlflow, optuna, pandas, sklearn, xgboost  # noqa: F401
except Exception as e:  # LightGBM and XGBoost load OpenMP at import; macOS does not ship it
    print(f"Import failed: {type(e).__name__}: {str(e)[:300]}", file=sys.stderr)
    if platform.system() == "Darwin":
        print("On macOS this is almost always the missing OpenMP runtime: run `brew install libomp`, then check with\n"
              "  .venv-lock/bin/python -c 'import lightgbm, xgboost'", file=sys.stderr)
    sys.exit(1)
print(f"OK: Python {platform.python_version()} ({platform.machine()}), pandas {pandas.__version__}, "
      f"scikit-learn {sklearn.__version__}, LightGBM {lightgbm.__version__}, XGBoost {xgboost.__version__}, "
      f"CatBoost {catboost.__version__}, Optuna {optuna.__version__}")
EOF
echo "Activate with: source $ENV/bin/activate"

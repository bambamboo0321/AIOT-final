#!/usr/bin/env bash
# 本機開發用：載入 backend/api/.env，啟動 FastAPI（http://127.0.0.1:8000）
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] || { echo "缺少 backend/api/.env，請先複製 .env.example 並填值"; exit 1; }

PY=""
for cand in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sys; sys.exit(sys.version_info < (3, 10))"; then
    PY="$cand"; break
  fi
done
[ -n "$PY" ] || { echo "需要 Python 3.10 以上：brew install python@3.12"; exit 1; }

if [ ! -x .venv/bin/uvicorn ]; then
  rm -rf .venv
  if command -v uv >/dev/null 2>&1; then
    echo "建立 .venv（uv，$($PY --version)）…"
    uv venv -q --python "$PY" .venv
    uv pip install -q --python .venv/bin/python -r requirements.txt
  else
    echo "建立 .venv（$($PY --version)）…"
    "$PY" -m venv .venv
    .venv/bin/pip install -q -r requirements.txt
  fi
fi

set -a; . ./.env; set +a
exec .venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --reload

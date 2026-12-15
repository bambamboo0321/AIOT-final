#!/usr/bin/env bash
# 本機開發用：載入 backend/api/.env，啟動 FastAPI（http://127.0.0.1:8000）
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] || { echo "缺少 backend/api/.env，請先複製 .env.example 並填值"; exit 1; }
python3 -c "import sys; sys.exit(sys.version_info < (3, 10))" || { echo "需要 Python 3.10 以上（brew install python@3.12）"; exit 1; }
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
set -a; . ./.env; set +a
exec .venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --reload

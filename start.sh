#!/bin/bash
set -eu
cd "$(dirname "$0")"

port="${PROOFRUN_PORT:-4598}"
if ! [[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] || [ "$port" -gt 65535 ]; then
  echo "PROOFRUN_PORT에는 1~65535 범위의 포트 번호를 입력하세요." >&2
  exit 1
fi
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import fastapi, psycopg, uvicorn' 2>/dev/null; then
  echo "먼저 이 폴더에서 ./setup.sh 를 실행하세요." >&2
  exit 1
fi
.venv/bin/python - "$port" <<'PYTHON'
import socket
import sys

port = int(sys.argv[1])
with socket.socket() as probe:
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind(("127.0.0.1", port))
    except OSError:
        sys.exit(f"127.0.0.1:{port} 포트를 사용할 수 없습니다. 다른 포트로 실행하세요. 예) PROOFRUN_PORT={port + 1 if port < 65535 else 4598} ./start.sh")
PYTHON
if [ -z "${DATABASE_URL:-}" ]; then
  node pg-local.mjs start
else
  echo "DATABASE_URL로 지정한 PostgreSQL에 Proofrun 테이블을 준비합니다."
fi
exec .venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port "$port" --no-access-log

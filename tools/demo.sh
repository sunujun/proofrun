#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
port="${PROOFRUN_PORT:-4598}"
if ! [[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] || [ "$port" -gt 65535 ]; then
  echo "PROOFRUN_PORT에는 1~65535 범위의 포트 번호를 입력하세요." >&2
  exit 1
fi
mkdir -p artifacts
for mode in negative standard; do
  curl -q --noproxy '*' --max-time 68 -fsS -H 'X-Proofrun: local' -H 'Content-Type: application/json' -d "{\"scenario\":\"large\",\"mode\":\"$mode\"}" "http://127.0.0.1:$port/api/run" > "artifacts/$mode.json"
  .venv/bin/python -c "import json;d=json.load(open('artifacts/$mode.json'));print(d['id'],d['verdict'],d['advice'],d['checks'][0])"
done

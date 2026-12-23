#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/opt/node@22/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
port="${PROOFRUN_PORT:-4598}"
if ! [[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] || [ "$port" -gt 65535 ]; then
  echo "PROOFRUN_PORT에는 1~65535 범위의 포트 번호를 입력하세요." >&2
  exit 1
fi
url="http://127.0.0.1:$port"
view="/"
if [ "${1:-}" = "orca" ]; then
  view="/orca.html"
  if command -v orca >/dev/null; then
    orca open --environment local --json >/dev/null 2>&1 || echo "Orca를 시작하지 못했습니다. 기존에 연결된 폴더는 검사할 수 있습니다."
  fi
fi
proofrun_ready() {
  curl --noproxy '*' --max-time 2 -fsS "$url/api/projects" 2>/dev/null | grep -q '"watching"'
}
if proofrun_ready; then
  open "$url$view"
  exit 0
fi
if [ ! -x .venv/bin/python ] || ! command -v node >/dev/null; then
  echo '설치된 실행 환경을 찾을 수 없습니다. 터미널에서 ./setup.sh 를 먼저 실행하세요.'
  exit 1
fi
echo "Proofrun · $url/ · 이 창에서 Ctrl+C를 누르면 검증 서버가 종료됩니다."
(
 for _ in {1..100}; do
   if proofrun_ready; then open "$url$view"; exit 0; fi
   sleep 0.35
 done
 echo '서버가 응답하지 않습니다. 위의 시작 로그를 확인하세요.'
) &
exec ./start.sh

#!/bin/bash
set -eu
cd "$(dirname "$0")"

fail() {
  echo "Proofrun · $*" >&2
  exit 1
}

for program in git node npm; do
  command -v "$program" >/dev/null || fail "$program 명령을 찾을 수 없습니다. README.md의 준비 사항을 확인하세요."
done
node -e 'process.exit(Number(process.versions.node.split(".")[0]) < 22 ? 1 : 0)' || fail "Node.js 22 이상이 필요합니다."

# npm ci replaces node_modules, including binaries used by a running cluster.
if [ -z "${DATABASE_URL:-}" ] && [ -f .pg/data/postmaster.pid ] && node pg-local.mjs status >/dev/null 2>&1; then
  fail "내장 PostgreSQL이 실행 중입니다. Proofrun 서버를 종료한 다음 npm run db:stop 후 다시 설치하세요."
fi

python="${PYTHON:-python3}"
check_python() {
  "$1" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null ||
    fail "Python 3.11 이상이 필요합니다. 예) PYTHON=python3.13 ./setup.sh"
}
if [ ! -x .venv/bin/python ]; then
  check_python "$python"
  "$python" -m venv .venv || fail "가상환경을 만들 수 없습니다. Linux에서는 python3-venv 설치 여부를 확인하세요."
fi
check_python .venv/bin/python
.venv/bin/python -m pip --disable-pip-version-check install -r requirements.txt
.venv/bin/python -m pip --disable-pip-version-check check

if [ -z "${DATABASE_URL:-}" ]; then
  npm ci --include=optional --include=dev --no-fund --no-audit
  node pg-local.mjs check-install
else
  echo "DATABASE_URL을 사용하므로 내장 PostgreSQL 설치를 건너뜁니다."
fi
echo "설치 완료 · 같은 터미널에서 ./start.sh 를 실행하세요."

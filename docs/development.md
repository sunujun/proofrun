# Proofrun 개발 및 테스트

[설치와 첫 실행](../README.md#빠른-시작)을 마친 뒤 아래 명령은 모두 Proofrun 저장소 루트에서 실행합니다.

## 저장소 구조

| 파일 | 맡은 일 |
| --- | --- |
| [server.py](../server.py) · [project_api.py](../project_api.py) | FastAPI, 로컬 요청 확인, 프로젝트 및 실행 기록 API |
| [workspace.py](../workspace.py) · [snapshots.py](../snapshots.py) | 프로젝트 감지, 작업 폴더와 HEAD의 임시 사본 생성 |
| [proofnode.py](../proofnode.py) · [proofpython.py](../proofpython.py) | 테스트 실행기별 결과 수집 |
| [watch.py](../watch.py) · [stability.py](../stability.py) | 파일 변경 감시와 반복 결과 비교 |
| [perf_lab.py](../perf_lab.py) · [locale_audit.py](../locale_audit.py) · [handoff.py](../handoff.py) | 성능 비교, 번역 검사, 인계 문서 생성 |
| [web/](../web/) | 브라우저에서 직접 불러오는 JavaScript, CSS, 글꼴과 아이콘 |
| [review.py](../review.py) · [tools/fold-checks.mjs](../tools/fold-checks.mjs) | Fold 검증과 저장된 성능 표본 집계 |
| [orca_cli.py](../orca_cli.py) · [orca_bridge.py](../orca_bridge.py) · [orca_new.py](../orca_new.py) · [orca_deps.py](../orca_deps.py) | 로컬 워크트리 조회, 생성, 의존성 준비와 CLI |
| [flow.py](../flow.py) · [flow_cli.py](../flow_cli.py) · [flow_retro.py](../flow_retro.py) | 작업 배정, 변경 파일 중복, 검증과 승인, 브랜치별 실패 추적 |
| [lab.py](../lab.py) · [lab_cli.py](../lab_cli.py) · [lab_engine.py](../lab_engine.py) · [lab_worker.py](../lab_worker.py) | 실제 실행 불러오기, 평가 기록, 분류 지표와 선택형 MLX 추론 |
| [orca_api.py](../orca_api.py) · [orca_merge.py](../orca_merge.py) | 연결과 검사 기록 테이블 생성, 임시 통합과 누락 검사 |

## DB 선택

기본 설정은 저장소의 `.pg/`에 PostgreSQL 데이터와 접속 정보를 만들고 전용 Unix 소켓으로 연결합니다. 내장 DB의 설치와 실행에는 관리자 권한이 필요하지 않습니다. DB가 켜져 있을 때 `npm ci`를 다시 실행하면 사용 중인 바이너리가 교체되므로 먼저 서버와 DB를 종료하세요.

별도 PostgreSQL을 사용하려면 **Proofrun만 사용하는 빈 데이터베이스**를 만들고 해당 접속 문자열을 `DATABASE_URL` 환경 변수에 설정하세요. 설치와 시작, 테스트에 같은 환경 변수를 적용합니다. 시작 시 [검증 테이블](../projects.sql), [Fold 테이블](../schema.sql), [모델 평가 테이블](../lab.sql), [작업 테이블](../flow.sql)을 생성합니다. 기존 앱이나 운영 DB를 지정하지 마세요. 이 모드는 `./setup.sh`가 npm 설치를 건너뛰므로 아래 브라우저 테스트 전에는 `npm ci --include=dev`도 실행해야 합니다.

기존 설치에서는 서버를 다시 시작하면 DB가 갱신됩니다. 실행 목록을 열 때 대형 JSON 전체를 매번 읽지 않도록 PostgreSQL이 기존 실행에서 요약 열을 한 번 계산합니다. 기록이 많을수록 첫 시작은 더 걸릴 수 있습니다.

## Python 테스트

DB에 임시 프로젝트와 검증 기록을 생성합니다. 별도 복제본과 전용 테스트 DB를 권장합니다. 내장 DB가 꺼져 있다면 `npm run db:start`로 시작하세요. HTTP 서버는 없어도 됩니다.

```bash
.venv/bin/python -m pytest -q tests
```

## 브라우저 테스트

처음 한 번 Chromium을 설치합니다. 아래 검사는 임시 서버와 테스트 데이터를 사용하므로 개발자의 프로젝트 등록이나 기존 실행 기록이 필요 없습니다. 스크린샷은 `artifacts/`에 기록됩니다.

```bash
npx playwright install chromium
node tools/test-ui.mjs
node tests/lab-ui.mjs
```

### Orca 병렬 검증

[실습](orca.md#통합할-때만-실패하는-예제)에서 통합 실패와 통과를 한 번씩 기록한 후 연결 해제 전에 아래 명령을 실행하세요. 같은 서버와 포트를 사용해야 합니다. 브라우저 테스트는 기존 기록을 읽으며 작업을 새로 실행하지 않습니다.

```bash
node tests/orca-ui.mjs
```

서버나 Orca 앱을 띄우지 않고 API를 검사하려면 위에서 준비한 테스트 DB를 사용하세요. 다음 검사는 임시 Git 워크트리를 만들고, 개별 통과와 통합 실패, 수정 후 통과까지 확인합니다.

```bash
.venv/bin/python -m pytest -q tests/test_orca_api.py::test_full_path_and_offline_history
```

## 실제 서버 연동

테스트용 복제본에서 `./start.sh`를 실행한 뒤 두 번째 터미널에서 아래 명령을 실행하세요. 서버 포트를 바꿨다면 양쪽에 같은 `PROOFRUN_PORT`를 설정합니다. 자동 검사와 실행기 테스트는 임시 프로젝트를 등록했다가 제거합니다. 실행기 테스트는 임시 폴더에 Vitest와 Jest를 내려받습니다.

```bash
.venv/bin/python tools/smoke_watch.py
.venv/bin/python tools/smoke_engines.py
```

[Fold 데모](../FOLD-DEMO.md)까지 준비했으면 다음을 실행할 수 있습니다. `workflow.mjs`는 대상 서버에 실제 검증 기록을 남깁니다. `fold-ui.mjs`는 읽기 전용이며 Fold를 설치하기 전의 안내 화면도 검사할 수 있습니다.

```bash
export PROOFRUN_URL="http://127.0.0.1:${PROOFRUN_PORT:-4598}"
node tools/workflow.mjs
node tools/fold-ui.mjs
```

[README](../README.md) · [결과 해석](usage.md) · [로컬 모델 설정](../advisor/README.md)

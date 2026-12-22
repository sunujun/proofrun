# Proofrun

**커밋하기 전에, 통과하던 테스트가 깨졌거나 사라졌는지 확인하세요.**

Proofrun은 최근 커밋과 작업 폴더를 각각 임시 디렉터리에서 테스트하는 로컬 개발 도구입니다. 비교 기준을 한 번 저장해 두면 어떤 테스트가 새로 실패했는지, 아예 실행 목록에서 빠졌는지, 수정 후 다시 통과했는지 볼 수 있습니다. 웹 화면과 CLI는 같은 실행 기록을 사용합니다.

[빠른 시작](#빠른-시작) · [내 프로젝트 연결](#내-프로젝트-연결) · [명령 모음](#명령-모음) · [Fold 데모](FOLD-DEMO.md) · [개발 및 테스트](docs/development.md)

![주문 금액 계산에서 수량을 빼먹어 기준 대비 테스트 한 건이 실패한 Proofrun 화면](docs/order-service.png)

위 화면은 아래 주문 예제에서 수량을 곱하는 부분을 지웠을 때의 실제 결과입니다. 실패한 테스트를 누르면 파일과 오류 종류를 볼 수 있습니다.

## 빠른 시작

Git, Node.js 22 이상과 npm, Python 3.11 이상이 필요합니다. macOS Apple Silicon에서 확인했습니다. 내장 PostgreSQL 패키지는 macOS와 Linux의 arm64·x64용을 포함합니다. 일반 사용자 계정으로 실행하세요.

기본 설치에 **API 키, AI 구독, 별도의 PostgreSQL 서버, Fold 저장소가 필요하지 않습니다.** 처음 설치할 때는 인터넷 연결이 필요합니다.

### 1. 서버 시작

새 터미널에서 실행하세요. `unset DATABASE_URL`은 이 셸에서만 기존 DB 설정을 해제해 Proofrun 전용 로컬 DB를 사용하게 합니다.

```bash
git clone https://github.com/sunujun/proofrun.git
cd proofrun
unset DATABASE_URL
./setup.sh
./start.sh
```

서버가 시작되면 [http://127.0.0.1:4598](http://127.0.0.1:4598/)을 여세요. 터미널은 그대로 둡니다. 처음에는 프로젝트 목록이 비어 있습니다.

### 2. 예제 실행

처음에 `git clone`을 실행한 위치에서 **두 번째 터미널**을 열고 아래 명령을 실행하세요. 예제에는 별도로 설치할 패키지가 없습니다.

```bash
cd proofrun
./proofrun add examples/order-service --name "주문 서비스"
./proofrun run examples/order-service --head
```

```text
#1  PASS  unittest  HEAD   통과 3/3  실패 0  건너뜀 0  …
```

이제 브라우저를 새로고침하면 **주문 서비스**가 보입니다. 다음 명령은 방금 통과한 실행을 비교 기준으로 저장합니다. 실행 번호가 `#1`과 다르면 `--id` 뒤에 실제 번호를 넣으세요.

```bash
./proofrun baseline examples/order-service --id 1
```

### 3. 실패를 재현하고 복구하기

[orders.py](examples/order-service/orders.py)의 마지막 줄에서 `price * count`를 `price`로 바꾸고 저장하세요. 수량이 여러 개인 상품의 금액이 잘못 계산됩니다.

```bash
./proofrun run examples/order-service
```

`BLOCK`과 `통과 2/3`이 나오면 예상한 결과입니다. 웹에서 **비교 및 분석**을 열면 `BasketTest.test_counts_items`가 통과에서 실패로 바뀐 것을 확인할 수 있습니다.

마지막 줄을 `return sum(price * count for price, count in items)`로 되돌린 뒤 세 번 반복해 보세요.

```bash
./proofrun run examples/order-service --repeat 3
./proofrun draft examples/order-service --kind agent
```

세 번 모두 성공하면 `통과 3/3`과 `결과가 달라진 검사 0건`이 나옵니다. 두 번째 명령은 같은 결과로 코딩 에이전트에 전달할 Markdown 초안을 출력합니다. 외부 서비스에 전송하지 않습니다.

### 종료와 재시작

서버 터미널에서 `Ctrl+C`를 누르세요. 내장 DB까지 중지하려면 같은 폴더에서 `npm run db:stop`을 실행합니다. 다음에는 `./start.sh`만 실행하면 됩니다. Mac에서는 설치 후 [Proofrun.command](Proofrun.command)를 더블클릭해도 됩니다.

## 내 프로젝트 연결

**직접 관리하거나 신뢰하는 코드만 등록하세요.** 테스트와 설정 파일은 현재 사용자 권한으로 실행됩니다.

1. 대상 프로젝트에 평소 사용하는 의존성을 설치하고, 해당 폴더에서 `pwd`로 절대 경로를 확인합니다.
2. 왼쪽 **프로젝트** 옆 **＋**를 누르고 경로를 입력한 뒤 **감지**를 선택합니다. 실행기를 확인하고 신뢰 여부에 체크한 뒤 **저장**합니다.
3. **최근 커밋 → 검증 실행 → 기준으로 지정**을 선택합니다. Git 이력이 없는 폴더에서는 첫 **작업 폴더** 결과를 기준으로 쓸 수 있습니다.
4. 코드를 수정하고 **작업 폴더 → 검증 실행**을 선택합니다. 기준을 바꾸기 전까지 새 실행은 같은 기준과 비교됩니다.

| 프로젝트 | 실행기 | 준비할 것 |
| --- | --- | --- |
| JavaScript · TypeScript | Vitest, Jest | 해당 패키지 폴더의 `node_modules`에 실행기를 설치합니다. |
| Node.js | `node:test` | Node.js에 내장된 테스트를 사용합니다. |
| Python | pytest, unittest | 프로젝트의 `.venv` 또는 `venv`에 의존성을 설치합니다. 사용할 수 있는 가상환경이 없으면 Proofrun의 Python을 사용합니다. |

모노레포는 실행기와 의존성이 있는 패키지 폴더를 등록하세요. React Native에서는 Jest 테스트를 실행할 수 있습니다. 네이티브 빌드나 기기 조작은 별도로 진행해야 합니다.

## 명령 모음

다른 디렉터리에서도 `proofrun`을 쓰려면 **Proofrun 저장소 루트에서** 다음 명령을 한 번 실행하세요. 현재 터미널에만 적용됩니다.

```bash
export PATH="$PWD:$PATH"
```

이후 대상 프로젝트 폴더로 이동해 필요한 명령만 실행하세요. `.` 대신 등록한 경로, 프로젝트 ID 또는 이름을 쓸 수 있습니다. `add`는 해당 경로의 코드를 신뢰한다는 의미입니다.

| 작업 | 명령 |
| --- | --- |
| 프로젝트 등록 · 목록 | `proofrun add .` · `proofrun list` |
| 실행기 직접 선택 | `proofrun add . --engine vitest` |
| 최근 커밋 · 작업 폴더 | `proofrun run . --head` · `proofrun run .` |
| 기록 보기 · 특정 결과 출력 | `proofrun history .` · `proofrun show . --id 1 --json` |
| 비교 기준 선택 · 해제 | `proofrun baseline . --id 1` · `proofrun baseline . --id 0` |
| 같은 코드로 2~5회 반복 | `proofrun run . --repeat 3` |
| 저장 시 자동 검사 시작 · 중지 | `proofrun watch . on` · `proofrun watch . off` |
| PR 초안 · AI 작업 요청서 | `proofrun draft . --kind pr` · `proofrun draft . --kind agent` |

`run`의 판정별 종료 코드는 통과 `0`, 실패 `1`, 검토 필요 `2`, 실행 오류 `3`입니다. 등록이나 서버 연결에 실패해도 명령이 비정상 종료됩니다. 자동화에서는 `--json`으로 결과의 `verdict`도 확인하세요.

### 서버 없이 쓸 수 있는 도구

설치를 마친 뒤 Proofrun 폴더에서 실행하세요.

```bash
./proofrun perf examples/performance/fcp.csv
./proofrun locale examples/order-service locales/ko.json locales/en.json
```

- **성능 비교**는 직접 수집한 CSV·JSON에서 중앙값, 평균, P95를 계산합니다. 포함된 과거 표본의 중앙값은 208ms에서 88ms로 줄었습니다. [측정 자료 형식과 해석](docs/usage.md)
- **번역 검사**는 JSON, Android `strings.xml`, iOS `.strings`를 지원합니다. 예제는 키 누락, 추가, 빈 값, 변수 불일치가 한 건씩 있어 종료 코드 `1`이 정상입니다.

## 데이터와 AI 사용

- 기본 검증과 인계 문서 작성에 외부 AI API를 호출하지 않습니다. [선택형 로컬 모델](advisor/README.md)은 설치한 컴퓨터에서 다음 점검 항목을 추천합니다. 모델이 없으면 규칙으로 처리합니다.
- 기본 서버는 `127.0.0.1`에서만 요청을 받습니다. 프로젝트 경로, 테스트명, 파일명과 오류 요약 등은 기본적으로 `.pg/`의 PostgreSQL에 저장합니다. **설정 → 등록 해제**는 해당 프로젝트의 기록과 통계도 함께 삭제합니다. 원본 프로젝트 파일은 유지합니다.
- 임시 사본은 보안 격리 환경이 아닙니다. 프로젝트 테스트가 파일이나 네트워크에 접근하거나 유료 API를 직접 호출할 수 있습니다. 출처를 모르는 코드를 실행하지 마세요.
- 인계 문서는 기본적으로 경로, 테스트명, 오류 원문을 제외합니다. `--include-names`로 이름을 포함할 때는 공유 전에 내용을 확인하세요.

## 문제가 생겼을 때

| 증상 | 확인할 내용 |
| --- | --- |
| Python 버전 오류 | 설치된 버전에 맞춰 `PYTHON=python3.13 ./setup.sh`를 실행하세요. Linux에서는 `python3-venv`도 확인하세요. |
| 4598 포트 사용 중 | 서버와 CLI **양쪽 터미널에서** `export PROOFRUN_PORT=4599`를 실행한 뒤 서버를 시작하세요. 브라우저도 [4599](http://127.0.0.1:4599/)로 엽니다. |
| 서버에 연결할 수 없음 | 첫 터미널의 `./start.sh` 실행 상태와 포트를 확인하세요. 내장 DB 상태는 `npm run db:status`로 확인합니다. |
| 내장 DB 설치 또는 시작 실패 | 일반 사용자 권한과 지원 플랫폼을 확인하세요. 소켓 경로가 너무 길면 `~/proofrun`처럼 짧은 경로를 사용하세요. [전용 DB 설정](docs/development.md)도 가능합니다. |
| 재설치가 중단됨 | 서버를 종료하고 `npm run db:stop` 후 `./setup.sh`를 실행하세요. |
| Fold 설치 안내가 보임 | 별도 저장소가 필요한 선택 기능입니다. [데모 준비 방법](FOLD-DEMO.md)을 따르세요. |

[결과 읽기와 단축키](docs/usage.md) · [개발 환경과 자체 테스트](docs/development.md) · [화면 설계](DESIGN.md)

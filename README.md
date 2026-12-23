# Proofrun

**두 에이전트가 작성한 코드는 각각 테스트를 통과했습니다. 합쳐도 통과할까요?**

Proofrun은 Git 작업 폴더를 임시로 복사해 테스트하는 로컬 개발 도구입니다. 혼자 작업할 때는 최근 커밋과 비교해 새로 실패하거나 사라진 테스트를 찾습니다. 여러 작업을 동시에 진행할 때는 [Orca](https://orca.dev/docs)에서 나눈 워크트리를 각각 검사한 뒤, 변경을 임시 폴더에 합쳐 한 번 더 실행합니다. Flow에 작업과 실패 기록을 남기고, Lab에서 규칙과 로컬 모델의 다음 점검 추천을 비교할 수 있습니다.

[설치](#빠른-시작) · [Orca 사용법](#orca로-나눈-작업-검증하기) · [Flow와 Lab 사용법](#flow-작업-관리와-lab-모델-평가) · [Fold 개발 사례](#fold에서-검증한-내용) · [Fold 실습](docs/fold-workflow.md) · [내 프로젝트 연결](#내-프로젝트-연결) · [명령 모음](#명령-모음) · [개발 및 테스트](docs/development.md)

[![Fold의 검색·입력, 목록·타임라인, 동기화 작업과 통합 Vitest 155개를 보여 주는 Proofrun 화면](docs/fold-orca.png)](docs/fold-orca.png)

[Fold](https://github.com/sunujun/fold-workspace) 개발 중 기록한 화면입니다. 왼쪽에서 검사할 작업을 고르면 오른쪽에 각 작업과 통합 결과가 나옵니다. **원본 브랜치는 병합하지 않습니다.**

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

서버가 시작되면 [http://127.0.0.1:4598](http://127.0.0.1:4598/)을 여세요. 터미널은 그대로 둡니다. 처음에는 프로젝트 목록이 비어 있습니다. 여러 워크트리를 검사하려면 아래 주문 예제를 건너뛰고 [Orca 사용법](#orca로-나눈-작업-검증하기)으로 이동하세요.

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

![주문 수량을 빼먹어 테스트 한 건이 실패한 Proofrun 화면](docs/order-service.png)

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

## Orca로 나눈 작업 검증하기

[서버를 시작한 뒤](#1-서버-시작) 두 번째 터미널에서 **Proofrun 저장소 루트**로 이동하세요. 아래 명령은 현재 터미널에서 다른 폴더로 이동해도 `proofrun`을 쓸 수 있게 합니다.

```bash
export PATH="$PWD:$PATH"
```

처음이라면 [각자 통과하고 합치면 실패하는 예제](docs/orca.md#통합할-때만-실패하는-예제)를 먼저 실행해 보세요. 일반 Git 워크트리 두 개와 Python으로 재현합니다. Orca와 코딩 에이전트는 설치하지 않아도 됩니다.

### 이미 작업 중인 폴더가 있다면

같은 Git 저장소에서 같은 테스트 실행기를 쓰는 **워크트리 2~6개**를 연결합니다. 아래는 Vitest 예시입니다. 경로는 실제 워크트리로 바꾸고, 각 폴더에 의존성을 먼저 설치하세요. 모노레포는 같은 상대 경로의 패키지 폴더를 고릅니다.

```bash
proofrun orca connect ../search ../timeline --engine vitest
proofrun orca list
proofrun orca check ../search ../timeline
```

경로 대신 목록에 표시된 작업 ID도 사용할 수 있습니다. 연결한 작업 폴더에서 `proofrun orca check`만 실행하면 해당 그룹의 모든 작업을 검사합니다. 자동화에는 `proofrun orca check --json`을 사용하세요.

### Orca에서 새 작업을 만들려면

[Orca](https://orca.dev/docs)에 대상 Git 저장소를 추가하고 `orca --version`으로 CLI를 확인하세요. **대상 저장소의 깨끗한 로컬 main**에서 실행합니다. 아래는 `npm ci`가 끝난 단일 npm 프로젝트에서 설치된 Vitest를 재사용하는 예시입니다.

```bash
proofrun orca new search --engine vitest --copy-deps
proofrun orca new timeline --engine vitest --copy-deps
proofrun orca list
```

`feat/search`와 `feat/timeline` 브랜치가 생기고 각 워크트리가 Proofrun에 연결됩니다. 각 작업에서 코드를 수정한 뒤 기준 폴더에서 `proofrun orca check`를 실행하세요. 다른 기준 브랜치는 `--base dev`처럼 지정합니다.

- **에이전트 실행**은 선택 사항입니다. `new`에 `--agent codex` 또는 `--agent claude`를 붙이면 해당 터미널을 엽니다. 지시는 직접 입력합니다. 기존 폴더를 연결할 때 쓰는 `connect --agent Codex`는 담당자 표시만 바꿉니다.
- **의존성 복사**는 두 폴더의 npm 설정과 잠금 파일이 일치할 때만 가능합니다. 기존 작업에 Vitest가 없다면 해당 폴더에서 `proofrun orca prepare .`을 실행하거나 직접 설치하세요. [복사 조건과 복구 방법](docs/orca.md#fold처럼-npm과-vitest를-쓸-때)
- **비용과 권한**을 확인하세요. 작업 조회와 통합 테스트에 Proofrun이 외부 모델 API를 호출하지 않습니다. 별도로 실행한 에이전트나 프로젝트 테스트는 각자 설정한 계정과 서비스를 사용할 수 있습니다. 테스트는 현재 사용자 권한으로 실행되므로 신뢰하는 코드만 연결하고 테스트용 DB와 포트를 분리하세요.

### 결과를 확인하는 방법

왼쪽 메뉴의 [Orca · 병렬 검증](http://127.0.0.1:4598/orca.html)에서 **새로고침 → 저장소 선택 → 작업 선택 → 통합 검증 실행** 순서로 진행합니다. **검증 상세**에서는 실패한 테스트와 작업별 변경 파일을, **최근 실행**에서는 이전 조합과 결과를 확인합니다. macOS에서는 설치 후 [Proofrun-Orca.command](Proofrun-Orca.command)를 실행해도 됩니다.

| 결과 | 다음에 확인할 내용 | CLI 종료 코드 |
| --- | --- | --- |
| 개별·통합 모두 통과 | 변경에 맞는 빌드와 브라우저 테스트를 진행합니다. | `0` |
| 실패·건너뜀·누락 | 실패 항목과 개별 실행에만 있던 테스트를 살핍니다. **에이전트용 요청서 복사**로 재현 정보를 가져올 수 있습니다. | `1` |
| 병합 충돌 또는 잘못된 인수 | 겹친 파일과 선택한 워크트리를 확인합니다. | `2` |
| 실행 오류 | 서버, 의존성, 검사 도중 소스가 바뀌었는지 확인합니다. | `3` |

개별 검사는 최대 3개씩 병렬로 실행합니다. 통합 검사는 첫 번째 작업의 의존성을 사용합니다. 모든 작업에서 똑같이 삭제된 테스트는 개별 결과끼리 비교해도 찾을 수 없으므로 [기준 실행](#내-프로젝트-연결)과 비교하세요. [전체 사용법과 연결 해제](docs/orca.md)

## Flow 작업 관리와 Lab 모델 평가

**Flow**에 작업을 등록하면 어떤 파일을 바꾸고 무엇을 검증했는지 추적할 수 있습니다. **Orca**에서 다른 작업과 합쳤을 때도 통과하는지 확인한 다음, **Lab**에서 검사 결과를 보고 다음에 무엇을 점검하라고 추천하는지 비교합니다. 세 기능은 하나의 로컬 서버와 DB를 사용합니다.

### 1. 작업을 나누고 검사하기

[앞 단계](#이미-작업-중인-폴더가-있다면)에서 연결한 `../search`와 `../timeline`을 예로 들겠습니다. Orca에 연결하면 프로젝트에도 등록됩니다. 터미널을 새로 열었다면 Proofrun 폴더에서 `export PATH="$PWD:$PATH"`를 먼저 실행하세요.

```bash
proofrun flow add ../search '검색창을 열어도 작성 중인 내용 유지' --role Codex
proofrun flow add ../timeline '필터를 바꾸면 첫 행 표시' --role Codex
proofrun flow list
```

작업을 등록할 때와 검사를 시작할 때 Git 변경 파일을 읽습니다. 개발 전이라면 `--file src/search.ts`처럼 예상 경로를 직접 지정할 수 있습니다. [에이전트 작업](http://127.0.0.1:4598/lab.html#tasks)에서 같은 파일을 맡은 작업을 먼저 확인하세요. `--role`은 담당자 표시용입니다.

아래 숫자는 예시입니다. **작업 번호**는 방금 등록한 각 작업의 `id`로 바꿉니다.

```bash
proofrun flow check 1
proofrun flow check 2
proofrun orca check ../search ../timeline
proofrun flow retro ../search --days 7
```

개별 검사를 통과하면 **승인 대기**로 바뀝니다. [Orca 병렬 검증](http://127.0.0.1:4598/orca.html)에서 통합 결과를 확인하고 해당 워크트리의 **작업 보기**로 돌아가세요. 작업 승인 여부는 로컬에만 기록됩니다. 병합과 배포는 직접 진행합니다. [변경 감지, 승인 조건과 회고](docs/flow.md)

### 2. 저장된 검사로 추천 비교하기

실패한 검사가 있다면 원인부터 확인하고, 모두 통과했다면 결과를 재확인한다는 기준을 세웠습니다. 아래 명령은 Fold에서 확인한 세 기록을 기본 설정으로 비교합니다. **실행 번호와 통합 ID는 내 기록의 값으로 바꿔야 합니다.** 한 종류만 지정해도 됩니다.

```bash
proofrun lab --run 5=correctness --run 6=confirm --orca 8eb0b44562e019f0=confirm
```

| 입력 | 어디에서 확인하나요? |
| --- | --- |
| `--run` | `flow check` 결과의 **run** 또는 프로젝트 검증 화면의 실행 번호. 한 작업을 다시 검사할 때마다 새 번호가 생깁니다. |
| `--orca` | `orca check` 첫 줄의 16자리 검증 ID. 개별 작업과 구분해 **임시 통합본**의 결과만 가져옵니다. |
| `=correctness` · `=confirm` | 개발자가 먼저 정한 기대 결과입니다. 각각 기능 오류 점검과 결과 재확인을 뜻합니다. |

기본값은 규칙과 최근접 중심 분류기입니다. [로컬 Qwen3](advisor/README.md)를 준비했다면 명령 끝에 `--model rules --model centroid --model qwen --model qwen2`를 붙이세요. 출력된 평가 링크에서 추천 근거를 확인하고 원래 검사로 돌아갈 수 있습니다. 검사를 다시 실행하거나 승인 상태를 바꾸지 않습니다.

아직 기록이 없다면 [두 워크트리 실습](docs/orca.md#통합할-때만-실패하는-예제)을 따라 하거나 [검증실](http://127.0.0.1:4598/lab.html#eval)의 **평가 실행 → 빠른 평가**에서 합성 예제 12건으로 시작하세요. 개인 예제를 등록하면 함께 평가합니다. [평가 방법과 결과 해석](docs/lab.md)

## Fold에서 검증한 내용

실시간 협업 보드 [Fold](https://github.com/sunujun/fold-workspace)에서 창 두 개를 열고 한쪽에서 작업 제목을 바꿨습니다. 다른 창에는 ‘실시간 동기화’가 표시되는데 제목은 그대로였습니다. 변경 알림은 도착했지만 보드를 다시 읽는 요청이 실패했습니다.

### 작업 분담과 통합 검사

[같은 커밋](https://github.com/sunujun/fold-workspace/tree/c9a4620)에서 Orca 워크트리 세 개를 만들었습니다. 두 Codex 세션에 검색과 목록 개선을 나눠 맡겼고, 주 세션에서는 동기화 오류를 재현하고 브라우저에서 복구 동작을 확인했습니다.

| 워크트리 | 확인한 동작 | 변경 파일 | Vitest 통과 |
| --- | --- | ---: | ---: |
| `fold-input` | 새 프로젝트 작성 중 검색 단축키를 눌러도 입력한 내용과 커서 위치가 유지됩니다. | 2개 | 145개 |
| `fold-board` | 필터를 바꾸면 첫 행으로 돌아가고, 동료가 행을 추가하면 읽던 위치를 유지합니다. | 3개 | 143개 |
| `fold-sync` | 보드 조회 실패를 알리고 다시 시도하면 최신 제목을 표시합니다. | 5개 | 141개 |
| **임시 통합** | **세 작업의 변경을 함께 적용하고 개별 검사에서 실행한 테스트가 빠졌는지도 확인했습니다.** | **10개** | **155개** |

<details>
<summary>Fold에서 사용한 세 작업을 CLI로 연결하는 방법</summary>

아래는 기존 작업 폴더를 연결하는 예시입니다. 각 워크트리에 Vitest를 설치하고, 첫 줄의 경로를 세 작업 폴더가 있는 실제 상위 경로로 바꾸세요. 새로 받은 Fold 저장소에는 이 작업 폴더들이 없습니다. 처음이라면 [작은 실습](docs/orca.md#통합할-때만-실패하는-예제)부터 진행하세요.

```bash
trees="/path/to/worktrees"
proofrun orca connect "$trees/fold-input" --engine vitest --agent 'Codex · 검색·입력'
proofrun orca connect "$trees/fold-board" --engine vitest --agent 'Codex · 목록·타임라인'
proofrun orca connect "$trees/fold-sync" --engine vitest --agent 'Codex · 동기화'
proofrun orca check "$trees/fold-input" "$trees/fold-board" "$trees/fold-sync"
```

</details>

각 워크트리에서 공통 테스트도 실행하므로 통과 건수를 더하지 않습니다. 위 화면의 **3.76초**는 임시 통합본의 Vitest 실행 시간입니다. 같은 시점에 Playwright로 Chromium 테스트 23개를 별도로 실행했습니다.

### Flow에서 실패를 재현하고 Lab에서 추천을 확인한 과정

테스트에 통과한 화면만 보면 수정 전 문제가 무엇이었는지 알기 어렵습니다. 그래서 먼저 실제 Orca 워크트리 세 개를 Flow에 등록해 개별 검증과 임시 통합 **155개 통과**를 다시 확인했습니다. 이어서 Fold의 같은 기준 커밋을 별도 폴더에 복제해 동기화 테스트부터 적용했습니다.

노트북이 절전 모드에서 깨어날 때처럼 창이 다시 활성화되는 순간 네트워크까지 복구되면 어떻게 될까요? 두 이벤트를 연달아 보내고, 첫 응답을 기다리는 동안 보드 조회가 한 번만 발생하는지 확인하는 테스트를 하나 더 작성했습니다.

| Flow 실행 | 확인한 변경 | 통과 | 실패 |
| --- | --- | ---: | ---: |
| #4 | 수정 전 코드에 기존 동기화 테스트 4개 추가 | 137 | 4 |
| #5 | 창 활성화와 네트워크 복구가 겹치는 테스트 추가 | 137 | 5 |
| #6 | 진행 중인 조회를 공유하는 동기화 수정 적용 | 142 | 0 |

**한 작업에서 세 번 검사**한 기록입니다. Flow 회고에서 5개 모두 후속 통과로 표시됐습니다. 이어서 검색과 목록 변경도 복제본에 가져와 Orca로 합쳤습니다. 추가한 테스트까지 **156개가 통과**했습니다. [테스트 코드와 재현 순서](docs/fold-workflow.md) · [검사 기록 CSV](docs/measurements/fold-checks.csv)

[![동기화 회귀 검사 세 번을 거쳐 승인한 Flow 작업](docs/fold-flow.png)](docs/fold-flow.png)

다음으로 #5, #6과 통합 검사 결과를 Lab으로 가져왔습니다. 처음에는 JS 전송량과 첫 콘텐츠 표시 시간을 입력해야 했습니다. Vitest는 두 값을 측정하지 않으므로, 실제 검사 기록을 불러올 때는 두 값 모두 **미측정**으로 남기고 기능 검사 결과만 전달하도록 바꿨습니다.

[![실제 Fold 검사 3건의 추천과 원래 검사로 돌아가는 링크를 보여 주는 Lab 화면](docs/fold-lab.png)](docs/fold-lab.png)

규칙, 최근접 중심 분류기, Qwen3의 두 설정이 모두 세 건에서 기대한 조치를 골랐습니다. 여기서는 기능 실패 한 건과 통과 두 건만 확인했습니다. 별도로 합성 예제 100건에서 Qwen3 우선순위 설정이 97번이나 ‘재확인’을 고르는 문제를 발견해 입력 구성을 바꿨습니다. [실제 측정과 합성 평가를 구분한 기록](docs/fold-workflow.md#추천이-빗나간-이유) · [추천별 결과 CSV](docs/measurements/fold-recommendations.csv)

### 검사 도구에서 놓쳤던 부분

한 번은 [실패 분석](docs/flow.md#5-실패-패턴과-추세-확인)이 동기화 오류 네 건을 모두 일반적인 기능 실패로 분류했습니다. Vitest의 오류를 저장할 때 이미 한국어로 요약했는데, 회고에서는 영문 오류명만 찾고 있었습니다. 이제 ‘단언 실패’는 기대값과 실제 값을 먼저 비교하도록 안내합니다. 같은 네 건을 다시 읽어 안내가 바뀌었는지 확인했습니다.

워크트리를 복사한 뒤 원본이 바뀌는 경우도 재현했습니다. 사본의 통과 기록은 보존하고 현재 작업은 다시 검증하도록 했습니다. 다른 작업에서 이름을 바꾼 파일의 원래 경로도 담당 파일 중복 검사에 포함합니다. [회귀 테스트](tests/test_flow.py)

동기화 테스트 4개가 실패했을 때 Proofrun은 일부를 시간 초과로 표시했습니다. 원본 오류 메시지를 확인해 보니 일반적인 단언 실패에도 Vitest 내부 함수 `runWithTimeout`이 호출 기록에 들어 있었습니다. [판정 코드](proofnode.py)가 오류 본문만 읽도록 바꾸고, 실제 시간 초과와 일반 오류를 포함한 [메시지 6종](tests/test_proofnode.py)으로 재검증했습니다.

### 동료가 제목을 여섯 번 바꾸면 보드를 몇 번 읽어야 할까?

기존에는 알림을 받을 때마다 진행 중인 조회를 취소하고 다시 요청했습니다. 첫 응답을 끝까지 받은 뒤 최신 알림보다 버전이 낮을 때만 한 번 더 읽도록 바꿨습니다. 한 창에서 조회 응답을 420ms 늦추고 다른 창에서 약 45ms 간격으로 제목을 여섯 번 저장했습니다.

| 같은 조건에서 전후 각 1회 | 수정 전 | 수정 후 |
| --- | ---: | ---: |
| 보드 조회 요청 | 6회 | 2회 |
| 취소된 요청 | 5회 | 0회 |
| 마지막 제목이 상대 창에 표시됨 | 확인 | 확인 |

완료된 응답 본문 합계는 13,637B에서 26,479B로 늘었습니다. 이 실험으로 확인한 개선은 불필요하게 조회를 취소하고 다시 시작하는 횟수가 줄어든 것입니다. [측정 조건과 원자료](https://github.com/sunujun/fold-workspace/blob/main/docs/mobile-and-sync.md) · [동기화 회귀 테스트](https://github.com/sunujun/fold-workspace/blob/main/tests/sync.test.tsx)

**테스트 수가 다른 이유**도 기록해 두었습니다. [가상 스크롤 오류 주입 데모](FOLD-DEMO.md)는 변경 전 137개, 위 Orca 통합 검사는 155개, 이후 모바일 수정을 포함한 [Fold 공개 버전](https://github.com/sunujun/fold-workspace#테스트-실행)은 161개입니다. 각 단계에서 검사한 코드가 다릅니다. 앞서 별도 복제본에서 확인한 156개는 155개 시점에 회귀 테스트 한 건을 추가한 결과입니다.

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
| [Orca 병렬 검증](docs/orca.md) | `proofrun orca list` · `proofrun orca check` |
| [Flow 작업 확인과 검사](docs/flow.md) | `proofrun flow list` · `proofrun flow check 1` |
| 실패 이력과 회고 | `proofrun flow retro . --days 7` |
| [Lab에서 추천 비교](docs/lab.md) | `proofrun lab --run 5=correctness --run 6=confirm` |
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

### 기존 사용자를 위한 안내

이미 설치했다면 서버를 종료한 다음 저장소에서 `git pull --ff-only`와 `./start.sh`를 차례로 실행하세요. 기존 검증 기록에서 요약 열을 계산하므로 업데이트 후 첫 시작은 조금 더 걸릴 수 있습니다. 같은 DB를 사용하면 기존 프로젝트와 실행 기록이 유지됩니다. [DB 설정](docs/development.md)

**검증실**의 추천 기록, 실패 분석, 작업 카드에서 원래 실행으로 이동할 수 있습니다. 검증 결과는 한 번에 최대 160개씩 표시하고 검색과 정렬은 전체에 적용합니다. 같은 실행으로 돌아오면 검색어, 필터와 보고 있던 구간을 복원합니다.

## 데이터와 AI 사용

- 검증실의 개인 예제와 평가 당시 입력, 작업 메모, 실행 기록은 로컬 DB에 남습니다. 이름과 메모에 비밀값이나 비공개 로그를 붙여 넣지 마세요. 토큰과 비용은 직접 기록한 값만 집계합니다.
- 모델 평가는 기존 추천과 승인에 영향을 주지 않습니다. 실제 검사 기록을 평가할 때는 프로젝트 경로, 에이전트 메모, 오류 원문, 기대 결과를 모델에 전달하지 않습니다.
- 기본 검증과 인계 문서 작성에 외부 AI API를 호출하지 않습니다. [선택형 로컬 모델](advisor/README.md)은 설치한 컴퓨터에서 다음 점검 항목을 추천합니다. 모델이 없으면 규칙으로 처리합니다.
- 기본 서버는 `127.0.0.1`에서만 요청을 받습니다. 프로젝트 경로, 테스트명, 파일명과 오류 요약 등은 기본적으로 `.pg/`의 PostgreSQL에 저장합니다. **설정 → 등록 해제**는 일반 프로젝트의 기록과 통계를 삭제하고 원본 파일은 유지합니다.
- Orca 통합 기록은 별도로 저장합니다. 워크트리 연결이나 일반 프로젝트 등록을 해제해도 저장소별 최근 30건이 남습니다. **에이전트용 요청서 복사**에는 파일명과 테스트명이 포함될 수 있으니 공유 전에 확인하세요.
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

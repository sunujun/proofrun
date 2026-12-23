# Orca 작업을 합치기 전에 검증하기

서로 다른 브랜치에서 통과한 테스트가 코드를 합치면 실패할 수 있습니다. Proofrun은 Git 워크트리 2~6개의 변경을 임시 폴더에 합쳐 검사합니다. 실제 브랜치와 Git 인덱스는 그대로 둡니다.

[설치](../README.md#빠른-시작) · [실제 Fold 개발 기록](../README.md#fold에서-검증한-내용) · [새 작업 만들기](#내-프로젝트에서-시작하기) · [결과 해석](#결과-읽기)

## 통합할 때만 실패하는 예제

목표는 `EVT-17`이라는 이벤트 ID를 그대로 보존하는 것입니다. 한쪽은 ID 앞뒤 공백을 없애면서 소문자로 변환하고, 다른 쪽은 원래 대문자가 유지되는지 검사합니다. 두 변경을 합칠 때만 문제가 드러납니다.

[기본 설치](../README.md#빠른-시작)를 마치고 첫 터미널에서 `./start.sh`를 실행하세요. **두 번째 터미널에서 Proofrun 폴더로 이동**한 다음 아래 블록들을 순서대로 실행합니다. 이 예제는 Git과 Python 표준 라이브러리로 실행할 수 있습니다. Orca 설치나 모델 계정은 선택 사항입니다.

### 1. 임시 저장소와 두 작업 만들기

```bash
export PATH="$PWD:$PATH"
demo=$(mktemp -d)
git init -q -b main "$demo/events"
printf '%s\n' 'def send(value): return value' > "$demo/events/send.py"
cat > "$demo/events/test_send.py" <<'PY'
import unittest
from send import send

class SendTest(unittest.TestCase):
    def test_simple_id(self):
        self.assertEqual(send("evt-17"), "evt-17")
PY
git -C "$demo/events" add send.py test_send.py
git -C "$demo/events" -c user.name=Demo -c user.email=demo@example.invalid -c commit.gpgsign=false commit -qm "Initial event sender"
git -C "$demo/events" worktree add -q -b feat/normalize "$demo/normalize"
git -C "$demo/events" worktree add -q -b feat/receipt "$demo/receipt"
```

### 2. 따로 통과해도 합치면 실패하는지 확인하기

```bash
printf '%s\n' 'def send(value): return value.strip().lower()' > "$demo/normalize/send.py"
cat > "$demo/receipt/test_receipt.py" <<'PY'
import unittest
from send import send

class ReceiptTest(unittest.TestCase):
    def test_preserve_id(self):
        self.assertEqual(send("EVT-17"), "EVT-17")
PY
proofrun orca connect "$demo/normalize" "$demo/receipt" --engine unittest
proofrun orca check "$demo/normalize" "$demo/receipt"
```

`normalize`는 1개, `receipt`는 2개가 통과합니다. **통합 결과는 1개 통과, 1개 실패**이며 명령 종료 코드는 `1`입니다. [병렬 검증 화면](http://127.0.0.1:4598/orca.html)에서 `events`를 고르고 **검증 상세**를 펼치면 `test_preserve_id`를 확인할 수 있습니다.

### 3. 수정하고 같은 조합 다시 검사하기

```bash
printf '%s\n' 'def send(value): return value.strip()' > "$demo/normalize/send.py"
proofrun orca check "$demo/normalize" "$demo/receipt"
```

이번에는 **통합 테스트 2개가 모두 통과**합니다. 화면에서 **새로고침 → 최근 실행**을 열어 실패했던 조합과 비교하세요. **이 구성 선택**은 검사 대상만 다시 선택합니다. 이전 코드를 복원하지 않습니다.

### 4. Flow와 Lab으로 개별 검사와 통합 검사 비교하기

선택 실습입니다. 수정한 상태에서 실행하세요. Flow가 반환하는 `id`는 작업 번호이고, `flow check`가 반환하는 `run`은 이번 실행 번호입니다. 아래 명령에서는 이 두 번호와 Orca 통합 ID를 출력에서 바로 가져옵니다.

```bash
task=$(proofrun flow add "$demo/normalize" '이벤트 ID 대소문자 보존' --role Codex \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
proofrun flow check "$task" > "$demo/checked.json"
proofrun orca check "$demo/normalize" "$demo/receipt" --json > "$demo/merged.json"
run=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["run"])' "$demo/checked.json")
combined=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$demo/merged.json")
proofrun lab --run "$run=confirm" --orca "$combined=confirm"
```

두 검사가 모두 통과했으므로 두 건 모두 결과 재확인(`confirm`)을 기대합니다. 출력된 평가 링크에서 원래 검사 결과로 이동해 보세요. 앞선 2단계의 실패 기록을 비교하려면 `proofrun lab --orca <ID>=correctness`에서 `<ID>` 전체를 그때 출력된 16자리 검증 ID로 바꿉니다. [실제 Fold 사례](fold-workflow.md)에서는 같은 작업의 실패와 수정 후 통과를 비교합니다.

실습이 끝나면 아래 명령으로 병렬 검증 연결을 해제할 수 있습니다. 일반 프로젝트 등록과 실행 기록은 남습니다. 프로젝트를 지우려면 각 프로젝트의 **설정 → 등록 해제**를 이용하세요. 임시 폴더는 아래에서 출력한 경로를 확인한 뒤 필요할 때 정리하세요.

```bash
proofrun orca disconnect "$demo/normalize"
proofrun orca disconnect "$demo/receipt"
printf '%s\n' "$demo"
```

## 내 프로젝트에서 시작하기

1. [기본 설치](../README.md#빠른-시작) 후 서버를 켜고, 새 터미널의 Proofrun 폴더에서 `export PATH="$PWD:$PATH"`를 실행하세요. 포트를 바꿨다면 두 터미널에서 같은 `PROOFRUN_PORT`를 지정합니다.
2. 새 작업이나 에이전트 터미널을 만들려면 [Orca](https://orca.dev/docs)에 로컬 Git 저장소를 추가하고 `orca --version`으로 CLI를 확인하세요. macOS에서 Orca 1.4.320으로 확인했습니다. 일반 Git 워크트리가 이미 있으면 [기존 작업 연결](#기존-워크트리를-쓸-때)로 이동해도 됩니다.
3. 대상 저장소로 이동하세요. macOS에서는 [Proofrun-Orca.command](../Proofrun-Orca.command)를 더블클릭해 Proofrun과 Orca를 열 수도 있습니다. 먼저 실행한 Proofrun 서버가 있으면 해당 서버를 사용합니다.

### 작업을 새로 만들 때

미커밋 변경이 없는 저장소의 main에서 실행합니다. 다른 기준 브랜치는 `--base dev`처럼 지정하세요. 작업명은 영문자나 숫자로 시작하며 하이픈과 밑줄을 포함해 최대 48자까지 쓸 수 있습니다. 아래는 unittest 프로젝트에서 Codex 터미널 두 개를 여는 예입니다.

```sh
proofrun orca new sender --agent codex --engine unittest
proofrun orca new queue --agent codex --engine unittest
```

각 명령이 `feat/` 브랜치와 별도 워크트리를 만들고 Proofrun에 연결한 다음 대화형 터미널을 엽니다. 첫 세션에서 폴더 신뢰 여부를 직접 확인하세요. 에이전트에 지시문은 자동으로 전송하지 않습니다. `--agent`를 생략하면 터미널도 열지 않습니다. `--agent claude`를 쓰려면 Claude Code를 사용할 수 있는 계정이 필요합니다.

Orca의 자동 설정 스크립트는 실행하지 않습니다. 작업에 필요한 패키지와 가상환경을 각 워크트리에 준비하세요. 의존성 설치가 필요한 경우 상태를 확인하고 생성된 폴더에서 아래 연결 명령을 다시 실행하면 됩니다. 모노레포는 같은 패키지의 하위 폴더를 각각 연결하세요.

### Fold처럼 npm과 Vitest를 쓸 때

새 워크트리에는 Git이 무시하는 `node_modules`가 없습니다. 기준 폴더에서 Vitest가 이미 실행된다면 작업을 만들 때 설치된 패키지를 복사할 수 있습니다.

```sh
proofrun orca new search --engine vitest --copy-deps
proofrun orca new timeline --engine vitest --copy-deps
proofrun orca check
```

위 명령은 작업 공간만 만들고 연결합니다. 코드를 수정한 뒤 같은 검사 명령을 다시 실행하세요.

이미 만든 작업에서 ‘vitest 실행 파일이 없습니다’가 보이면 **해당 워크트리의 루트에서** `proofrun orca prepare .`을 실행하세요. 다른 폴더에서는 `proofrun orca prepare /작업/경로`로 대상을 지정하세요. 준비 명령은 같은 Git 저장소의 기본 워크트리에서 복사합니다. 두 폴더가 모두 Orca에 등록돼 있어야 합니다. 준비만 한 작업은 `proofrun orca connect . --engine vitest`로 연결하세요.

- 직접 관리하는 단일 npm 프로젝트에서만 사용하세요. 양쪽의 `package.json`과 `package-lock.json`이 일치하고 원본에 npm 설치 기록이 있어야 합니다. 외부 링크, npm 워크스페이스, 이미 존재하는 대상 `node_modules`는 복사를 중단합니다.
- 패키지를 내려받거나 설치 스크립트를 실행하지 않습니다. macOS에서는 파일 복제를 먼저 시도하며 지원하지 않는 환경에서는 전체 복사본만큼 디스크 공간이 필요합니다. 복사한 패키지를 수정해도 원본은 바뀌지 않습니다.
- 의존성을 변경했거나 독립된 설치 과정이 필요하면 워크트리에서 직접 설치하세요. 복사한 패키지는 이후 원본의 변경을 자동 반영하지 않습니다.

### 기존 워크트리를 쓸 때

실행할 코드를 신뢰하는지 확인하고 각 워크트리 폴더에서 연결합니다. 작업 표시 이름과 담당자 표시는 선택 사항입니다. 기존 Proofrun 프로젝트라면 등록된 이름과 실행기를 유지합니다.

```sh
proofrun orca connect . --agent Codex
proofrun orca list
```

`connect --agent Codex`는 담당자 이름만 표시합니다. `proofrun orca open . --agent codex`는 이미 연결한 Orca 작업에 새 대화형 터미널을 엽니다. Mac에서는 ChatGPT 앱에 포함된 Codex CLI가 있으면 우선 사용합니다. 에이전트에 작업을 지시하면 해당 계정의 사용량이 발생할 수 있습니다. 작업 목록 조회와 검증 자체는 모델 API를 호출하지 않습니다.

### 검증과 정리

```sh
proofrun orca check
proofrun orca check --json
```

인수를 생략하면 현재 저장소의 연결된 작업을 검사합니다. 특정 조합만 확인하려면 `proofrun orca check ../sender ../queue`의 경로를 연결한 작업 경로나 목록의 ID로 바꾸세요. 종료 코드는 0 통과, 1 실패 또는 누락, 2 병합 충돌 또는 잘못된 인수, 3 실행 오류입니다. 연결한 워크트리에서 `proofrun orca disconnect .`을 실행하면 원본 폴더, 브랜치와 일반 Proofrun 프로젝트 등록은 유지됩니다.

## 결과 읽기

| 표시 | 확인할 내용 |
| --- | --- |
| 개별 통과, 통합 실패 | **검증 상세 → 통합 결과**에서 실패한 테스트와 워크트리별 변경 파일을 비교하세요. |
| 누락 또는 건너뜀 | 개별 실행 때 발견한 테스트가 통합 후에도 실행되는지 확인하세요. 테스트 이름이나 파일 경로 변경도 확인하세요. |
| 충돌 | 표시된 파일을 작업 폴더에서 조정하고 다시 실행하세요. |
| 실행 중 파일 변경 | 에이전트의 편집이 끝난 뒤 새로고침하고 같은 조합을 다시 검사하세요. |
| 모두 통과 | 해당 실행기의 테스트 범위만 통과한 상태입니다. 빌드 및 브라우저 검사를 별도로 진행하세요. |

실패한 실행에서 **에이전트용 요청서 복사**를 누르면 실패 요약이 클립보드에 복사됩니다. 다른 도구로 전달하기 전에 프로젝트명, 파일명과 테스트명에 비공개 정보가 없는지 확인하세요. 이 버튼만으로 외부에 전송되지는 않습니다.

## 판단 범위

- 테스트는 이 컴퓨터의 사용자 권한으로 실행됩니다. 신뢰하는 코드만 연결하세요. 임시 복사본은 파일을 섞지 않기 위한 장치입니다. 테스트 자체의 네트워크, DB, 외부 도구 접근까지 격리하지 않습니다. 테스트용 DB와 포트를 분리하세요.
- 같은 저장소, 같은 상대 경로, 같은 테스트 실행기만 한 번에 검증합니다. Python unittest·pytest, Jest·Vitest·Node 내장 테스트를 지원합니다. 개별 검사는 한 번에 최대 3개씩 병렬 실행하고 통합 검사는 첫 작업의 설치 의존성을 사용합니다. 서로 다른 의존성 버전을 새로 설치하거나 조정하지 않습니다.
- 공통 조상 커밋을 기준으로 커밋한 변경, 미커밋 파일과 Git이 무시하지 않은 새 파일을 비교합니다. 심볼릭 링크와 Proofrun의 제외 대상은 포함하지 않습니다. 텍스트 변경을 임시로 합치며 이름 변경은 삭제와 추가로 처리합니다. 충돌은 자동으로 덮어쓰지 않습니다. 실제 병합 후에도 최종 빌드와 기기별 검증은 따로 진행하세요.
- 각 검사의 제한 시간은 120초입니다. 개별 실행에서 관찰한 테스트가 통합 실행에서 사라지거나 건너뛴 테스트가 있으면 통과로 판정하지 않습니다. 모든 작업에서 동시에 사라진 테스트는 일반 프로젝트 검증의 기준 실행과 비교하세요.
- 브라우저의 시간은 테스트 실행기가 측정한 시간입니다. 모델 응답 시간과 토큰 비용을 포함하지 않습니다. 저장소별 최근 30건을 로컬 DB에 보관하고 화면에는 최근 12건까지 표시합니다. 검증 링크는 해당 로컬 서버의 실행 기록을 가리킵니다. 워크트리 연결을 해제해도 통합 기록은 남습니다.

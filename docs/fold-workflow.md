# Fold의 동기화 회귀를 다시 검사한 과정

[README의 실전 기록](../README.md#fold에서-검증한-내용) · [Flow 명령](flow.md) · [Lab 평가 기준](lab.md) · [워크트리 통합 실습](orca.md#통합할-때만-실패하는-예제)

## 한 작업에서 세 번 검사하기

기존 Fold 코드에서 창에 포커스가 돌아오면 보드를 다시 읽습니다. 네트워크가 복구될 때도 같은 동작을 합니다. 두 이벤트가 겹치면 먼저 보낸 요청이 끝나기 전에 다시 조회했습니다. 첫 번째 응답이 최신이라면 요청 한 번으로 끝내도 됩니다.

아래 명령으로 공개 커밋에서 **동기화 작업**을 재현할 수 있습니다. [설치](../README.md#빠른-시작) 후 서버를 실행해 두고, 두 번째 터미널에서 Proofrun 루트로 이동하세요. Git, Python 3, Node.js 22.13 이상 또는 24 이상과 npm이 필요합니다. Fold를 새 임시 폴더에 내려받고 패키지를 설치합니다. 명령은 같은 터미널에서 순서대로 실행하세요.

### 1. 옛 코드에 동기화 테스트만 적용

```bash
export PATH="$PWD:$PATH"
work=$(mktemp -d)
syncdir="$work/fold"
git clone -q https://github.com/sunujun/fold-workspace.git "$syncdir"
git -C "$syncdir" switch -q -c feat/replay-sync c9a4620
(cd "$syncdir" && npm ci --no-audit --no-fund)
git -C "$syncdir" restore --source=4142daa --worktree -- tests/sync.test.tsx
proofrun orca connect "$syncdir" --engine vitest --agent Codex
task=$(proofrun flow add "$syncdir" '동기화 회귀 검사' --role Codex \
  --file tests/sync.test.tsx --file src/lib/sync.ts \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
proofrun flow check "$task"
```

기존 테스트 137개가 통과하고 추가한 네 개가 실패합니다. 이 단계와 다음 단계는 실패를 재현하므로 종료 코드가 1입니다. 출력의 `status`가 `failed`, `verdict`가 `block`인지 확인하세요.

### 2. 창 활성화와 네트워크 복구가 겹치는 경우 추가

아래 블록은 위에서 만든 테스트 파일에 한 번만 추가하세요. 첫 조회를 바로 끝내지 않고 두 이벤트를 연달아 발생시킵니다. 화면에 새 버전이 나타났는지, 조회를 몇 번 했는지 따로 확인합니다.

```bash
cat >> "$syncdir/tests/sync.test.tsx" <<'TS'

it('shares one pending board read when focus and network recovery arrive together', async () => {
  const { initial, result } = mount()
  const pending = Promise.withResolvers<Response>()
  const read = vi.fn().mockReturnValue(pending.promise)
  vi.stubGlobal('fetch', read)
  await act(async () => {
    window.dispatchEvent(new Event('focus'))
    window.dispatchEvent(new Event('online'))
  })
  pending.resolve(Response.json({ ...initial, revision: initial.revision + 1 }))
  await waitFor(() => expect(result.current.board.revision).toBe(initial.revision + 1))
  expect(read).toHaveBeenCalledTimes(1)
})
TS
proofrun flow check "$task" > "$work/red.json"
cat "$work/red.json"
```

이제 다섯 개가 실패합니다. [실패 분석](http://127.0.0.1:4598/lab.html#retro)에서 해당 프로젝트를 선택하세요. 네 개는 두 차례, 새 테스트는 한 차례 실패했습니다. 오류 요약에 ‘단언 실패’가 표시되면 기대했던 호출 횟수와 실제 호출 횟수를 비교합니다.

### 3. 수정된 코드를 적용하고 같은 작업에서 다시 검사

```bash
git -C "$syncdir" restore --source=4142daa --worktree -- src/lib/sync.ts src/lib/id.ts
proofrun flow check "$task" > "$work/green.json"
cat "$work/green.json"
proofrun flow retro "$syncdir" --days 7
```

공개 수정본은 모바일 식별자 함수도 사용하므로 `id.ts`까지 가져옵니다. 이제 142개가 통과하고 같은 브랜치의 다섯 실패가 해결로 표시됩니다. [에이전트 작업](http://127.0.0.1:4598/lab.html#tasks)에서 검증 결과와 변경 파일을 검토하세요. 직접 승인하기 전까지는 ‘승인 대기’로 유지됩니다.

### 4. 두 실행이 어떤 추천을 받는지 비교

```bash
red=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["run"])' "$work/red.json")
green=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["run"])' "$work/green.json")
proofrun lab --run "$red=correctness" --run "$green=confirm"
```

두 번의 실행을 따로 보관한 이유는 같은 작업을 다시 검사하면 Flow가 가리키는 최신 실행 번호가 바뀌기 때문입니다. 작업 번호는 하나여도 평가 대상은 두 건입니다. 출력된 링크에서 원래 실행으로 돌아갈 수 있습니다. 확인 후 `proofrun orca disconnect "$syncdir"`로 연결을 해제하세요. 등록 해제는 프로젝트 설정에서 진행합니다. `echo "$work"`로 확인한 임시 폴더는 직접 정리할 수 있습니다.

## 작업을 합쳤을 때

처음 검사한 세 개의 Orca 워크트리는 공개 커밋 [c9a4620](https://github.com/sunujun/fold-workspace/tree/c9a4620)에서 갈라졌습니다. 검색과 입력에 2개, 목록에 3개, 동기화에 5개 파일을 수정한 시점의 통합 결과는 155개 통과였습니다. 다시 검사하기 전후로 작업 파일과 Git 인덱스가 그대로인지 대조했습니다.

새 테스트를 만들 때는 별도의 Git 복제본에 검색·목록 변경 파일을 가져왔습니다. 동기화 작업에는 위의 다섯 테스트와 당시의 수정 코드만 포함했습니다. 같은 저장소의 세 워크트리를 `proofrun orca connect`로 연결해 검사하니 개별 145개, 143개, 142개가 통과했습니다. 공통 테스트를 포함한 통합 결과는 156개 통과였습니다. [검사별 통과 수와 소요 시간](measurements/fold-checks.csv)은 각 실행의 Vitest 기록입니다. 병렬 실행 시간은 합산하지 않습니다.

공개 커밋 [4142daa](https://github.com/sunujun/fold-workspace/tree/4142daa)에는 이후 모바일과 초기 렌더링 작업도 들어 있습니다. 위 실습은 외부에서도 재현할 수 있는 동기화 부분을 다룹니다. 임시 통합에서만 실패하는 경우는 [두 워크트리 실습](orca.md#통합할-때만-실패하는-예제)에서 직접 확인할 수 있습니다.

## 추천이 빗나간 이유

### 실제 Fold 실행과 성능 기록

| 입력 | 기대한 조치 | 규칙 | 최근접 중심 | Qwen3 기본 | Qwen3 우선순위 |
| --- | --- | ---: | ---: | ---: | ---: |
| 동기화 수정 전·후, 임시 통합 | 기능 오류 1건, 재확인 2건 | 3/3 | 3/3 | 3/3 | 3/3 |
| 공개 성능 기록의 네 시나리오 | 재확인 4건 | 4/4 | 4/4 | 4/4 | 4/4 |

첫 줄은 저장된 기능 검사 결과만 전달했습니다. 두 번째 줄은 [Fold의 기존 측정 자료](https://github.com/sunujun/fold-workspace/blob/b3e7822/docs/measurements/load-2026-12-23.json)에서 각 조건을 7회 측정한 중앙값으로 계산했습니다. 데스크톱, 모바일, 모바일 4Mbps, 작업 1,000개 화면의 `scriptBytes`와 `fcpMs`를 사용했습니다. 기능 검사는 통과로 두고 `(수정 후 / 수정 전 - 1) × 100`을 소수점 넷째 자리까지 입력했습니다. 네 조건 모두 증가율이 5% 이하였습니다.

이 일곱 건에는 성능 경고 사례가 없습니다. 따라서 경고를 얼마나 잘 잡는지는 이 결과로 알 수 없습니다. [개별 예측 CSV](measurements/fold-recommendations.csv)의 빈칸은 미측정입니다. 시간은 한 건의 분류 시간이며 모델 로드, DB 저장과 통신은 제외합니다. 같은 입력에서는 규칙만으로도 기대한 결과가 나왔으므로 기본 명령은 모델 설치 없이 동작하도록 했습니다.

### 별도로 확인한 합성 예제

기존 Qwen3 우선순위 설정에서는 변화율과 점검 순서를 한 번에 읽게 했습니다. 합성 예제 100건 중 97건에서 ‘재확인’을 골랐습니다. 실패가 분명한 검사도 놓쳤습니다. 그래서 Python에서 5% 초과 여부를 계산하고 기능 실패, JS 전송량 증가, 첫 콘텐츠 표시 지연을 순서대로 표시했습니다. 원래 변화율도 유지했고 정답은 입력에서 제외했습니다.

| 합성 예제 | 변경 전 일치 | 변경 후 일치 |
| --- | ---: | ---: |
| 입력 구성을 조정하며 확인한 첫 12건 | 3/12 | 12/12 |
| 조정에 쓰지 않은 나머지 88건 | 23/88 | 88/88 |

같은 Qwen3-0.6B 4비트 모델을 사용했습니다. 가중치는 바꾸지 않았습니다. 합성 예제의 기대값은 기본 정책에 맞춰 만들었고, 새 입력에는 그 정책에 따른 경고와 순서가 들어갑니다. 이 숫자는 정해진 기준에 맞게 다음 조치를 골랐는지 보여 줍니다. 실제 프로젝트에서의 일반화 성능을 추정하기에는 근거가 부족합니다. [100건의 전후 예측](measurements/synthetic-priority.csv) · [평가 입력 구성](../lab_worker.py)

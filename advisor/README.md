# 로컬 모델로 다음 점검 항목 고르기

보드가 빨리 열려도 카드 저장에 실패하면 먼저 저장 문제를 재현해야 합니다. 그래서 기능 검사가 하나라도 실패하면 실패한 검사만 모델에 전달합니다. 모두 통과했다면 경고가 뜬 성능 지표를 전달하고, 경고도 없다면 측정 결과를 재확인하는 상황으로 분류합니다. 이 우선순위는 Python이 정합니다.

[Qwen3-0.6B 4비트 모델](https://huggingface.co/mlx-community/Qwen3-0.6B-4bit)은 전달받은 사실과 후보 설명을 읽고 다음에 할 일을 한 가지 고릅니다. 후보가 네 개라면 A부터 D까지 한 글자씩의 출력 확률을 비교합니다. 앞에 놓인 선택지를 선호하는 영향을 줄이려고 각 후보가 A부터 D까지 한 번씩 오도록 순서를 바꿔 네 번 계산합니다. 모델의 출력은 후보별 평균 점수가 가장 높은 항목의 ID와 모델 이름으로 한정합니다.

실제 지표, 검사 결과, 배포 판정은 모델이 바꿀 수 없습니다. 추천이 팀의 정책에 맞는지는 호출하는 쪽에서 한 번 더 확인합니다. 점수는 후보 간 상대적인 선호도라서 정답 확률로 표시하지 않습니다.

## Mac에서 준비

Apple Silicon과 Python 3.13 환경에서 확인했습니다. 프로젝트 루트에서 실행합니다.

```bash
python3 -m venv advisor/.venv
advisor/.venv/bin/python -m pip install -r advisor/requirements.txt
advisor/.venv/bin/python advisor/fetch_model.py
advisor/.venv/bin/python advisor/evaluate.py
```

처음 준비할 때만 패키지와 모델 파일을 내려받습니다. 모델 파일은 약 350MB입니다. [변환본 리비전](https://huggingface.co/mlx-community/Qwen3-0.6B-4bit/tree/73e3e38d981303bc594367cd910ea6eb48349da8)을 고정하고 크기와 해시를 대조합니다. [MLX LM](https://github.com/ml-explore/mlx-lm)으로 추론할 때는 로컬 파일만 사용합니다.

## 호출과 검증

```bash
advisor/.venv/bin/python -c 'import sys, json; sys.path.insert(0, "advisor"); from evaluate import case, JS; print(json.dumps(case([JS])))' | \
  advisor/.venv/bin/python advisor_cli.py
```

입력은 UTF-8 JSON 한 건입니다. `scenario`는 점검 조건, `metrics`는 변경 전후 측정값, `checks`는 기능 검사 결과, `choices`는 허용한 조치 목록입니다. 입력 예시는 [evaluate.py](evaluate.py)의 `case` 함수를 참고하세요. 앱 코드, 사용자 정보, 실제 카드 본문이나 로그 원문은 필요하지 않습니다.

표준 출력 예시는 `{"choice":"bundle","model":"Qwen3-0.6B · 4bit"}`입니다. 모델이 설치되지 않았거나 입력이 잘못된 경우 프로세스가 실패 코드로 종료됩니다. 호출하는 쪽은 시간 제한과 예외 처리를 두고 모델이 제안하지 못했음을 표시할 수 있습니다.

검증 스크립트는 기능 오류, 전송량 경고, 첫 표시 지연, 정상 상태, 두 가지 문제가 겹친 상황, 선택지 순서 변경 등 미리 만든 여섯 가지 입력으로 실제 추론을 실행합니다. 이 예제는 개발 중 확인한 사례라서 새로운 작업이나 다른 언어에서의 정확도를 보여 주지 않습니다.

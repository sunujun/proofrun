# Fold 검증 데모

이 데모는 [Fold](https://github.com/sunujun/fold-workspace)의 가상 스크롤을 일부러 망가뜨린 뒤, 테스트가 문제를 잡아내는지 확인합니다. 내 프로젝트를 검증하거나 [주문 예제](README.md#빠른-시작)를 실행할 때는 이 설치를 건너뛰세요.

## 처음 한 번만 준비하기

Fold는 Node.js 22.13 이상인 22.x 또는 24 이상을 사용합니다. [Proofrun 설치](README.md#빠른-시작)를 마친 뒤 **Proofrun 저장소 루트**에서 실행하세요. 두 저장소를 같은 상위 폴더에 둡니다.

```text
projects/
├── proofrun/
└── fold-workspace/
```

아래 명령은 `../fold-workspace`가 없을 때 새로 설치하는 절차입니다. 기존 작업 폴더가 있다면 그곳에서 브랜치를 바꾸거나 패키지를 재설치할 필요 없이, 별도 상위 폴더에 두 저장소를 새로 받아도 됩니다.

```bash
git clone https://github.com/sunujun/fold-workspace.git ../fold-workspace
git -C ../fold-workspace checkout --detach c9a4620a9f2df4f749ad37f90294af8ffd056871
npm --prefix ../fold-workspace ci --include=dev --no-audit --no-fund
```

Fold 웹 서버는 실행할 필요가 없습니다. Proofrun의 **Fold 검증 데모** 메뉴 또는 [기본 포트의 데모](http://127.0.0.1:4598/fold.html)를 열고, 설치 안내가 남아 있으면 **설치 확인**을 누르세요.

## 결과 확인하기

1. **첫 검증 실행**을 누릅니다. 공개 커밋의 소스와 테스트를 임시 폴더로 가져와 실행합니다. 카드 1,000개 조건에서는 기능 테스트 137개가 통과해도 JavaScript 전송량이 7.8% 증가해 **검토 필요**로 표시됩니다.
2. **오류 주입 → 실험 실행**을 누릅니다. 임시 사본에서 가상 목록의 `overscan`을 5에서 50으로 바꿉니다. 화면에 미리 그린 카드가 55개로 늘어 40개 미만이어야 하는 테스트 한 건이 실패합니다.
3. **다시 검증**을 누르면 원래 코드로 137개를 다시 검사합니다. 오류 주입 기록을 열어 실패한 결과와 현재 결과를 비교할 수 있습니다.

**실행할 때마다 새로 검사하는 값은 기능 테스트 결과입니다.** 성능 차트는 [저장한 표본](data/board.json)을 다시 집계합니다. 예를 들어 첫 콘텐츠 표시 시간 208ms와 88ms는 [당시 측정 기록](https://github.com/sunujun/fold-workspace/blob/c9a4620a9f2df4f749ad37f90294af8ffd056871/docs/debugging.md)에서 가져온 값입니다. 오류를 주입해도 이 표본은 유지됩니다.

## 데모가 실행되지 않을 때

- `../fold-workspace`에 Git 이력과 `node_modules/vitest/vitest.mjs`가 필요합니다. ZIP 다운로드에는 Git 이력이 없습니다.
- `git -C ../fold-workspace cat-file -t c9a4620a9f2df4f749ad37f90294af8ffd056871`의 출력이 `commit`인지 확인하세요. 얕은 복제본에 커밋이 없다면 새 폴더에서 위의 전체 복제 절차를 사용하세요.
- 기존 작업 폴더의 변경 사항을 검사하려면 기본 화면에서 그 폴더를 프로젝트로 등록하세요. 데모는 지정한 공개 커밋으로 고정됩니다.

[Proofrun으로 돌아가기](README.md)

# Proofrun 화면 디자인

[Anthropic frontend-design](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/frontend-design/SKILL.md)과 [UI UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/tree/08bf7cb659675b8a5a7957904bc36315f0f798fe/.claude/skills/ui-ux-pro-max)를 적용했다. UI UX Pro Max의 검색어는 `developer testing dashboard`, 정보 밀도는 8, 동작 강도는 2로 두었다.

## 사용하는 순간

코드를 저장한 뒤 개발자가 먼저 확인할 것은 실패, 사라진 테스트, 유난히 오래 걸린 테스트다. 검증을 열면 지난 기준과의 차이를 먼저 읽고 소요 시간에서 바로 해당 코드의 테스트까지 따라가게 한다.

```text
프로젝트   프로젝트 이름                          실행 대상   검증 실행   테마
도구      통과 또는 실패   전체 시간   기준과의 차이              검증 정보
          테스트별 소요 시간             테스트별 / 파일별       실행 시각과 커밋
          시간축을 공유하는 선택 가능한 막대                    최근 실행
          이름과 시간으로 정렬하는 테스트 목록
```

처음에는 정보를 모두 오른쪽에 모아 보았지만 내장 브라우저 폭에서는 화면 아래로 밀렸다. 실행 결과, 비교 기준과 소요 시간은 본문에 둔다. 시간이 긴 테스트를 고를 때 쓸 수 있는 그래프가 이 화면의 중심이다. 넓은 화면에서는 최근 실행을 곁에 둔다. 좁은 화면은 프로젝트 메뉴를 접고 세부 정보는 목록 뒤로 보낸다.

## 표현 원칙

- 바탕 #141B27, 탐색 영역 #101620, 본문 #EDF2FA, 선택 #88B4FF, 통과 #5CD8BB, 실패 #FF8997. 밝은 테마에도 같은 역할의 별도 색을 쓴다. 성공과 실패에는 기호와 문구를 함께 표시한다.
- 한국어는 Pretendard, 영문 본문은 IBM Plex Sans, 파일명과 시간은 JetBrains Mono를 사용한다. [IBM Plex Sans](https://fontsource.org/fonts/ibm-plex-sans), [JetBrains Mono](https://fontsource.org/fonts/jetbrains-mono) 라틴 가변 글꼴과 사용 허가서는 web 폴더에 둔다.
- 그래프 높이는 0부터 시작하는 공통 척도다. 테스트별 막대는 목록 순서에 맞추고 파일별 합계는 긴 순서로 비교한다. 좁은 화면에서는 표본을 페이지로 나눠 전부 조회할 수 있게 한다.
- 테스트별 합계에는 병렬 실행이나 준비 시간이 반영되지 않는다. 전체 실행 시간과 따로 표시한다. 반복 검사는 테스트별 중앙값을 표시한다.
- 한 화면에서 본문의 주 동작은 검증 실행 하나다. 작은 화면에서도 프로젝트 전환과 도구 접근을 유지한다. 움직임은 선택, 열기, 실행 중처럼 상태가 변할 때 사용한다.

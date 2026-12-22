import { api, h, icon, n } from "./helpers.js";

function guidance(report) {
  const { advice, times } = report;
  const source = advice?.accepted
    ? advice.model +
      (advice.cached ? " · 이전 추천 재사용" : " · 점검 방향 채택")
    : "규칙에 따른 안내";
  const duration = (ms) => (ms < 1000 ? n(ms) + " ms" : n(ms / 1000) + "초");
  return `<section class="guidance">
    <h3>다음 점검</h3>
    <p>${h(advice?.action || report.error || "테스트별 결과를 확인하세요.")}</p>
    ${times?.length > 1 ? `<p class="note">회차별 실행 시간　${times.map(duration).join(" / ")}</p>` : ""}
    <details><summary>${icon("ChevronDown")}${h(source)} · 안내 방식</summary>
    <p class="hint">모델에는 검사 통과 여부와 미리 정한 후보만 전달합니다. 파일명, 코드, 로그 본문은 전달하지 않습니다. 같은 입력에는 이전 추천을 재사용합니다. 검증 결과는 실행 기록과 비교 기준으로 판정합니다.</p></details>
  </section>`;
}

function compareTests(r, prev) {
  const now = new Set(r.tests.map((t) => t.id));
  const then = new Map(prev.tests.map((t) => [t.id, t.status]));
  const status = { passed: "통과", failed: "실패", skipped: "건너뜀" };
  const transition = (t) => {
    const before = then.get(t.id);
    if (!before) return status[t.status];
    return status[before] + " → " + status[t.status];
  };
  // Older saved reports did not count transitions to/from skipped unless
  // the previous run passed. Compare the actual rows for those reports too.
  const other = r.tests.filter((t) => {
    const before = then.get(t.id);
    return (
      (before === "skipped" && t.status !== "skipped") ||
      (before === "failed" && t.status === "skipped")
    );
  });
  const groups = [
    [
      "새로 실패하거나 건너뛴 테스트",
      r.tests.filter(
        (t) => then.get(t.id) === "passed" && t.status !== "passed",
      ),
    ],
    [
      "누락된 테스트",
      prev.tests.filter((t) => !now.has(t.id)),
      "기준과 이름이 일치하지 않는 항목입니다. 파일명이나 테스트 이름이 바뀌었는지 확인하세요.",
    ],
    ["그 밖의 상태 변경", other],
    [
      "복구된 테스트",
      r.tests.filter(
        (t) => then.get(t.id) === "failed" && t.status === "passed",
      ),
    ],
    ["추가된 테스트", r.tests.filter((t) => !then.has(t.id))],
  ];
  const html = groups
    .map(([title, items, note]) =>
      items.length
        ? `<section class="diff-group">
    <h3><span>${title}</span> <small>${n(items.length)}</small></h3>
    ${note ? `<p class="hint">${note}</p>` : ""}
    ${items.map((t) => `<div class="diff-item"><code>${h(t.file)}${now.has(t.id) ? " · " + h(transition(t)) : ""}</code>${h(t.name)}</div>`).join("")}
  </section>`
        : "",
    )
    .join("");
  return { html, other: other.length };
}

export async function showComparison(panel, r, project) {
  if (!r.baseline || r.verdict === "error") {
    const message =
      r.verdict === "error"
        ? "실행이 중단되어 테스트를 비교할 수 없습니다."
        : `검증 #${r.id} · 비교 기준 없이 실행했습니다. ${project.baseline ? `현재 기준은 #${project.baseline}입니다.` : "위에서 ‘기준으로 지정’을 누르면 다음 검증부터 이 결과와 비교합니다."}`;
    panel.innerHTML =
      `<p class="note">${message}</p>` +
      (r.verdict === "error"
        ? `<section class="guidance"><h3>다음 점검</h3><p>${h(r.error || "실행기와 테스트 환경을 확인한 뒤 다시 검증하세요.")}</p></section>`
        : guidance(r));
    return;
  }
  const delta = r.delta;
  const counts = (other) =>
    [
      ["누락", delta.removed],
      ["실패 또는 건너뜀", delta.regressed],
      ["복구", delta.fixed],
      ["추가", delta.added],
      ["그 밖의 상태 변경", other],
    ]
      .filter(([, v]) => v)
      .map(([text, v]) => text + " " + n(v) + "개")
      .join(" · ");
  panel.innerHTML =
    `<div class="explain"><b>검증 #${r.id} · 기준 #${r.baseline}</b>${delta ? `<span>${counts(delta.other)}</span>` : ""}</div>
    <div class="differences" aria-live="polite" aria-busy="true"></div>` +
    guidance(r);
  const diff = panel.querySelector(".differences");
  try {
    const prev = await api("/" + project.key + "/runs/" + r.baseline);
    const result = compareTests(r, prev);
    if (delta)
      panel.querySelector(".explain span").textContent =
        counts(result.other) || "테스트 변경 없음";
    diff.innerHTML = result.html;
  } catch (error) {
    diff.innerHTML = `<p class="errorText">기준 기록을 열 수 없습니다. ${h(error.message)}</p><button>다시 시도</button>`;
    diff.querySelector("button").onclick = () =>
      showComparison(panel, r, project);
  } finally {
    diff.removeAttribute("aria-busy");
  }
}

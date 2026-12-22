import { syncChoice } from "./choices.js";
import {
  $,
  h,
  icon,
  badge,
  n,
  dt,
  api,
  popup,
  close,
  toast,
  fail,
  busy,
  copy,
  download,
} from "./helpers.js";
const error = '<p hidden class="errorText" id="formError" role="alert"></p>';
// All tools reuse the same dialog. The original form/button must still own it
// before an asynchronous response can change the screen.
const active = (node) => node.isConnected && $("modal").open;
const perform = (button, action) =>
  busy(button, async () => {
    try {
      await action();
    } catch (err) {
      if (active(button)) throw err;
    }
  });
function retry(node, message, fn) {
  node.innerHTML =
    '<span class="errorText" role="alert">' +
    h(message) +
    '</span> <button type="button">다시 시도</button>';
  const button = node.querySelector("button");
  button.onclick = () => perform(button, fn);
}
const pct = (x) => (x == null ? "—" : (x > 0 ? "+" : "") + n(x) + "%");
const metric = (title, from, to, delta) =>
  "<tr><th>" +
  title +
  "</th><td>" +
  n(from) +
  "</td><td>" +
  n(to) +
  "</td><td>" +
  pct(delta) +
  "</td></tr>";
function perfOutput(row) {
  const { outcome: o, label, unit } = row,
    a = o.before,
    b = o.after;
  const bar = (text, value) =>
    '<div class="bar"><small>' +
    text +
    '</small><span><i style="width:' +
    (100 * value) / Math.max(a.median, b.median, 0.001) +
    '%"></i></span><b>' +
    n(value) +
    "</b></div>";
  return (
    '<div class="result">' +
    (row.created
      ? '<p class="hint">저장된 결과 #' +
        h(row.id) +
        " · " +
        dt(row.created) +
        "</p>"
      : "") +
    '<div class="row">' +
    badge(o.verdict) +
    "<b>" +
    h(label) +
    " · " +
    h(unit) +
    "</b></div><h3>중앙값 변화 " +
    pct(o.change) +
    "</h3>" +
    bar("변경 전", a.median) +
    bar("변경 후", b.median) +
    "<table><thead><tr><th>측정 항목</th><th>전</th><th>후</th><th>증감률</th></tr></thead><tbody>" +
    metric("표본 수", a.n, b.n, null) +
    metric("중앙값", a.median, b.median, o.change) +
    metric("평균", a.mean, b.mean, o.meanChange) +
    metric("P95", a.p95, b.p95, o.p95Change) +
    "</tbody></table>" +
    '<p class="hint">' +
    (o.higherIsBetter ? "클수록" : "작을수록") +
    " 좋음 · 중앙값 악화 허용 " +
    pct(o.budget).replace("+", "") +
    " · P95 최근접 순위법" +
    (o.excludedMounts ? " · 초기 렌더링 " + o.excludedMounts + "건 제외" : "") +
    "</p>" +
    o.warnings
      .map((txt) => '<p class="errorText">' + h(txt) + "</p>")
      .join("") +
    '<button id="outJson">' +
    icon("ArrowDown") +
    "분석 요약 저장</button></div>"
  );
}
async function performanceTool(url, project) {
  popup(
    "성능 비교",
    '<div class="hint">' +
      h(project.label) +
      " · 같은 조건에서 수집한 전후 측정값을 넣으세요. 표본이 5쌍 미만이면 판정을 보류합니다.</div>" +
      '<form id="measure"><div class="grid"><label>지표<input id="metric" required maxlength="72" value="렌더링 시간"></label><label>단위<input id="unit" required maxlength="12" value="ms"></label>' +
      '<label>악화 허용 범위 (%)<input type="number" required id="budget" min="0" max="10000" step="any" value="5"></label><label>방향<select id="direction"><option value="low">작을수록 좋음</option><option value="high">클수록 좋음</option></select></label></div>' +
      '<label for="raw">측정값 · CSV 또는 JSON</label><textarea id="raw" required rows="5" maxlength="1048576" placeholder="before,after&#10;18.4,14.2&#10;19.6,13.8"></textarea>' +
      '<div class="row wraps"><button type="button" id="load">파일 열기</button><input type="file" id="upload" accept=".csv,.json" hidden><button type="button" id="sample" disabled>Fold FCP 예제 불러오기</button></div>' +
      '<p class="hint">1 MiB 이하 · before,after 두 열 또는 version과 durationMs, sumActualDurationMs 등 측정 열 하나를 넣으세요. 실행 순서가 다르면 run, pair 열을 함께 넣으세요.</p>' +
      '<label class="line"><input id="savePerf" type="checkbox">프로젝트에 통계 요약 저장</label>' +
      error +
      '<button id="analyze" class="primary">분석하기</button></form>' +
      '<div id="perfResult" aria-live="polite"></div><div id="saved"></div>',
  );
  const root = $("measure");
  const fields = ["metric", "raw", "unit", "direction", "budget"];
  let alternate,
    sampleActive = false,
    historyRequest = 0,
    revision = 0;
  function invalidate() {
    revision++;
    $("formError").hidden = true;
    $("perfResult").replaceChildren();
  }
  // Keep both drafts in this dialog only. Switching back must not rerun a
  // saved analysis or copy the user's opt-in to the example.
  function switchSample(example) {
    const next = alternate ?? {
      metric: "Fold FCP · 예제",
      raw: example,
      unit: "ms",
      direction: "low",
      budget: "5",
      save: false,
    };
    alternate = {
      ...Object.fromEntries(fields.map((id) => [id, $(id).value])),
      save: $("savePerf").checked,
      result: $("perfResult").firstElementChild,
    };
    for (const id of fields) $(id).value = next[id];
    syncChoice($("direction"));
    $("savePerf").checked = next.save;
    $("upload").value = "";
    invalidate();
    if (next.result) $("perfResult").append(next.result);
    sampleActive = !sampleActive;
    $("sample").textContent = sampleActive
      ? "내 입력으로 돌아가기"
      : "Fold FCP 예제로 돌아가기";
  }
  function show(row) {
    $("formError").hidden = true;
    $("perfResult").innerHTML = perfOutput(row);
    $("outJson").onclick = () =>
      download(JSON.stringify(row, null, 2), "proofrun-perf.json");
    $("perfResult").scrollIntoView({ block: "nearest" });
  }
  async function load() {
    const order = ++historyRequest;
    let data;
    try {
      data = await api(url + "/perf");
    } catch {
      if (active(root) && order === historyRequest)
        retry($("saved"), "예제와 저장된 결과를 불러오지 못했습니다.", load);
      return;
    }
    if (!active(root) || order !== historyRequest) return;
    $("sample").disabled = false;
    $("sample").onclick = () => switchSample(data.example);
    $("saved").innerHTML = data.history.length
      ? "<h3>최근 저장한 결과</h3>" +
        data.history
          .map(
            (entry, index) =>
              '<button class="history" data-history="' +
              index +
              '"><span>' +
              h(entry.label) +
              "<small>" +
              dt(entry.created) +
              "</small></span><b>" +
              pct(entry.outcome.change) +
              "</b>" +
              badge(entry.outcome.verdict) +
              "</button>",
          )
          .join("")
      : "";
    $("saved")
      .querySelectorAll("button")
      .forEach(
        (b) =>
          (b.onclick = () => {
            revision++;
            show(data.history[Number(b.dataset.history)]);
          }),
      );
  }
  $("load").onclick = () => $("upload").click();
  $("upload").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    // Selecting this file again after an edit should import it again.
    e.target.value = "";
    const current = ++revision;
    try {
      if (file.size > 1048576) throw Error("1 MiB 이내의 파일을 선택하세요.");
      const data = await file.text();
      if (active(root) && current === revision) {
        $("raw").value = data;
        invalidate();
      }
    } catch (e) {
      if (active(root) && current === revision) fail(e);
    }
  };
  root.oninput = invalidate;
  root.onsubmit = (e) => {
    e.preventDefault();
    perform($("analyze"), async () => {
      const current = ++revision;
      $("formError").hidden = true;
      const data = await api(url + "/perf", {
        label: $("metric").value,
        unit: $("unit").value,
        raw: $("raw").value,
        higher: $("direction").value === "high",
        budget: Number($("budget").value),
        save: $("savePerf").checked,
      }).catch((err) => {
        if (current === revision) throw err;
      });
      if (!active(root) || !data) return;
      if (current === revision) show(data);
      if (data.id) {
        toast("분석 요약을 저장했습니다.");
        await load();
      }
    });
  };
  await load();
}
async function localeTool(url, project) {
  popup(
    "번역 검사",
    '<p class="hint">' +
      h(project.label) +
      " · 현재 작업 폴더의 JSON, Android strings.xml, iOS .strings를 비교합니다. 자동으로 찾지 못하면 프로젝트 내 상대 경로를 입력하세요.</p>" +
      '<form id="locales"><label for="base">기준 언어</label><input list="dicts" id="base" required placeholder="locales/ko.json"><label for="target">비교할 언어</label><input list="dicts" id="target" required placeholder="locales/en.json"><datalist id="dicts"></datalist><p class="hint" id="localeHint">번역 파일을 찾는 중입니다.</p>' +
      error +
      '<div class="row"><button id="audit" class="primary">검사하기</button><button type="button" id="swap">서로 바꾸기</button></div></form><div id="localeResult" aria-live="polite"></div>',
  );
  const root = $("locales");
  let revision = 0;
  const kinds = {
    missing: "누락",
    extra: "추가",
    empty: "빈 값",
    placeholder: "변수 불일치",
  };
  function checkFiles() {
    const base = $("base").value.trim();
    const duplicate = base !== "" && base === $("target").value.trim();
    $("formError").hidden = !duplicate;
    $("target").setAttribute("aria-invalid", String(duplicate));
    if (duplicate) {
      $("formError").textContent =
        "기준 언어와 비교할 언어에 서로 다른 번역 파일을 선택하세요.";
      $("target").setAttribute("aria-describedby", "formError");
    } else {
      $("target").removeAttribute("aria-describedby");
    }
    return !duplicate;
  }
  root.oninput = () => {
    revision++;
    $("localeResult").replaceChildren();
    checkFiles();
  };
  $("swap").onclick = () => {
    const b = $("base").value;
    $("base").value = $("target").value;
    $("target").value = b;
    root.oninput();
  };
  root.onsubmit = (e) => {
    e.preventDefault();
    if (!checkFiles()) {
      $("target").select();
      return;
    }
    perform($("audit"), async () => {
      const current = ++revision;
      $("formError").hidden = true;
      const result = await api(url + "/locale", {
        base: $("base").value.trim(),
        target: $("target").value.trim(),
      }).catch((err) => {
        if (current === revision) throw err;
      });
      if (!active(root) || current !== revision) return;
      const { counts: c, issues } = result;
      $("localeResult").innerHTML =
        '<div class="result"><div class="row">' +
        badge(issues.length ? "review" : "pass") +
        "<b>기준 " +
        c.total +
        "개 · 검사 통과 " +
        c.matched +
        '개</b></div><p class="hint">' +
        Object.entries(kinds)
          .map(([key, t]) => t + " " + c[key])
          .join(" · ") +
        "</p>" +
        issues
          .slice(0, 300)
          .map(
            (i) =>
              '<div class="file"><span>' +
              h(i.key) +
              "</span><small>" +
              kinds[i.kind] +
              "</small></div>",
          )
          .join("") +
        (issues.length > 300
          ? '<p class="hint">앞의 300개만 표시했습니다.</p>'
          : "") +
        '<p class="hint">번역의 의미와 자연스러움은 직접 확인하세요.</p><button id="log">' +
        icon("ArrowDown") +
        "전체 결과 저장</button></div>";
      $("log").onclick = () =>
        download(JSON.stringify(result, null, 2), "proofrun-locales.json");
      $("localeResult").scrollIntoView({ block: "nearest" });
    });
  };
  async function discover() {
    let files;
    try {
      ({ files } = await api(url + "/locale"));
    } catch {
      if (active(root))
        retry(
          $("localeHint"),
          "번역 파일을 찾지 못했습니다. 경로를 직접 입력할 수 있습니다.",
          discover,
        );
      return;
    }
    if (!active(root)) return;
    $("dicts").innerHTML = files
      .map((path) => '<option value="' + h(path) + '"></option>')
      .join("");
    $("localeHint").textContent = files.length
      ? "발견한 파일 " +
        files.length +
        "개 · 입력란을 비우면 다른 파일을 선택할 수 있습니다."
      : "자동으로 찾은 번역 파일이 없습니다. 주문 계산 예제에서 먼저 체험할 수 있습니다.";
    if (!revision && !$("base").value && !$("target").value) {
      $("base").value = files[0] || "";
      $("target").value = files[1] || "";
    }
  }
  await discover();
}
async function draftTool(url, r) {
  if (!r) {
    toast("검증 실행 후 인계 문서를 만들 수 있습니다.");
    return;
  }
  popup(
    "PR · AI 인계 문서",
    '<p class="hint">실행 #' +
      r.id +
      " 기록으로 로컬에서 작성합니다. 외부로 자동 전송하지 않습니다.</p>" +
      '<div class="row"><select id="kind" aria-label="문서 종류"><option value="pr">PR 본문</option><option value="agent">코딩 에이전트 요청서</option></select></div>' +
      '<label class="line"><input type="checkbox" id="names">파일과 테스트 이름 표시</label><p class="hint">기본값은 익명입니다. 이름 표시를 켜면 공유 전에 내용을 검토하세요. 원본 오류 로그는 포함하지 않습니다.</p>' +
      error +
      '<textarea readonly rows="14" aria-label="문서 내용" id="markdown"></textarea><div class="row end"><button id="saveDoc" disabled>Markdown 저장</button><button class="primary" disabled id="copyDoc">' +
      icon("Copy") +
      "복사</button></div>",
  );
  const el = $("markdown");
  let order = 0;
  async function render() {
    const seq = ++order;
    $("formError").hidden = true;
    el.value = "";
    $("saveDoc").disabled = $("copyDoc").disabled = true;
    try {
      const { text } = await api(url + "/draft", {
        number: r.id,
        kind: $("kind").value,
        names: $("names").checked,
      });
      if (!active(el) || seq !== order) return;
      el.value = text;
      $("saveDoc").disabled = $("copyDoc").disabled = false;
    } catch (e) {
      if (active(el) && seq === order) {
        $("formError").hidden = false;
        retry($("formError"), e.message, render);
      }
    }
  }
  $("kind").onchange = $("names").onchange = render;
  $("copyDoc").onclick = () => copy(el.value);
  $("saveDoc").onclick = () =>
    download(el.value, "proofrun-" + r.id + "-" + $("kind").value + ".md");
  await render();
}
export async function openTool(
  tool,
  { project, report, watching, launch, refresh },
) {
  const url = "/" + project.key;
  try {
    if (tool === "watch") {
      popup(
        "저장 시 자동 검사",
        '<div class="explain">' +
          h(project.label) +
          " · " +
          (watching ? "감시 중" : "꺼짐") +
          '</div><p>파일을 저장한 뒤 변경이 멈추면 작업 폴더를 한 번 검사합니다. 실행 중에 다시 저장하면 끝난 뒤 최신 상태를 검사합니다.</p><p class="hint">브라우저를 닫아도 서버가 켜져 있으면 계속 실행됩니다. 서버 재시작 시 꺼집니다. 신뢰하는 프로젝트에서만 켜세요.</p>' +
          error +
          '<button id="toggle" class="primary">' +
          (watching ? "감시 중지" : "감시 시작") +
          "</button>",
      );
      const toggle = $("toggle");
      toggle.onclick = () =>
        perform(toggle, async () => {
          await api(url + "/watch", { enabled: !watching });
          if (!active(toggle)) return;
          close();
          toast(
            watching
              ? "감시를 껐습니다."
              : "다음 저장부터 자동으로 검사합니다.",
          );
          await refresh();
        });
    }
    if (tool === "repeat") {
      popup(
        "반복 검사",
        "<p>" +
          h(project.label) +
          "의 같은 코드를 매번 새 폴더에 복사합니다. 결과가 한 번이라도 달라진 테스트는 ‘결과 변동’ 필터에서 볼 수 있습니다.</p>" +
          '<div class="grid"><label>실행 대상<select id="loopRef"><option value="worktree">작업 폴더</option>' +
          (project.source.head
            ? '<option value="HEAD">최근 커밋</option>'
            : "") +
          '</select></label><label>반복 횟수<select id="times">' +
          [2, 3, 4, 5]
            .map(
              (k) =>
                '<option value="' +
                k +
                '" ' +
                (k === 3 ? "selected" : "") +
                ">" +
                k +
                "회</option>",
            )
            .join("") +
          '</select></label></div><p class="hint">1회라도 실패하면 실패로 표시합니다. 테스트 실행 시간은 전체 회차의 중앙값입니다.</p>' +
          error +
          '<button class="primary" id="loop">' +
          icon("RotateCcw") +
          "반복 실행하기</button>",
      );
      const loop = $("loop");
      loop.onclick = () =>
        perform(loop, () =>
          launch(Number($("times").value), $("loopRef").value),
        );
    }
    if (tool === "draft") await draftTool(url, report);
    if (tool === "locale") await localeTool(url, project);
    if (tool === "perf") await performanceTool(url, project);
  } catch (err) {
    fail(err);
  }
}

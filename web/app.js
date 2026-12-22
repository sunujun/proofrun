import {
  $,
  h as esc,
  icon,
  toast as notify,
  dismissToast,
  popup,
  close,
  copy,
} from "./helpers.js";
import { enhanceChoices, syncChoice, closeChoice } from "./choices.js";
const n = (v) =>
  Number(v).toLocaleString("ko-KR", { maximumFractionDigits: 1 });
const labels = { block: "검증 실패", review: "검토 필요", pass: "검증 통과" };
const scenarios = {
  large: "카드 1,000개",
  desktop: "기본 보드",
  mobile: "모바일",
  "mobile-4Mbps": "모바일 · 4Mbps",
};
const displayDate = (d) =>
  new Date(d).toLocaleString("ko-KR", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
const delta = (m) =>
  m.change === 0
    ? "변화 없음"
    : (m.change > 0 ? "↑ " : "↓ ") + n(Math.abs(m.change)) + "%";
const status = (d) =>
  `<span class="flag ${d.verdict}">${icon({ block: "CircleX", pass: "CircleCheck", review: "CircleAlert" }[d.verdict])}${labels[d.verdict]}</span>`;
let data,
  active = "fcpMs",
  busy = false,
  revision = 0,
  latestId;
async function request(url, opts) {
  let res;
  try {
    res = await fetch(url, opts);
  } catch {
    throw new Error(
      "로컬 서버에 연결할 수 없습니다. 서버를 확인하고 다시 시도하세요.",
    );
  }
  const body = await res.json().catch(() => null);
  if (!res.ok || !body) {
    const error = new Error(
      typeof body?.detail === "string"
        ? body.detail
        : "서버에서 검증 결과를 받아오지 못했습니다.",
    );
    error.status = res.status;
    throw error;
  }
  return body;
}
function clearFeedback() {
  dismissToast();
  $("demoError")?.remove();
}
function retryAfter(error, retry) {
  const note = document.createElement("div");
  note.id = "demoError";
  note.className = "notice";
  note.setAttribute("role", "alert");
  note.innerHTML = `<span>${esc(error.message)}</span><button>다시 시도</button>`;
  note.querySelector("button").onclick = retry;
  $("result").prepend(note);
  note.scrollIntoView({ block: "nearest" });
}
async function load(id) {
  if (busy) return;
  const seq = ++revision;
  clearFeedback();
  try {
    const next = await request("/api/report" + (id ? "?id=" + Number(id) : ""));
    if (seq !== revision) return;
    if (!id) latestId = next.id;
    data = next;
    render();
    if (id || seq > 1) {
      $("result").focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  } catch (error) {
    if (seq !== revision) return;
    if (data) return retryAfter(error, () => load(id));
    const empty = error.status === 404 && !id;
    if (empty) {
      const setup = await request("/api/fold/setup").catch(() => null);
      if (seq !== revision) return;
      if (setup?.missing) {
        const repo = setup.missing === "repository";
        $("result").innerHTML = `<section class="empty"><h1>Fold 검증 데모</h1>
        <p>${repo ? "이 데모에는 별도의 Fold 저장소가 필요합니다. Proofrun 폴더 옆에 fold-workspace를 준비해 주세요." : "Fold 저장소를 찾았습니다. 테스트에 필요한 패키지를 설치해 주세요."}</p>
        <p class="hint">설치를 마친 뒤 아래에서 다시 확인하세요. 일반 프로젝트 검증은 바로 사용할 수 있습니다.</p>
        <div class="setup-actions"><a class="link" href="https://github.com/sunujun/proofrun/blob/main/FOLD-DEMO.md" target="_blank" rel="noopener noreferrer">설치 방법 보기 ↗</a>
        <button class="primary" id="run">설치 확인</button></div></section>`;
        $("run").onclick = async () => {
          const previous = $("run");
          previous.disabled = true;
          await load();
          if (previous.isConnected) previous.disabled = false;
          if (document.querySelector(".setup-actions"))
            notify("Fold 설치가 아직 완료되지 않았습니다.");
          $("run")?.focus({ preventScroll: true });
        };
        return;
      }
    }
    $("result").innerHTML = `<section class="empty"><h1>Fold 칸반 보드</h1>
    <p>${empty ? "첫 검증을 실행하면 가상 스크롤 테스트와 저장된 성능 표본을 함께 볼 수 있습니다." : esc(error.message)}</p>
    <button class="primary" id="run">${empty ? "첫 검증 실행" : "다시 시도"}</button></section>`;
    $("run").onclick = () => (empty ? run("standard", "large") : load());
  }
}
function aggregate(d) {
  const total = d.checks.reduce((sum, c) => sum + c.count, 0);
  const failed = d.checks.reduce((sum, c) => sum + c.failedCount, 0);
  const metrics = Object.fromEntries(d.metrics.map((m) => [m.id, m]));
  const js = metrics.scriptBytes;
  const headline = failed
    ? "가상 스크롤 테스트가 실패했습니다."
    : js.status === "warn" && metrics.fcpMs.change < 0
      ? `첫 화면은 빨라졌지만 JavaScript 전송량은 ${n(js.change)}% 늘었습니다.`
      : d.verdict === "review"
        ? "성능 기준을 초과한 지표가 있습니다."
        : "기능 테스트와 성능 기준을 모두 통과했습니다.";
  return { total, failed, metrics, headline };
}

function render() {
  closeChoice();
  const d = data,
    { total, failed, metrics, headline } = aggregate(d);
  const negative = d.mode === "negative",
    fault = d.checks.find((c) => c.id === "board");
  const desc =
    negative && fault?.rendered
      ? `450개 카드 중 ${fault.rendered}개를 그렸습니다. 통과 기준은 ${fault.limit}개 미만입니다.`
      : negative
        ? "사본에서 화면 밖에 미리 그리는 카드 수를 5개에서 50개로 늘렸습니다."
        : d.advice.action;
  const choices = Object.entries(scenarios)
    .map(
      ([key, text]) =>
        `<option value="${key}" ${d.scenario === key ? "selected" : ""}>${text}</option>`,
    )
    .join("");
  const checks = d.checks
    .map(
      (c) => `<li>
    <span class="${c.passed ? "pass" : "block"}">${icon(c.passed ? "Check" : "CircleX")}</span>
    <span>${esc(c.label)}</span>
    <b>${c.count - c.failedCount}<small> / ${c.count}</small></b>
    </li>`,
    )
    .join("");
  const stats = [
    ["fcpMs", "첫 콘텐츠 표시"],
    ["liveMs", "실시간 연결"],
    ["scriptBytes", "JS 전송량"],
  ]
    .map(([key, name]) => {
      const m = metrics[key],
        size = m.unit === "B";
      return `<button class="stat" data-metric="${key}" aria-pressed="${active === key}">
      <span>${name}</span>
      <strong>${n(m.after / (size ? 1000 : 1))}<small>${size ? "kB" : m.unit}</small></strong>
      <span class="${m.change < 0 ? "pass" : m.status === "warn" ? "review" : ""}">${delta(m)}</span>
    </button>`;
    })
    .join("");

  $("result").innerHTML = `
    ${d.id === latestId ? "" : `<div class="notice">이전 기록 #${d.id}<button id="current">최신 결과 보기</button></div>`}
    <div class="demo-heading">
      <div>
        <div class="demo-title"><h1>Fold 칸반 보드</h1>${status(d)}</div>
        <div class="subtitle">${icon("GitBranch")}가상 스크롤 최적화 <span>·</span> ${negative ? "오류 주입" : "기본 검증"} <span>·</span> #${d.id}</div>
      </div>
      <div class="demo-actions">
        <button id="fault">${icon("FlaskConical")}오류 주입</button>
        <button id="run" class="primary">${icon("Play")}다시 검증</button>
      </div>
    </div>
    <section class="insight">
      <div class="brief"><h2>${headline}</h2><p>${esc(desc)}</p></div>
      <button id="explain" class="link">판정 근거 ${icon("ArrowRight")}</button>
    </section>
    <div class="columns">
      <section class="performance">
        <div class="panel-head">
          <h2>성능 비교</h2>
          <div class="choice">${icon("ChartColumn")}<select aria-label="성능 표본 선택" id="scenario">${choices}</select>${icon("ChevronDown")}</div>
        </div>
        <div class="stats">${stats}</div>
        <div id="graph"></div>
        <div class="chart-foot">
          <span>저장된 표본 · 전후 각 ${d.runs}회 · 중앙값</span>
          <button id="raw" class="link">원자료 보기 ${icon("ArrowRight")}</button>
        </div>
      </section>
      <section class="results">
        <div class="panel-head"><h2>기능 테스트</h2><span class="engine">${icon("Terminal")} Vitest</span></div>
        <div class="testTotal"><strong>${total - failed}</strong> / ${total}
          <span class="${failed ? "block" : "pass"}">${failed ? failed + "개 실패" : "모두 통과"}</span>
        </div>
        <ul>${checks}</ul>
        ${
          d.control
            ? `<button id="control" class="link">오류 주입 시 ${d.control.rendered}개 렌더링 · 기준 초과 ${icon("ArrowRight")}</button>`
            : `<div class="test-note">${icon(failed ? "ShieldAlert" : "ShieldCheck")}${failed ? "사본에서 회귀 오류를 감지했습니다." : "임시 사본에서 테스트를 실행했습니다."}</div>`
        }
      </section>
    </div>
    <footer>
      <span>${icon("Clock3")}${displayDate(d.created)} · ${n(d.elapsedMs / 1000)}초
      <span class="advisor">${d.advice.accepted ? esc(d.advice.model) : "규칙 기반 검토"}</span></span>
      <button id="copy" class="link">${icon("Copy")}결과 복사</button>
    </footer>`;
  enhanceChoices($("result"));
  if ($("current")) $("current").onclick = () => load();

  $("run").onclick = () => run("standard");
  $("fault").onclick = () => {
    popup(
      "회귀 오류 주입",
      '<p>공개 커밋을 임시 폴더에 복사한 뒤 가상 목록의 overscan 값을 5에서 50으로 바꿉니다. 실제 기능 테스트를 다시 실행해 이 변경을 잡아내는지 확인합니다.</p><p>성능 그래프는 원래 커밋의 기록으로 유지됩니다. 실험은 원본 코드나 배포 상태에 영향을 주지 않습니다.</p><button class="primary" id="go">실험 실행</button>',
    );
    $("go").onclick = () => {
      close();
      run("negative");
    };
  };
  $("scenario").onchange = (event) => {
    const select = event.target,
      next = select.value;
    select.value = d.scenario;
    syncChoice(select);
    if (next === d.scenario) return;
    popup(
      "검증 조건 변경",
      `<p>‘${scenarios[next]}’의 저장된 성능 표본을 불러오고 기본 기능 테스트를 다시 실행합니다. 결과는 데모 실행 기록에 추가됩니다.</p><div class="row end"><button id="cancel">취소</button><button class="primary" id="confirm">검증 실행</button></div>`,
    );
    $("cancel").onclick = close;
    $("confirm").onclick = () => {
      close();
      run("standard", next);
    };
  };
  if ($("control"))
    $("control").onclick = () => {
      popup(
        "오류 주입 실험",
        "<h3>정상 코드는 137건 통과, 오류를 넣은 사본은 1건 실패</h3><p>검사가 실제로 문제를 발견하는지 확인하려고 가상 스크롤의 overscan을 5에서 50으로 늘렸습니다. 화면 밖 카드까지 더 많이 그리도록 만든 사본입니다.</p><p>450개 카드 중 " +
          d.control.rendered +
          "개가 DOM에 생성돼 " +
          d.control.limit +
          '개 미만이라는 기준을 어겼습니다. 이 실험의 판정은 검증 실패입니다. 원래 코드와 성능 표본은 그대로 두었습니다.</p><button id="readControl" class="primary">실패 기록 열기</button>',
      );
      $("readControl").onclick = () => {
        close();
        load(d.control.id);
      };
    };
  $("raw").onclick = raw;
  $("explain").onclick = explain;
  $("copy").onclick = () => copyReport();
  document.querySelectorAll("[data-metric]").forEach(
    (b) =>
      (b.onclick = () => {
        active = b.dataset.metric;
        document
          .querySelectorAll("[data-metric]")
          .forEach((t) => t.setAttribute("aria-pressed", String(b === t)));
        chart();
      }),
  );
  chart();
}
function chart() {
  const d = data,
    m = d.metrics.find((x) => x.id === active),
    both = d.samples[active],
    size = m.unit === "B",
    divisor = size ? 1000 : 1,
    unit = size ? "kB" : m.unit;
  const max = Math.max(...both.before, ...both.after) / divisor;
  const tick =
    [
      1, 2, 5, 10, 20, 25, 40, 50, 60, 80, 100, 125, 150, 200, 250, 500, 1000,
    ].find((x) => x * 4 >= max * 1.05) || Math.ceil(max / 4);
  const limit = tick * 4;
  const row = Array.from(
    { length: 5 },
    (_, i) =>
      '<span style="bottom:' + i * 25 + '%"><i>' + n(i * tick) + "</i></span>",
  ).join("");

  const bars = both.before
    .map((before, i) => {
      const after = both.after[i];
      const values = [before, after].map((v) => v / divisor);
      const [old, newValue] = values.map(n);
      return `<div class="pair" role="img" tabindex="0" aria-label="${i + 1}회, 변경 전 ${old}${unit}, 변경 후 ${newValue}${unit}">
      <div class="sample-bar before" style="height:${(values[0] / limit) * 100}%"></div>
      <div class="sample-bar after" style="height:${(values[1] / limit) * 100}%"></div>
      <small>${i + 1}회</small>
      <b>${old} → ${newValue} ${unit}</b>
    </div>`;
    })
    .join("");
  $("graph").innerHTML =
    '<div class="legend"><strong>' +
    m.label +
    " <small>(" +
    unit +
    ')</small></strong><div><span>변경 전</span><span>변경 후</span></div></div><div class="plot sample-plot" role="group" aria-label="' +
    m.label +
    " 중앙값 " +
    n(m.before / divisor) +
    unit +
    "에서 " +
    n(m.after / divisor) +
    unit +
    '"><div class="ticks">' +
    row +
    "</div>" +
    bars +
    "</div>";
}
function explain() {
  const d = data,
    a = d.advice,
    { total, failed, metrics } = aggregate(d),
    js = metrics.scriptBytes;
  popup(
    "판정 근거",
    '<div class="row verdict-row">' +
      status(d) +
      "<small>" +
      n(d.elapsedMs / 1000) +
      "초 소요</small></div><h3>1. 기능 보호</h3><p>" +
      (failed
        ? "전체 " +
          total +
          "개 중 " +
          failed +
          "개가 실패했습니다. 가상 스크롤 테스트는 450개 카드 중 40개 미만을 DOM에 그리는지 확인합니다. 성능 결과와 무관하게 변경을 보류합니다."
        : total +
          "개 테스트가 통과했습니다. 기능 테스트가 하나라도 실패하면 성능 수치와 무관하게 변경을 보류합니다.") +
      "</p><h3>2. 성능 기준</h3><p>여섯 지표 중 중앙값이 5% 넘게 증가한 항목은 직접 확인합니다. JavaScript 전송량은 " +
      n(js.before) +
      "B에서 " +
      n(js.after) +
      "B로 변했습니다. " +
      (d.mode === "negative"
        ? "이 수치는 오류를 주입하기 전 커밋의 기록입니다."
        : "") +
      "</p><h3>3. AI가 고른 다음 점검</h3><p>" +
      esc(a.suggested || "모델을 사용할 수 없어 규칙을 적용했습니다.") +
      '</p><p class="hint">' +
      esc(a.model || "로컬 모델 미사용") +
      " · " +
      (a.accepted ? "검증 규칙과 일치" : "모델 제안 미채택") +
      " · " +
      n(a.elapsedMs / 1000) +
      "초</p><p>모델은 다음 조치 후보 네 개에 순위를 매깁니다. 수치와 판정은 SQL과 Python이 결정합니다.</p>",
  );
}
function raw() {
  const d = data;
  popup(
    "측정 원자료",
    "<p>Chromium · " +
      d.viewport.join(" × ") +
      " · " +
      n(d.cards) +
      "개 카드 · " +
      esc(d.sourceDate) +
      "</p><p>두 버전에서 저장한 각 5개의 성능 표본입니다. 다시 검증하면 이 표본을 재집계하고 기능 테스트를 새로 실행합니다.</p><table><thead><tr><th>중앙값</th><th>변경 전</th><th>변경 후</th><th>증감</th></tr></thead><tbody>" +
      d.metrics
        .map(
          (m) =>
            "<tr><td>" +
            m.label +
            "</td><td>" +
            n(m.before) +
            m.unit +
            "</td><td>" +
            n(m.after) +
            m.unit +
            "</td><td>" +
            delta(m) +
            "</td></tr>",
        )
        .join("") +
      "</tbody></table><h3>개별 표본</h3>" +
      d.metrics
        .map(
          (m) =>
            '<div class="samples"><b>' +
            m.label +
            " (" +
            m.unit +
            ")</b><p>전　" +
            d.samples[m.id].before.map(n).join(" · ") +
            "<br>후　" +
            d.samples[m.id].after.map(n).join(" · ") +
            "</p></div>",
        )
        .join(""),
  );
}
async function copyReport() {
  const d = data,
    { headline, total, failed } = aggregate(d);
  const summary = [
    "Fold 보드 검증 #" + d.id + " · " + d.label + " · " + labels[d.verdict],
    d.mode === "negative" ? "오류 주입 실험 (성능은 원래 표본)" : "기본 검증",
    headline,
    "기능 테스트 " + (total - failed) + "/" + total + " 통과",
    "기록된 성능 표본 전후 5회 중앙값",
    ...d.metrics.map(
      (m) => m.label + " " + n(m.before) + m.unit + " → " + n(m.after) + m.unit,
    ),
    d.advice.action,
  ].join("\n");
  await copy(summary);
}
async function run(mode, scenario = data?.scenario || "large") {
  if (busy) return;
  busy = true;
  revision++;
  clearFeedback();
  closeChoice();
  const button = $("run");
  const original = button.innerHTML;
  const locked = document.querySelectorAll(
    "#run, #fault, #scenario, #current, #history, #control, #raw, #explain, #copy",
  );
  locked.forEach((b) => (b.disabled = true));
  if ($("scenario")) syncChoice($("scenario"));
  button.setAttribute("aria-busy", "true");
  button.innerHTML = icon("RefreshCw") + "검증 중";
  const note = document.createElement("div");
  note.className = "notice";
  note.setAttribute("role", "status");
  note.textContent = `${scenarios[scenario]} · ${mode === "negative" ? "오류 주입 실험" : "기능 테스트와 표본 집계"} 진행 중`;
  button.closest(".demo-heading, .empty").after(note);
  try {
    const result = await request("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Proofrun": "local" },
      body: JSON.stringify({ mode, scenario }),
    });
    data = result;
    latestId = data.id;
    render();
    if (document.activeElement === document.body)
      $("result").focus({ preventScroll: true });
    notify("검증 #" + data.id + " · " + labels[data.verdict]);
  } catch (e) {
    retryAfter(e, () => run(mode, scenario));
  } finally {
    busy = false;
    note.remove();
    locked.forEach((b) => (b.disabled = false));
    button.removeAttribute("aria-busy");
    button.innerHTML = original;
    if ($("scenario")) syncChoice($("scenario"));
  }
}
$("history").onclick = async () => {
  popup(
    "Fold 실행 기록",
    '<div id="demoRecords" aria-busy="true" aria-live="polite"></div>',
  );
  const panel = $("demoRecords");
  const current = () => panel.isConnected && $("modal").open;
  const slow = setTimeout(() => {
    if (current()) panel.textContent = "기록을 불러오는 중입니다.";
  }, 300);
  try {
    const rows = await request("/api/history");
    if (!current()) return;
    if (rows.length) latestId = rows[0].id;
    panel.innerHTML = rows.length
      ? rows
          .map(
            (
              r,
            ) => `<button class="log" data-id="${r.id}" aria-current="${data?.id === r.id}">
    <span><strong>#${r.id}　${esc(r.label)}</strong><small>${displayDate(r.created)} · ${r.mode === "negative" ? "오류 주입" : "기본 검증"}${data?.id === r.id ? " · 보는 중" : ""}</small></span>
    ${status(r)}</button>`,
          )
          .join("")
      : "<p>저장된 기록이 없습니다.</p>";
    for (const b of document.querySelectorAll(".log"))
      b.onclick = () => {
        close();
        load(b.dataset.id);
      };
  } catch (e) {
    if (!current()) return;
    panel.innerHTML = `<p role="alert">${esc(e.message)}</p><button>다시 시도</button>`;
    panel.querySelector("button").onclick = $("history").onclick;
  } finally {
    clearTimeout(slow);
    panel.removeAttribute("aria-busy");
  }
};
$("rules").onclick = () =>
  popup(
    "검증 기준",
    "<h3>기능 테스트</h3><p>Fold 칸반 보드의 고정된 커밋을 임시 폴더에 복사해 Vitest로 검사합니다. 테스트가 하나라도 실패하면 변경을 보류합니다. 오류는 사본에만 주입합니다.</p><h3>성능 비교</h3><p>기존 측정값을 PostgreSQL에서 다시 집계합니다. 여섯 지표 중 하나라도 중앙값이 5% 넘게 늘면 검토를 요청합니다. 5%는 이 데모에서 정한 기준이며 통계적 유의성을 뜻하지 않습니다.</p><h3>점검 제안</h3><p>로컬 모델이 다음 점검 순서를 제안합니다. 서버의 검증 규칙과 맞지 않으면 제안을 사용하지 않습니다. 이 데모에서는 배포를 실행하지 않습니다.</p>",
  );
load();

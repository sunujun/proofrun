import { enhanceChoices, closeChoice } from "./choices.js";
const $ = (q, e = document) => e.querySelector(q);
const h = (x = "") =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const ic = (n) =>
  `<svg class="ic" aria-hidden="true"><use href="/lab-icons.svg#${n}"/></svg>`;
const bt = (n, label, k, cl = "", disabled = false) =>
  `<button type="button" data-act="${h(k)}" class="${cl}" ${
    disabled ? "disabled" : ""
  }>${n ? ic(n) : ""}${h(label)}</button>`;
const makeSelect = (id, label, entries, value) =>
  `<select id="${id}" name="${id}" aria-label="${label}">${entries
    .map(
      ([k, v]) =>
        `<option value="${h(k)}" ${
          String(k) === String(value) ? "selected" : ""
        }>${h(v)}</option>`,
    )
    .join("")}</select>`;
const num = (n) =>
  n == null ? "—" : n.toLocaleString("ko", { maximumFractionDigits: 2 });
const pct = (n) => (n == null ? "—" : num(n) + "%");
// Do not round a value such as 5.001% to the 5% warning threshold.
const delta = (n) =>
  n == null ? "미측정" : (n > 0 ? "+" : "") + String(n) + "%";
const ms = (n) =>
  n == null
    ? "—"
    : n === 0
      ? "0 ms"
      : n < 0.01
        ? "<0.01 ms"
        : n >= 1000
          ? num(n / 1000) + " s"
          : num(n) + " ms";
const dt = (s) =>
  new Date(s)
    .toLocaleString("ko-KR", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    })
    .replace(". ", "/")
    .replace(". ", " ");
const wrap = (head, rows) =>
  `<div class="tableframe"><table><thead><tr>${head
    .map((t) => `<th>${t}</th>`)
    .join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
const block = (title, body, tool = "", c = "") =>
  `<section class="box ${c}"><div class="sec"><h2>${title}</h2>${tool}</div>${body}</section>`;
const empty = (t) => `<div class="nothing">${h(t)}</div>`;
const caption = (title, hint, controls) =>
  `<div class="hgroup"><div><h1>${title}</h1><p>${hint}</p></div><div class="buttons">${controls}</div></div>`;
const metrics = (items) =>
  `<div class="numbers">${items
    .map(
      ([a, b, d = ""]) =>
        `<div><small>${h(a)}</small><strong>${h(b)}</strong><span>${h(
          d,
        )}</span></div>`,
    )
    .join("")}</div>`;
const verdicts = {
  pass: "통과",
  block: "차단",
  review: "검토",
  error: "오류",
  fail: "실패",
};
const status = {
  todo: "대기",
  working: "진행 중",
  checking: "검증 중",
  failed: "수정 필요",
  review: "승인 대기",
  approved: "승인 완료",
};
const tabs = {
  eval: ["FlaskConical", "모델 평가"],
  logs: ["History", "추천 기록"],
  retro: ["ChartSpline", "실패 분석"],
  tasks: ["GitBranch", "에이전트"],
};
const lab = $("#lab"),
  dlg = $("#popup");
let page = "eval",
  meta,
  projects = [],
  projectNames = new Map(),
  run,
  model = "qwen",
  runId = 0,
  filter = "wrong",
  caseFilter = "all",
  casePos = 0,
  origin = "all",
  focusProj,
  days = 7,
  rec,
  tasks,
  taskFilter = "all",
  generation = 0,
  routeKey = 0,
  pendingRead,
  projectRefresh = 0,
  lost = false,
  wait,
  tipTimeout;
const modelName = (k) => meta.models.find((x) => x.id === k)?.name || k;
const projectName = (k) => projectNames.get(k) || "등록 해제";
const onGoing = () => meta?.runs?.find((r) => r.status === "running");
const projectOptions = () => projects.map((x) => [x.key, projectName(x.key)]);
function setProjects(rows) {
  projects = rows;
  // Sibling worktrees can each contain a package named "app". Distinguish
  // them in the picker and confirmation before executing any project code.
  const counts = new Map();
  for (const { label } of rows) counts.set(label, (counts.get(label) || 0) + 1);
  projectNames = new Map(
    rows.map(({ label, key, path }) => [
      key,
      counts.get(label) > 1 ? label + " · " + (path || key) : label,
    ]),
  );
}
function syncFlowLinks() {
  const selected = taskFilter === "all" ? null : taskFilter;
  for (const [tab, key] of [
    ["tasks", selected],
    ["retro", focusProj],
  ]) {
    const hash = "#" + tab + (key ? "/" + encodeURIComponent(key) : "");
    $(`[data-tab="${tab}"]`).href = hash;
    if (page === tab && location.hash !== hash)
      history.replaceState(history.state, "", hash);
  }
  const tree = page === "retro" ? focusProj : selected;
  $("#orcaLink").href =
    "/orca.html" + (tree ? "?tree=" + encodeURIComponent(tree) : "");
}
function tip(t) {
  const el = $("#notice");
  (dlg.open ? $(".end", dlg) : document.body).append(el);
  el.textContent = t;
  el.hidden = false;
  clearTimeout(tipTimeout);
  if (!dlg.open) tipTimeout = setTimeout(() => (el.hidden = true), 4600);
}
function fail(e) {
  if (e.name === "AbortError") return;
  tip(e.message || "서버와 연결할 수 없습니다.");
  if (e.status === 409 || e.status === 404) load();
}
function resetPopup() {
  closeChoice();
  const n = $("#notice");
  if (dlg.contains(n)) {
    n.hidden = true;
    document.body.append(n);
  }
}
dlg.onclose = resetPopup;
function dismissPopup() {
  const form = $("#popupForm");
  if (form?.hasAttribute("aria-busy")) return;
  if (form?.backToDraft) form.backToDraft();
  else dlg.close();
}
dlg.oncancel = (e) => {
  e.preventDefault();
  dismissPopup();
};
async function api(path, body) {
  const view = routeKey;
  const res = await fetch(
    "/api/" + path,
    body === undefined
      ? { signal: pendingRead?.signal }
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Proofrun": "local",
          },
          body: JSON.stringify(body),
        },
  );
  const r = await res.json().catch(() => ({}));
  if (view !== routeKey) throw new DOMException("Tab changed", "AbortError");
  if (res.status === 422 && r.detail?.[0]?.loc?.includes("files"))
    throw Error(
      "담당 파일에는 프로젝트 안의 상대 경로를 한 줄에 하나씩 입력하세요.",
    );
  if (res.ok && body !== undefined) $("#notice").hidden = true;
  if (!res.ok)
    throw Object.assign(
      Error(
        typeof r.detail === "string"
          ? r.detail
          : "요청을 처리하지 못했습니다. 입력 값과 실행 환경을 확인하세요.",
      ),
      { status: res.status },
    );
  return r;
}
function modal(t, content, ok, cb, other = "") {
  resetPopup();
  dlg.innerHTML = `<form id="popupForm"><div class="sec"><h2 id="dlgTitle">${h(
    t,
  )}</h2><button class="flat" data-act="close" type="button" aria-label="닫기">${ic(
    "X",
  )}</button></div>${content}<div class="end">${other}${bt(
    "",
    "취소",
    "close",
    "flat",
  )}<button class="primary" type="submit">${h(ok)}</button></div></form>`;
  enhanceChoices(dlg);
  if (!dlg.open) dlg.showModal();
  $("#popupForm").onsubmit = async (e) => {
    e.preventDefault();
    const form = e.target;
    if (form.hasAttribute("aria-busy")) return;
    form.setAttribute("aria-busy", "true");
    const data = new FormData(form);
    const controls = [
      ...form.querySelectorAll(":is(button,input,textarea):enabled"),
    ];
    for (const button of controls) button.disabled = true;
    try {
      await cb(data);
      if (dlg.open && e.target.isConnected) dlg.close();
    } catch (e) {
      fail(e);
    } finally {
      form.removeAttribute("aria-busy");
      for (const button of controls) button.disabled = false;
    }
  };
}
// Keep keyboard focus on the selected control after a filter or model change.
function replaceContent(root, html) {
  const active = document.activeElement;
  const focused = root.contains(active)
    ? active.id
      ? "#" + CSS.escape(active.id)
      : active.dataset.act
        ? '[data-act="' + CSS.escape(active.dataset.act) + '"]'
        : null
    : null;
  if (!dlg.open) closeChoice();
  root.innerHTML = html;
  if (root.id === "cases" || root.id === "checks") {
    const labels = [...root.querySelectorAll("th")].map((x) => x.textContent);
    for (const row of root.querySelectorAll("tbody tr")) {
      for (const cell of row.cells) cell.dataset.label = labels[cell.cellIndex];
    }
  }
  enhanceChoices(root);
  if (focused) $(focused, root)?.focus({ preventScroll: true });
}
function paint(html) {
  replaceContent(lab, html);
}
function polling(delay = 1250) {
  clearTimeout(wait);
  if ((page === "eval" && onGoing()) || page === "tasks")
    wait = setTimeout(() => load(true), delay);
}
function pinRun(id) {
  const hash = "#eval/" + id;
  history.replaceState(history.state, "", hash);
  $('[data-tab="eval"]').href = hash;
}
async function refreshEval(g, quiet) {
  // Poll the active batch only, even when a historical result is selected.
  const current = onGoing();
  if (quiet && current) {
    const status = await api("lab/runs/" + current.id + "/progress");
    if (g !== generation) return;
    if (status.status === "running") {
      Object.assign(current, status);
      updateProgress();
      return;
    }
  }
  const data = await api("lab?section=eval");
  if (g !== generation) return;
  // A CLI link identifies one saved evaluation, even after it ages out
  // of the recent list. Never substitute the latest result for a missing ID.
  const linked = location.hash.startsWith("#eval/");
  const id = linked
    ? Number(location.hash.slice(6))
    : data.runs.find((x) => x.id === runId)?.id || data.runs[0]?.id;
  if (
    linked &&
    (!/^#eval\/[1-9]\d*$/.test(location.hash) || !Number.isSafeInteger(id))
  )
    throw Error("평가 기록 번호를 확인하세요.");
  const sameRecord = run?.id === id;
  const selected = !id
    ? null
    : sameRecord && run.status !== "running"
      ? run
      : await api("lab/runs/" + id);
  if (g !== generation) return;
  if (linked && !data.runs.some((entry) => entry.id === id))
    data.runs.push(selected);
  meta = data;
  run = selected;
  runId = id;
  if (!sameRecord) filter = run?.scope === "evidence" ? "all" : "wrong";
  if (run?.results.length && !run.results.some((v) => v.model === model))
    model = run.results[0].model;
  assessment(sameRecord);
}
async function refreshFlow(g, quiet) {
  const refreshProjects = !quiet || Date.now() - projectRefresh > 30000;
  const [p, j] = await Promise.all([
    refreshProjects ? api("projects") : null,
    page === "tasks"
      ? api(
          "flow/tasks" +
            (quiet && tasks?.revision
              ? "?since=" + encodeURIComponent(tasks.revision)
              : ""),
        )
      : null,
  ]);
  if (g !== generation) return;
  if (p) projectRefresh = Date.now();
  const changedProjects =
    p && JSON.stringify(p.projects) !== JSON.stringify(projects);
  if (p && changedProjects) setProjects(p.projects);
  if (taskFilter !== "all" && !projectNames.has(taskFilter)) {
    if (page === "tasks")
      tip("연결된 작업 폴더가 없어 모든 프로젝트를 표시합니다.");
    taskFilter = "all";
  }
  if (page === "tasks" && taskFilter !== "all") focusProj = taskFilter;
  if (!projectNames.has(focusProj)) {
    if (page === "retro" && focusProj)
      tip("등록이 해제된 프로젝트입니다. 현재 선택을 확인하세요.");
    let previous;
    try {
      previous =
        sessionStorage.getItem("proof.activeProject") ||
        localStorage.getItem("proof.project");
    } catch {}
    focusProj =
      projects.find((x) => x.key === previous)?.key ?? projects[0]?.key;
  }
  syncFlowLinks();
  if (page === "retro") {
    const v = focusProj
      ? await api("flow/retro/" + focusProj + "?days=" + days)
      : null;
    if (g !== generation) return;
    rec = v;
    retro();
    return;
  }
  const changed = !j.unchanged && JSON.stringify(j) !== JSON.stringify(tasks);
  if (!j.unchanged) tasks = j;
  if (!quiet || changed || changedProjects) taskView();
}
async function load(quiet = false) {
  clearTimeout(wait);
  if (quiet && document.hidden) return polling(3500);
  const g = ++generation;
  pendingRead?.abort();
  pendingRead = new AbortController();
  if (!quiet) lab.setAttribute("aria-busy", "true");
  // Leave both filters usable, but never copy or analyse the previous report
  // while a new project or time range is selected.
  if (page === "retro" && $("#retroProject")) {
    $("[data-act=copy]").disabled = true;
    $("[data-act=insight]").disabled = true;
    for (const section of lab.querySelectorAll(".numbers, .box"))
      section.inert = true;
  }
  try {
    if (page === "eval") await refreshEval(g, quiet);
    else if (page === "logs") {
      const data = await api("lab?section=logs");
      if (g !== generation) return;
      meta = data;
      logs();
    } else await refreshFlow(g, quiet);
    if (g !== generation) return;
    lost = false;
    polling(
      page === "tasks"
        ? tasks.tasks.some((x) => x.status === "checking")
          ? 1100
          : 5500
        : 1250,
    );
  } catch (e) {
    if (g !== generation || e.name === "AbortError") return;
    if (!quiet) {
      paint(
        block(
          "기록을 열 수 없습니다",
          "<p>" + h(e.message) + "</p>",
          (page === "eval" && location.hash.startsWith("#eval/")
            ? '<a class="run-link" href="#eval">최근 평가 열기</a>'
            : "") + bt("RefreshCw", "다시 시도", "reload"),
        ),
      );
    } else {
      if (!lost) tip("상태를 확인하지 못했습니다. 잠시 후 다시 연결합니다.");
      lost = true;
      polling(5000);
    }
  } finally {
    if (g === generation) {
      lab.inert = false;
      lab.removeAttribute("aria-busy");
    }
  }
}
function route() {
  ++routeKey;
  lost = false;
  closeChoice();
  lab.inert = true;
  $("#notice").hidden = true;
  const [tab, key] = location.hash.slice(1).split("/");
  page = Object.hasOwn(tabs, tab) ? tab : "eval";
  if (page === "eval") runId = 0;
  if (page === "tasks") taskFilter = key || "all";
  if (page === "retro" && key) focusProj = taskFilter = key;
  document.title = tabs[page][1] + " · Proofrun";
  if (!$("#tabs a"))
    $("#tabs").innerHTML = Object.entries(tabs)
      .map(
        ([k, [n, l]]) =>
          `<a data-tab="${k}" href="#${k}" ${
            page === k ? 'aria-current="page"' : ""
          }>${ic(n)}${l}</a>`,
      )
      .join("");
  for (const link of document.querySelectorAll("#tabs a")) {
    if (link.dataset.tab === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (page === "eval")
    $('[data-tab="eval"]').href = key ? location.hash : "#eval";
  if (dlg.open) dlg.close();
  window.scrollTo(0, 0);
  load();
}
function updateProgress() {
  const r = onGoing();
  if (!r || !$("#progress")) return;
  const box = $("#progress");
  if (!$(".fraction", box))
    box.innerHTML =
      ic("Cpu") +
      '<b></b><progress aria-label="평가 진행률"></progress><span class="fraction"></span>' +
      bt("CircleStop", "중지", "stop:" + r.id, "flat");
  const progress = $("progress", box);
  progress.max = r.total;
  progress.value = r.progress;
  const current = r.models[Math.floor(r.progress / r.size)];
  $("b", box).textContent =
    "#" +
    r.id +
    " · " +
    (r.canceling
      ? "중지 요청 중"
      : current
        ? modelName(current)
        : "결과 저장 중");
  $(".fraction", box).textContent = r.progress + " / " + r.total;
  $("button", box).disabled = !!r.canceling;
}
const result = () => run?.results.find((r) => r.model === model);
function assessment(preserve = true) {
  const expanded = preserve && $(".info")?.open;
  const r = result();
  const evidence = run?.scope === "evidence";
  const picker = meta.runs.length
    ? makeSelect(
        "runPick",
        "평가 기록",
        meta.runs.map((x) => [
          x.id,
          `#${x.id} · ${dt(x.created)} · ${
            x.scope === "evidence" ? "실제 검증 " : ""
          }${x.size}건${x.status === "error" ? " · 중단" : ""}`,
        ]),
        runId,
      )
    : "";
  const c = run?.cases.filter((x) => x.custom).length || 0;
  const comparisons = run?.results
    .map(
      (x) =>
        `<button class="compare ${
          x.model === model ? "picked" : ""
        }" data-act="pick:${x.model}" aria-pressed="${
          x.model === model
        }"><strong>${modelName(
          x.model,
        )}</strong><span class="track"><i style="width:${
          x.accuracy
        }%"></i></span><b>${pct(x.accuracy)}</b><span>${num(
          x.macroF1,
        )}</span><span>${ms(x.avgMs)}</span></button>`,
    )
    .join("");
  const expl = evidence
    ? '<p class="footnote">Flow와 Orca에서 가져온 검증 기록입니다. 측정하지 않은 성능 지표는 미측정으로 표시합니다. 이 기록은 평가 예제에 추가되지 않습니다.</p>'
    : '<p class="footnote">기본 예제는 규칙과 같은 기준으로 정답을 정한 합성 데이터입니다. 개인 예제와 수정한 정답은 직접 지정한 기준을 따릅니다. Qwen3 두 설정은 같은 모델을 쓰며 지시문과 입력 구성이 다릅니다.</p>';
  const title = caption(
    "모델 평가",
    "같은 검사 결과를 보고 어떤 항목을 먼저 확인하라고 추천하는지 비교합니다.",
    picker + bt("Play", "평가 실행", "start", "primary", !!onGoing()),
  );
  paint(
    title +
      (onGoing() ? '<div id="progress"></div>' : "") +
      (run?.error ? `<div class="alarm">${h(run.error)}</div>` : "") +
      (r
        ? `<div class="pair">${block(
            "추천 정확도",
            `<div class="chart"><div class="compare key"><span>평가 방식</span><span></span><span>정확도</span><span>Macro F1</span><span>평균 시간</span></div>${comparisons}</div>${expl}`,
            evidence
              ? `<small>실제 검증 ${run.size}건</small>`
              : `<small>기본 ${run.size - c}건 · 개인 ${c}건</small>`,
            "compareBox",
          )}
 ${block(
   modelName(model),
   `<div class="detailTitle"><strong>${pct(r.accuracy)}</strong><span>${
     r.correct
   } / ${r.size}건 일치</span></div>${wrap(
     ["추천 항목", "정밀도", "재현율", "F1"],
     r.classes
       .map(
         (x) =>
           `<tr><td>${meta.labels[x.id]}</td><td>${num(
             x.predicted === 0 ? null : x.precision,
           )}</td><td>${num(x.support === 0 ? null : x.recall)}</td><td>${num(
             x.support + x.predicted === 0 ? null : x.f1,
           )}</td></tr>`,
       )
       .join(""),
   )}<p class="footnote">${
     r.tokens != null ? "입력 " + num(r.tokens) + " 토큰 · " : ""
   }분류 시간 합계 ${ms(r.totalMs)}</p>`,
   `<small>단위 %</small>`,
   "scores",
 )}</div>
 <details class="info"><summary>평가 방법과 혼동행렬</summary><p>${h(
   meta.models.find((m) => m.id === model)?.description,
 )} 정밀도는 이 항목을 추천한 사례 중 맞힌 비율, 재현율은 이 항목이 정답인 사례 중 맞힌 비율입니다. 분모가 0인 지표는 —로 표시합니다. Macro F1은 등장한 항목별 F1의 평균입니다.</p><p>행은 기대 결과, 열은 실제 추천입니다. 분류 시간에서 모델 로드와 저장 시간은 제외합니다. Qwen3는 선택지 순서를 바꿔 4회 점수화하고 입력 토큰을 합산합니다.</p>
 ${wrap(
   ["기대 ↓ / 추천 →", ...Object.values(meta.labels)],
   Object.keys(meta.labels)
     .map(
       (k) =>
         `<tr><td>${meta.labels[k]}</td>${Object.keys(meta.labels)
           .map(
             (z) =>
               `<td class="${
                 k === z ? "yes" : r.confusion[k][z] ? "no" : ""
               }">${r.confusion[k][z]}</td>`,
           )
           .join("")}</tr>`,
     )
     .join(""),
 )}</details><div id="checks"></div>`
        : block(
            run?.status === "running"
              ? "선택한 예제를 평가하고 있습니다"
              : "같은 입력으로 비교하기",
            run?.status === "running"
              ? "<p>현재 실행의 비교 결과는 평가가 끝나면 표시됩니다. 진행 중에도 다른 평가 기록을 열어볼 수 있습니다.</p>"
              : `<p>평가 실행에서 방식을 고르세요. 기본 예제 12건으로 빠르게 시작하거나 개인 예제만 비교할 수 있습니다.</p>${expl}`,
          )) +
      `<div id="cases"></div>`,
  );
  updateProgress();
  if (expanded && $(".info")) $(".info").open = true;
  if (r) checks();
  cases();
}
function caseTitle(row) {
  if (run.scope !== "evidence") return h(row.title);
  if (/^[a-f0-9]{16}$/i.test(row.orca))
    return `<a class="run-link" href="/orca.html?run=${
      row.orca
    }" title="Orca 통합 검사 · ${row.orca}">Orca 통합 검사 · ${row.orca.slice(
      0,
      8,
    )} ${ic("ArrowUpRight")}</a>`;
  return runLink(row.project, row.run, "프로젝트 실행 ") || h(row.title);
}
function checks() {
  const r = result(),
    a = run.cases
      .map((v, i) => [v, r.predictions[i]])
      .filter(
        ([v, w]) =>
          filter === "all" ||
          (filter === "wrong"
            ? v.expected !== w.choice
            : filter === v.expected),
      );
  replaceContent(
    $("#checks"),
    block(
      "추천 결과",
      `<div class="sheet">${
        a.length
          ? wrap(
              [
                run.scope === "evidence" ? "검증 기록" : "예제",
                "기능 검사",
                "JS 전송량",
                "응답 시간",
                "기대 결과",
                modelName(model),
                "시간",
              ],
              a
                .map(
                  ([v, w]) =>
                    `<tr><td>${caseTitle(v)}</td><td>${
                      v.failed ? "실패" : "통과"
                    }</td><td>${delta(v.js)}</td><td>${delta(
                      v.latency,
                    )}</td><td>${meta.labels[v.expected]}</td><td class="${
                      v.expected === w.choice ? "yes" : "no"
                    }">${ic(v.expected === w.choice ? "Check" : "X")} ${
                      meta.labels[w.choice]
                    }</td><td>${ms(w.ms)}</td></tr>`,
                )
                .join(""),
            )
          : empty(
              filter === "wrong"
                ? "모든 추천이 기대 결과와 일치합니다. 전체 결과는 위에서 ‘전체’를 선택하세요."
                : "이 항목을 기대한 예제가 없습니다.",
            )
      }</div>`,
      makeSelect(
        "mistakes",
        "표시할 결과",
        [
          ["wrong", `오답만 (${r.size - r.correct})`],
          ["all", `전체 (${r.size})`],
          ...Object.entries(meta.labels).map(([k, t]) => [k, "기대 · " + t]),
        ],
        filter,
      ),
    ),
  );
}
function cases() {
  const a = meta.cases.filter((x) => caseFilter === "all" || x.custom);
  casePos = Math.min(
    Math.max(0, casePos),
    Math.max(0, Math.ceil(a.length / 10) - 1),
  );
  replaceContent(
    $("#cases"),
    block(
      "평가 예제",
      `<p>기대 결과를 수정하면 다음 평가에 반영됩니다. 지난 기록은 실행 당시의 기준을 유지합니다.</p>${
        a.length
          ? wrap(
              ["예제", "기능 검사", "JS 전송량", "응답 시간", "기대 결과", ""],
              a
                .slice(casePos * 10, casePos * 10 + 10)
                .map(
                  (v) =>
                    `<tr><td>${h(v.title)}${
                      v.custom ? " · 개인" : ""
                    }</td><td>${v.failed ? "실패" : "통과"}</td><td>${delta(
                      v.js,
                    )}</td><td>${delta(v.latency)}</td><td>${
                      meta.labels[v.expected]
                    }</td><td>${bt(
                      "Pencil",
                      "수정",
                      "edit:" + v.id,
                      "flat",
                    )}</td></tr>`,
                )
                .join(""),
            )
          : empty("개인 예제를 추가해 보세요.")
      }${
        a.length > 10
          ? `<div class="pager">${bt(
              "ChevronLeft",
              "이전",
              "prev",
              "flat",
              !casePos,
            )} ${casePos + 1} / ${Math.ceil(a.length / 10)} ${bt(
              "ChevronRight",
              "다음",
              "next",
              "flat",
              casePos * 10 + 10 >= a.length,
            )}</div>`
          : ""
      }`,
      `<div class="buttons">${makeSelect(
        "caseSelect",
        "예제 범위",
        [
          ["all", "전체 " + meta.cases.length + "건"],
          ["custom", "개인 예제"],
        ],
        caseFilter,
      )}${bt("Plus", "예제 추가", "newCase")}</div>`,
    ),
  );
}

const field = (t, control) =>
  `<label class="fld"><span>${t}</span>${control}</label>`;
function start() {
  const size = meta.cases.filter((x) => x.custom).length;
  const options = [
    ["quick", "빠른 평가 · 기본 12건"],
    ["all", "전체 평가 · 기본 100건"],
  ];
  if (size) options.push(["custom", "개인 예제만 · " + size + "건"]);
  modal(
    "평가 실행",
    field("예제 범위", makeSelect("scope", "예제 범위", options, "quick")) +
      `<p>빠른 평가와 전체 평가에는 개인 예제 ${size}건도 포함됩니다.</p>
 ${meta.models
   .map(
     (m) =>
       `<label class="opt"><input type="checkbox" name="models" value="${
         m.id
       }" ${m.available ? "checked" : "disabled"}><span><b>${h(m.name)}${
         m.available ? "" : " · 모델 설치 필요"
       }</b><small>${h(m.description)}</small></span></label>`,
   )
   .join("")}
 <p>Qwen3는 이 Mac에서 실행됩니다. 창을 닫아도 로컬 서버가 켜져 있으면 평가가 계속됩니다.</p>`,
    "평가 시작",
    async (f) => {
      const models = f.getAll("models");
      if (!models.length) throw Error("한 가지 이상 선택하세요.");
      pinRun((await api("lab/run", { scope: f.get("scope"), models })).id);
      model = models[0];
      filter = "wrong";
      await load();
    },
  );
}
function editCase(v) {
  modal(
    v ? "기대 결과 수정" : "개인 예제 추가",
    (v
      ? `<p>${h(v.title)} · 기능 검사 ${
          v.failed ? "실패" : "통과"
        } · JS ${delta(v.js)} · 응답 ${delta(v.latency)}</p>`
      : field(
          "예제 이름",
          '<input name="title" required maxlength="80" placeholder="예를 들어 파일 첨부 후 목록 갱신">',
        ) +
        field(
          "기능 검사",
          makeSelect(
            "failed",
            "기능 검사",
            [
              ["0", "통과"],
              ["1", "실패"],
            ],
            "0",
          ),
        ) +
        `<div class="cols">${["js", "latency"]
          .map((k, i) =>
            field(
              (i ? "응답 시간" : "JS 전송량") + " 변화율 (%)",
              `<input type="number" step="any" min="-100" max="10000" name="${k}" required value="0">`,
            ),
          )
          .join(
            "",
          )}</div><p>이전 값 대비 증가율을 적으세요. 5%를 넘으면 기본 규칙에서 경고합니다.</p>`) +
      field(
        "가장 먼저 확인할 항목",
        makeSelect(
          "expected",
          "기대 결과",
          Object.entries(meta.labels),
          v?.expected || "confirm",
        ),
      ) +
      "<p>저장한 답은 다음 평가부터 적용됩니다. 실제 검사 판정은 바뀌지 않습니다.</p>",
    "저장",
    async (f) => {
      const expected = f.get("expected");
      if (!v && !f.get("title").trim()) throw Error("예제 이름을 입력하세요.");
      if (v) await api("lab/cases/" + v.id, { expected, previous: v.expected });
      else
        await api("lab/cases", {
          expected,
          title: f.get("title"),
          failed: f.get("failed") === "1",
          js: +f.get("js"),
          latency: +f.get("latency"),
        });
      caseFilter = v && !v.custom ? "all" : "custom";
      if (!v)
        casePos = Math.floor(meta.cases.filter((x) => x.custom).length / 10);
      else if (v.custom && caseFilter === "custom")
        casePos = Math.max(
          0,
          Math.floor(
            meta.cases.filter((x) => x.custom).findIndex((x) => x.id === v.id) /
              10,
          ),
        );
      await load();
      $("#cases")?.scrollIntoView({ block: "nearest" });
    },
    v?.custom ? bt("Trash2", "예제 삭제", "removeCase:" + v.id, "red") : "",
  );
}
function runLink(project, id, prefix = "") {
  if (!project || !Number.isSafeInteger(id) || id < 1) return "";
  return `<a class="run-link" href="/#run/${encodeURIComponent(
    project,
  )}/${id}" aria-label="검증 #${id} 결과 열기">${prefix}#${id} ${ic(
    "ArrowUpRight",
  )}</a>`;
}
function logs() {
  const a = meta.logs.filter((x) => origin === "all" || origin === x.source);
  const b = a.filter((x) => x.model && !x.cached);
  const times = b.filter((x) => x.elapsedMs != null);
  paint(
    caption(
      "추천 기록",
      "최근 프로젝트와 Fold 검증 데모에서 실제로 사용한 안내를 모았습니다.",
      makeSelect(
        "origin",
        "기록 종류",
        [
          ["all", "모든 기록"],
          ["project", "프로젝트"],
          ["fold", "Fold 검증 데모"],
        ],
        origin,
      ) + bt("RefreshCw", "새로고침", "reload"),
    ) +
      metrics([
        ["검사 기록", a.length + "건", "최근 최대 100건"],
        [
          "모델 결과 사용",
          a.filter((x) => x.accepted).length + "건",
          "캐시 포함",
        ],
        [
          "캐시 재사용",
          a.filter((x) => x.cached).length + "건",
          "새 추론 없음",
        ],
        [
          "평균 호출 시간",
          times.length
            ? ms(times.reduce((s, x) => s + x.elapsedMs, 0) / times.length)
            : "—",
          "시간이 기록된 " + times.length + "건",
        ],
      ]) +
      block(
        "실행별 추천",
        a.length
          ? `<div class="records">${a
              .map(
                (x) =>
                  `<div><div><strong>${x.source === "fold" ? "Fold · " : ""}${h(
                    x.label,
                  )}</strong><small>${
                    x.source === "project"
                      ? runLink(x.project, x.id)
                      : "#" + x.id
                  } · ${dt(x.created)}</small></div><span class="${
                    x.verdict
                  }">${verdicts[x.verdict] || "기타"}</span><div><strong>${
                    meta.labels[x.choice] || "모델 선택 없음"
                  } <small>${
                    x.accepted ? "모델 추천 채택" : "기본 규칙 적용"
                  }</small></strong><p>${h(x.action)}</p></div><div>${h(
                    x.model || "규칙",
                  )}<small>${
                    x.cached ? "캐시 재사용" : ms(x.elapsedMs)
                  }</small></div></div>`,
              )
              .join("")}</div>`
          : empty("프로젝트를 검증하면 추천 기록이 표시됩니다."),
      ),
  );
}
function noProject() {
  return `<div class="nothing"><a class="yes" href="/">프로젝트를 먼저 등록하세요 ${ic(
    "ArrowUpRight",
  )}</a></div>`;
}
function retro() {
  const c = caption(
    "실패 분석과 회고",
    "같은 기간의 이전 기록과 비교하고 반복되는 실패를 추적합니다.",
    rec
      ? makeSelect("retroProject", "프로젝트", projectOptions(), focusProj) +
          makeSelect(
            "days",
            "비교 기간",
            [7, 14, 30, 90].map((x) => [x, "최근 " + x + "일"]),
            days,
          ) +
          bt("Copy", "회고 복사", "copy")
      : "",
  );
  if (!rec) return paint(c + noProject());
  const r = rec,
    prev = r.previous,
    peak = Math.max(1, ...r.trend.map((v) => v.durationMs));
  const head = metrics([
    ["검증 실행", r.total + "회", "이전 " + prev.total + "회"],
    ["통과율", pct(r.passRate), "이전 " + pct(prev.passRate)],
    ["검증 시간 중앙값", ms(r.medianMs), "이전 " + ms(prev.medianMs)],
    ["차단 · 검토", r.block + " · " + r.review, "실행 오류 " + r.error + "건"],
  ]);
  paint(
    c +
      head +
      block(
        "검증 시간",
        r.total
          ? `<div class="trend" role="group" aria-label="검증 기록, 좌우 방향키로 이동">${r.trend
              .map(
                (v) =>
                  `<button tabindex="-1" class="${
                    v.verdict
                  }" style="--height:${Math.max(
                    6,
                    (94 * v.durationMs) / peak,
                  )}%" data-act="bar:${v.id}" title="#${v.id} · ${dt(
                    v.created,
                  )} · ${ms(v.durationMs)}" aria-label="실행 ${
                    v.id
                  } 상세"></button>`,
              )
              .join("")}</div><p id="barInfo"></p>`
          : empty("이 기간에 실행한 검사가 없습니다."),
        "<small>최근 최대 100회 · 왼쪽부터 시간순</small>",
      ) +
      block(
        "다음 점검",
        `<div id="advice">${r.actions
          .map((t) => `<p>${h(t)}</p>`)
          .join("")}</div>`,
        bt("Cpu", "로컬 모델 추천", "insight", "", !r.total),
      ) +
      block(
        "반복 실패와 해결 여부",
        r.failures.length
          ? `<div class="failList">${r.failures
              .map(
                (x) =>
                  `<div><strong>${h(x.name)}</strong><span class="${
                    x.resolved ? "yes" : "no"
                  }">${x.resolved ? "이후 통과" : "확인 필요"} · 실패 ${
                    x.count
                  }회</span><small>${h(
                    x.branch ? x.branch + " · " + x.ref : x.ref,
                  )} · ${h(x.file)} · ${runLink(r.project, x.latestRun)}${
                    x.unstable ? " · 결과 불안정" : ""
                  }</small><p>${h(x.reason)}</p><p>${h(x.hint)}</p></div>`,
              )
              .join("")}</div>`
          : empty(
              r.total
                ? "이 기간에는 실패한 테스트가 없습니다."
                : "프로젝트 검증 후 분석할 수 있습니다.",
            ),
      ),
  );
  if (r.total && r.trend.length) {
    const trend = $(".trend");
    bar(r.trend.at(-1).id);
    trend.scrollLeft = trend.scrollWidth;
    trend.onkeydown = (e) => {
      const dest = {
        ArrowLeft: e.target.previousElementSibling,
        ArrowRight: e.target.nextElementSibling,
        Home: trend.firstElementChild,
        End: trend.lastElementChild,
      };
      if (!Object.hasOwn(dest, e.key)) return;
      e.preventDefault();
      const button = dest[e.key];
      if (button) {
        button.focus();
        button.click();
      }
    };
  }
}
function bar(id) {
  const v = rec.trend.find((x) => x.id === +id);
  const old = $(".trend button[aria-current]"),
    current = $(`[data-act="bar:${v.id}"]`);
  if (old) {
    old.removeAttribute("aria-current");
    old.tabIndex = -1;
  }
  current.setAttribute("aria-current", "true");
  current.tabIndex = 0;
  $("#barInfo").innerHTML =
    runLink(rec.project, v.id) +
    h(
      `　${dt(v.created)}　${ms(v.durationMs)}　${
        verdicts[v.verdict] || v.verdict
      } · 실패 ${v.failed}건 · 불안정 ${v.unstable}건`,
    );
}
function taskView() {
  const expanded = [...lab.querySelectorAll(".job details[open]")].map(
    (el) => el.closest(".job").dataset.id,
  );
  const all = tasks.tasks,
    a = all.filter((x) => taskFilter === "all" || x.project === taskFilter),
    usage = a.filter((x) => x.tokens != null),
    costs = a.filter((x) => x.costUsd != null);
  const title = caption(
    "에이전트 작업",
    "맡긴 변경 사항을 기록하고, 같은 파일을 건드리는 작업과 검증 결과를 확인합니다.",
    projects.length
      ? makeSelect(
          "taskProject",
          "작업 프로젝트",
          [["all", "모든 프로젝트"], ...projectOptions()],
          taskFilter,
        ) + bt("Plus", "작업 등록", "newTask", "primary")
      : "",
  );
  if (!projects.length) return paint(title + noProject());
  const totals = metrics([
    [
      "진행 중",
      a.filter((x) => ["working", "checking"].includes(x.status)).length + "건",
      "전체 " + a.length + "건",
    ],
    [
      "승인 대기",
      a.filter((x) => x.status === "review").length + "건",
      "승인 완료 " + a.filter((x) => x.status === "approved").length + "건",
    ],
    [
      "보고된 토큰",
      usage.length ? num(usage.reduce((s, x) => s + x.tokens, 0)) : "—",
      usage.length + "건 입력",
    ],
    [
      "보고된 비용",
      costs.length
        ? "$" +
          costs
            .reduce((s, x) => s + x.costUsd, 0)
            .toLocaleString("en", { maximumFractionDigits: 6 })
        : "—",
      costs.length + "건 입력",
    ],
  ]);
  const overlap = tasks.overlaps.filter((x) =>
    x.tasks.some((id) => a.some((t) => id === t.id)),
  );
  paint(
    title +
      totals +
      (overlap.length
        ? `<div class="alarm">같은 저장소에서 겹치는 파일 ${
            overlap.length
          }개${overlap
            .map((o) => `<p>${h(o.file)} · #${o.tasks.join(", #")}</p>`)
            .join("")}</div>`
        : "") +
      block(
        "작업 목록",
        a.length
          ? `<div class="jobs">${a
              .map(
                (x) => `<div class="job" data-id="${
                  x.id
                }"><div class="jobTop"><span class="state ${x.status}">${
                  status[x.status]
                }</span><strong>#${x.id}　${h(x.label)}</strong><small>${dt(
                  x.updated,
                )}</small></div>
 <p>${h(x.role)} · ${h(projectName(x.project))} · ${h(
   x.branch || "로컬 폴더",
 )}${x.tokens != null ? " · " + num(x.tokens) + " 토큰" : ""}${
   x.costUsd != null ? " · $" + x.costUsd : ""
 }</p>
 ${x.notes ? `<p class="notes">${h(x.notes)}</p>` : ""}
 ${
   x.files.length
     ? `<details><summary>${x.autoFiles ? "자동 감지" : "담당 파일"} ${
         x.files.length
       }개</summary>${x.files
         .map((t) => `<code>${h(t)}</code>`)
         .join("")}</details>`
     : ""
 }
 ${x.error ? `<p class="no">${h(x.error)}</p>` : ""}
 <div class="jobTop"><small>검증 ${x.attempts}회 ${
   x.run
     ? " · " + runLink(x.project, x.run) + " " + (verdicts[x.verdict] || "")
     : ""
 } ${h(x.step)}</small>
 ${
   x.status === "checking"
     ? ""
     : `<div class="buttons">${
         bt("Pencil", "편집", "task:" + x.id, "flat") +
         bt("ChartSpline", "회고", "retro:" + x.project, "flat") +
         (x.status === "todo" ? bt("Play", "진행", "begin:" + x.id) : "") +
         bt("ListChecks", x.attempts ? "다시 검증" : "검증", "check:" + x.id) +
         (x.status === "review"
           ? bt("Check", "승인", "approve:" + x.id, "primary")
           : "")
       }</div>`
 }</div></div>`,
              )
              .join("")}</div>`
          : empty(
              "등록한 작업이 없습니다. 작업을 직접 추가하거나 아래 CLI로 기록할 수 있습니다.",
            ),
      ) +
      block(
        "코딩 에이전트에서 연결하기",
        `<p>에이전트가 작업하는 폴더를 프로젝트로 등록해 두세요. 별도 Git 워크트리를 쓰는 경우 각각 등록할 수 있습니다. 아래 명령은 Proofrun 폴더에서 실행합니다.</p>
 <pre>./proofrun flow add /path/to/project '검색 결과 중복 수정' --role Codex --file src/search.ts
./proofrun flow list
./proofrun flow check 1</pre><p>예시 경로와 번호를 실제 값으로 바꿔 주세요. 검증은 프로젝트의 테스트를 실행합니다. 작업을 등록해도 외부 에이전트가 실행되거나 비용이 청구되지 않습니다. 사용량은 직접 입력한 값만 집계합니다.</p>`,
      ),
  );
  for (const id of expanded) {
    const details = $('.job[data-id="' + id + '"] details');
    if (details) details.open = true;
  }
}
function taskValues(t) {
  return {
    label: t?.label ?? "",
    role: t?.role ?? "Codex",
    status: t?.status ?? "working",
    files: t && !t.autoFiles ? t.files.join("\n") : "",
    notes: t?.notes ?? "",
    tokens: String(t?.tokens ?? ""),
    costUsd: String(t?.costUsd ?? ""),
  };
}
// Rebase only the fields edited here. Nothing is persisted until the developer
// reviews the refreshed form and submits it with the new version stamp.
async function refreshDraft(t, f) {
  const latest = await api("flow/tasks/" + t.id);
  if (latest.updated === t.updated || latest.status === "checking")
    return false;
  const before = taskValues(t),
    after = taskValues(latest),
    changes = {};
  const fields = {
    label: "작업 이름",
    role: "담당",
    notes: "요청 내용과 결과",
    files: "담당 파일",
    tokens: "토큰",
    costUsd: "비용",
    status: "진행 상태",
  };
  const conflicts = [];
  for (const [name, value] of f) {
    if (before[name] === value || after[name] === value) continue;
    if (name === "status" && latest.status !== t.status) continue;
    changes[name] = value;
    if (before[name] !== after[name])
      conflicts.push(
        `<p>저장된 ${fields[name]}</p><div class="conflict-value">${h(
          after[name] || "비어 있음",
        )}</div>`,
      );
  }
  taskForm(latest, changes, conflicts);
  tip(
    conflicts.length
      ? "두 곳에서 같은 항목을 수정했습니다. 저장된 값과 비교해 주세요."
      : "다른 창의 변경 사항과 작성 중인 내용을 합쳤습니다. 확인 후 다시 저장하세요.",
  );
  // The sticky footer can cover the comparison and its confirmation on phones.
  dlg.scrollTop = conflicts.length ? dlg.scrollHeight : 0;
  return true;
}
function taskForm(t, changes = {}, conflicts = []) {
  const values = { ...taskValues(t), ...changes };
  const fieldNum = (title, name, step) =>
    field(
      title,
      `<input type="number" min="0" max="${
        name === "tokens" ? 1e13 : 1e8
      }" step="${step}" name="${name}" value="${h(values[name])}">`,
    );
  modal(
    t ? "작업 편집" : "작업 등록",
    `${
      t
        ? `<p>${h(projectName(t.project))} · ${status[t.status]}</p>`
        : field(
            "등록한 프로젝트 또는 워크트리",
            makeSelect(
              "project",
              "프로젝트",
              projectOptions(),
              taskFilter === "all" ? focusProj : taskFilter,
            ),
          )
    }
 ${field(
   "작업 이름",
   `<input name="label" required maxlength="120" placeholder="예를 들어 검색 결과 중복 수정" value="${h(
     values.label,
   )}">`,
 )}
 ${field(
   "담당 에이전트 또는 역할",
   `<input name="role" required maxlength="60" value="${h(values.role)}">`,
 )}
 ${
   !t || ["working", "todo"].includes(t.status)
     ? field(
         "진행 상태",
         makeSelect(
           "status",
           "진행 상태",
           [
             ["working", "진행 중"],
             ["todo", "대기"],
           ],
           values.status,
         ),
       )
     : ""
 }
 ${field(
   "담당 파일 · 줄마다 상대 경로 하나",
   `<textarea rows="2" name="files" placeholder="비워 두면 검증 시 Git 변경 파일을 감지합니다.">${h(
     values.files,
   )}</textarea>`,
 )}
 ${field(
   "요청 내용과 결과",
   `<textarea name="notes" rows="3" maxlength="4000">${h(
     values.notes,
   )}</textarea>`,
 )}
 <div class="cols">${
   fieldNum("누적 토큰 · 선택", "tokens", 1) +
   fieldNum("누적 비용 (USD) · 선택", "costUsd", "any")
 }</div>
 <p>${
   t ? "작업 이름, 담당 또는 파일을 바꾸면 다시 검증해야 합니다. " : ""
 }검증은 등록한 프로젝트의 전체 검사 범위를 따릅니다.</p>
 ${
   conflicts.length
     ? `<div class="conflicts">${conflicts.join(
         "",
       )}<label class="opt"><input type="checkbox" required>저장된 값을 확인했고 입력란에 작성한 내용으로 저장합니다.</label></div>`
     : ""
 }`,
    "저장",
    async (f) => {
      const j = Object.fromEntries(f);
      if (!j.label.trim() || !j.role.trim())
        throw Error("작업 이름과 담당을 입력하세요.");
      j.files = j.files
        .split("\n")
        .map((x) => x.trim())
        .filter(Boolean);
      for (const k of ["costUsd", "tokens"])
        j[k] = j[k] === "" ? null : Number(j[k]);
      if (t) j.expectedUpdated = t.updated;
      if (t && j.status === t.status) delete j.status;
      if (t?.autoFiles && !j.files.length) delete j.files;
      try {
        await api("flow/tasks" + (t ? "/" + t.id : ""), j);
      } catch (e) {
        if (t && e.status === 409 && (await refreshDraft(t, f))) return;
        throw e;
      }
      if (!t && taskFilter !== "all") taskFilter = j.project;
      await load();
    },
    t ? bt("Trash2", "작업 삭제", "deleteTask:" + t.id, "red") : "",
  );
  if (t) {
    $("#popupForm").dataset.updated = t.updated;
    $("#popupForm").dataset.savedLabel = t.label;
  }
}

document.addEventListener("change", (e) => {
  const { id, value } = e.target;
  if (id === "runPick") {
    filter = "wrong";
    pinRun(+value);
    load();
  }
  if (id === "mistakes") {
    filter = value;
    checks();
  }
  if (id === "caseSelect") {
    caseFilter = value;
    casePos = 0;
    cases();
  }
  if (id === "origin") {
    origin = value;
    logs();
  }
  if (id === "days") {
    days = +value;
    load();
  }
  if (id === "retroProject") {
    focusProj = taskFilter = value;
    load();
  }
  if (id === "taskProject") {
    taskFilter = value;
    if (value !== "all") focusProj = value;
    syncFlowLinks();
    taskView();
  }
});
document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-act]");
  if (!el || el.disabled) return;
  const [k, id] = el.dataset.act.split(":");
  try {
    if (k === "close") dismissPopup();
    if (k === "reload") await load();
    if (k === "pick") {
      model = id;
      assessment();
    }
    if (k === "next" || k === "prev") {
      casePos += k === "next" ? 1 : -1;
      cases();
    }
    if (k === "start") start();
    if (k === "stop") {
      const current = onGoing();
      if (!current || current.id !== +id || current.canceling) return;
      ++generation;
      pendingRead?.abort();
      clearTimeout(wait);
      current.canceling = true;
      updateProgress();
      try {
        await api("lab/runs/" + id + "/cancel", {});
        await load(true);
      } catch (e) {
        current.canceling = false;
        updateProgress();
        polling();
        throw e;
      }
    }
    if (k === "newCase") editCase();
    if (k === "edit") editCase(meta.cases.find((x) => x.id === +id));
    if (k === "removeCase" || k === "deleteTask") {
      const isCase = k === "removeCase";
      // Keep the form itself so cancelling deletion also restores unsaved fields.
      const draft = $("#popupForm"),
        top = dlg.scrollTop;
      const title = isCase
        ? meta.cases.find((v) => v.id === +id)?.title
        : draft.dataset.savedLabel;
      const version = isCase
        ? {}
        : { expectedUpdated: $("#popupForm").dataset.updated };
      modal(
        isCase ? "개인 예제 삭제" : "작업 삭제",
        `<p><b>${h(title)} (#${id})</b></p><p>${
          isCase
            ? "이전 평가 기록은 유지됩니다."
            : "검증 기록과 파일은 그대로 남습니다."
        } 삭제한 항목은 복구할 수 없습니다.</p>`,
        "삭제",
        async () => {
          await api(
            isCase
              ? "lab/cases/" + id + "/remove"
              : "flow/tasks/" + id + "/delete",
            version,
          );
          await load();
        },
      );
      $("#popupForm").backToDraft = () => {
        resetPopup();
        dlg.replaceChildren(draft);
        dlg.scrollTop = top;
        el.focus({ preventScroll: true });
      };
      $("[data-act=close].flat", dlg).focus();
    }
    if (k === "copy") {
      await navigator.clipboard.writeText(rec.markdown);
      tip("회고를 Markdown으로 복사했습니다.");
    }
    if (k === "bar") bar(id);
    if (k === "insight") {
      const r = rec;
      el.disabled = true;
      el.textContent = "로컬 분석 중…";
      try {
        const v = await api(
          "flow/retro/" + r.project + "/insight?days=" + r.days,
          {},
        );
        if (el.isConnected && rec === r)
          $("#advice").innerHTML = `<small>${h(v.model || "기본 규칙")} · ${ms(
            v.elapsedMs,
          )}</small><p>${h(v.text)}</p>`;
      } finally {
        if (!el.closest("[inert]")) el.disabled = false;
        el.innerHTML = ic("Cpu") + " 로컬 모델 추천";
      }
    }
    if (k === "newTask") taskForm();
    if (k === "task") taskForm(tasks.tasks.find((t) => t.id === +id));
    if (k === "retro") {
      focusProj = id;
      location.hash = "retro/" + encodeURIComponent(id);
    }
    if (k === "check") {
      const t = tasks.tasks.find((x) => x.id === +id);
      modal(
        "프로젝트 검증",
        `<p><b>${h(
          projectName(t.project),
        )}</b>의 테스트 코드를 이 컴퓨터에서 실행합니다. 신뢰하는 프로젝트인지 확인하세요.</p><p>담당 파일 목록은 충돌 확인용입니다. 검사 범위는 프로젝트 설정을 따릅니다.</p>`,
        "검증 실행",
        async () => {
          await api("flow/tasks/" + id + "/check", {
            expectedUpdated: t.updated,
          });
          await load();
        },
      );
    }
    if (k === "approve" || k === "begin") {
      el.disabled = true;
      try {
        await api("flow/tasks/" + id + (k === "approve" ? "/approve" : ""), {
          expectedUpdated: tasks.tasks.find((t) => t.id === +id).updated,
          ...(k === "approve" ? {} : { status: "working" }),
        });
        await load();
      } finally {
        el.disabled = false;
      }
    }
  } catch (e) {
    fail(e);
  }
});
window.addEventListener("resize", () => {
  const trend = $(".trend");
  const selected = trend?.querySelector("[aria-current]");
  if (!selected) return;
  const area = trend.getBoundingClientRect(),
    bar = selected.getBoundingClientRect();
  if (bar.right > area.right)
    trend.scrollLeft += Math.ceil(bar.right - area.right);
  else if (bar.left < area.left)
    trend.scrollLeft -= Math.ceil(area.left - bar.left);
});
window.addEventListener("hashchange", route);
window.addEventListener("pageshow", (e) => {
  if (e.persisted) load();
});
route();

import {
  headline,
  inspector,
  timeChart,
  attachInspector,
  testList,
} from "./results.js";
import {
  $,
  h,
  icon,
  badge,
  dt,
  api,
  popup,
  close,
  toast,
  dismissUndo,
  dismissToast,
  fail,
  busy,
  label,
} from "./helpers.js";
import { register } from "./register.js";
import { showComparison } from "./comparison.js";
import { showChanges } from "./changes.js";
import { openTool } from "./toolbox.js";
import { closeChoice, enhanceChoices, syncChoice } from "./choices.js";
import {
  captureWorkspace,
  rememberWorkspace,
  takeWorkspace,
  restoreWorkspace,
} from "./return-view.js";
const panels = new Map();
const starting = new Set();
const manualJobs = new Map();
let changing = false;
let globalState = { projects: [], busy: {}, watching: [] },
  project,
  report,
  selected,
  inspected = 0,
  tab = "tests",
  generation = 0;
const tools = [
  ["watch", "Activity", "저장 시 검사"],
  ["repeat", "RotateCcw", "반복 검사"],
  ["perf", "ChartColumn", "성능 비교"],
  ["locale", "Braces", "번역 검사"],
  ["draft", "FileText", "PR · AI 인계 문서"],
];
const refName = (d) =>
  d.ref === "HEAD"
    ? "최근 커밋"
    : d.trigger === "watch"
      ? "저장 감지"
      : "작업 폴더";

const isWatching = () => globalState.watching.includes(selected);
const narrow = matchMedia("(max-width: 860px)");
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");

const chosenTool = () => $("projects").querySelector("[aria-pressed=true]");
function railOpen(open, focus = false, animate = true) {
  const shell = $("shell");
  shell.classList.toggle("nav-motion", animate && !reduceMotion.matches);
  shell.classList.toggle("drawer", narrow.matches && open);
  if (animate && !narrow.matches) {
    document.documentElement.classList.toggle("compact", !open);
    try {
      localStorage.setItem("proof.compact", open ? "0" : "1");
    } catch {}
  }
  $("rail").inert = !open;
  document.querySelector("main").inert = narrow.matches && open;
  $("showNav").setAttribute("aria-expanded", String(open));
  if (focus) {
    const next = open ? chosenTool() || $("add") : $("showNav");
    next.focus({ preventScroll: true });
    if (open && next.matches(":focus-visible")) {
      next.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }
}
const resizeNav = () => {
  const open =
    !narrow.matches && !document.documentElement.classList.contains("compact");
  const moveFocus = open
    ? document.activeElement === $("showNav")
    : $("rail").contains(document.activeElement);
  railOpen(open, moveFocus, false);
};
const dismiss = () => {
  if (narrow.matches && $("shell").classList.contains("drawer"))
    railOpen(false, true);
};
$("showNav").innerHTML = icon("Sidebar");
$("hideNav").innerHTML = icon("Sidebar");
$("add").innerHTML = icon("Plus");
$("host").textContent = location.host;
$("showNav").onclick = () => railOpen(true, true);
$("shade").onclick = $("hideNav").onclick = () => railOpen(false, true);
$("rail").addEventListener("transitionend", (event) => {
  if (event.target === $("rail") && event.propertyName === "transform")
    $("shell").classList.remove("nav-motion");
});
narrow.addEventListener("change", resizeNav);
resizeNav();
for (const link of document.querySelectorAll(
  '#rail a[href="/lab.html"], .example',
))
  link.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.ctrlKey || e.shiftKey || e.altKey || e.metaKey)
      return;
    dismiss();
    rememberWorkspace(
      captureWorkspace({ selected, report, tab, inspected, panels }),
    );
  });
window.addEventListener("pageshow", (e) => {
  if (e.persisted) takeWorkspace();
});
function aside() {
  $("projects").innerHTML =
    globalState.projects
      .map((p) => {
        const live = globalState.watching.includes(p.key);
        const state = globalState.busy[p.key]
          ? "running"
          : p.verdict || "fresh";
        const result = {
          pass: "통과",
          block: "실패",
          review: "검토 필요",
          error: "오류",
          running: "검증 중",
          fresh: "기록 없음",
        }[state];
        const current = selected === p.key;
        return `<button data-key="${h(
          p.key,
        )}" aria-pressed="${current}" title="${h(p.label)} · ${
          label[p.engine]
        } · ${result}">${icon(
          current ? "FolderOpen" : "Folder",
        )}<span class="pname">${h(p.label)}</span>${
          live ? icon("Activity") : ""
        }<i role="img" aria-label="${result}" class="dot ${state}"></i></button>`;
      })
      .join("") || '<button id="start">프로젝트 등록</button>';
  if ($("start"))
    $("start").onclick = () => {
      dismiss();
      register(null, select);
    };
  for (const b of document.querySelectorAll("[data-key]"))
    b.onclick = () => {
      dismiss();
      if (b.dataset.key === selected && !changing && project) return;
      select(b.dataset.key, null, "tests");
    };
  $("toolbox").innerHTML = tools
    .map(
      ([id, ic, text]) =>
        `<button data-tool="${id}" ${!project ? "disabled" : ""}>${icon(
          ic,
        )}${text}${
          id === "watch" && isWatching() ? "<em>켜짐</em>" : ""
        }</button>`,
    )
    .join("");
  document.querySelectorAll("[data-tool]").forEach(
    (b) =>
      (b.onclick = () => {
        dismiss();
        toolsHandler(b.dataset.tool);
      }),
  );
}
document.addEventListener("keydown", (e) => {
  if ($("modal").open || e.isComposing || e.repeat) return;
  if (
    e.key === "Escape" &&
    narrow.matches &&
    $("shell").classList.contains("drawer")
  ) {
    railOpen(false, true);
    return;
  }
  if (
    e.key === "/" &&
    !e.metaKey &&
    !e.ctrlKey &&
    !e.altKey &&
    e.target.matches("#query, #changeQuery")
  ) {
    const rect = e.target.getBoundingClientRect();
    if (rect.bottom < 46 || rect.top > innerHeight) {
      e.preventDefault();
      e.target.scrollIntoView({ block: "center" });
      e.target.select();
    }
    return;
  }
  if (
    /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) ||
    e.target.isContentEditable
  )
    return;
  if (
    (e.metaKey || e.ctrlKey) &&
    e.key === "Enter" &&
    $("run") &&
    !$("run").disabled &&
    !$("shell").classList.contains("drawer")
  ) {
    e.preventDefault();
    $("run").click();
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "?") {
    $("help").click();
    return;
  }
  if (e.key === "/" && tab === "changed" && $("changeQuery")) {
    e.preventDefault();
    dismiss();
    $("changeQuery").focus();
    return;
  }
  if (e.key === "/" && report?.tests.length) {
    e.preventDefault();
    dismiss();
    navigate("tests");
    $("query")?.focus();
  }
});

$("add").onclick = () => {
  dismiss();
  register(null, select);
};
$("help").onclick = () => {
  dismiss();
  popup(
    "처음 사용하기",
    `<h3>1. 프로젝트 등록</h3>
    <p>먼저 의존성을 설치하세요. Finder에서 루트 폴더를 선택하고 ⌥⌘C로 경로를 복사한 뒤, 프로젝트 옆 ＋를 눌러 붙여 넣으세요. Enter를 누르면 테스트 실행기를 찾습니다.</p>
    <p>Vitest, Jest, Node.js 기본 테스트, pytest, unittest를 지원합니다. React Native 프로젝트도 Jest가 설정되어 있으면 검사할 수 있습니다.</p>
    <h3>2. 비교 기준 선택</h3>
    <p>최근 커밋을 검증한 뒤 ‘기준으로 지정’을 누르세요. 다음 검증부터 ‘비교 및 분석’에서 새로 실패하거나 누락된 테스트를 확인할 수 있습니다. 두 버전은 현재 설치된 의존성을 공유합니다.</p>
    <h3>3. 작업 폴더 검증</h3>
    <p>저장한 변경 사항과 Git이 무시하지 않는 새 파일을 검사합니다. .env, 비밀키, 일부 생성 파일과 심볼릭 링크는 제외합니다. 이 파일에 의존하는 테스트는 별도 설정이 필요합니다.</p>
    <h3>결과 탐색</h3>
    <p>긴 목록에서는 선택된 탭을 다시 누르면 목록 처음으로, ↑를 누르면 결과 요약으로 돌아갑니다. 입력란 밖에서 /를 누르면 테스트를 검색합니다. 변경 파일 탭에서는 경로를 검색하고 파일 옆 버튼으로 복사할 수 있습니다.</p>
    <h3>도구</h3>
    <p>저장 감시, 반복 검사, 성능 비교, 번역 검사, PR 및 AI용 인계 문서를 프로젝트별로 이용할 수 있습니다. 감시는 서버 재시작 시 꺼집니다.</p>`,
  );
};
// Commit the header, report and sidebar together. Older responses must not
// replace a newer selection, including while background polling is active.
async function select(
  key,
  num = null,
  nextTab,
  fromHistory = false,
  savedView,
) {
  if (key !== selected || fromHistory) dismissToast();
  const token = ++generation;
  changing = true;
  lockActions();
  $("work").setAttribute("aria-busy", "true");
  let registry = globalState,
    target = key;
  try {
    const reuse = fromHistory && num != null && project && key === selected;
    if (!reuse) registry = await api();
    if (token !== generation) return;
    target =
      registry.projects.find((p) => p.key === key)?.key ||
      registry.projects[0]?.key;
    const pr = !target ? null : reuse ? project : await api("/" + target);
    if (token !== generation) return;
    const id = (target === key && num) || pr?.history[0]?.id;
    const r = !id
      ? null
      : reuse && id === report?.id
        ? report
        : await api("/" + target + "/runs/" + id);
    if (token !== generation) return;
    const sameProject = project && selected === target;
    const follow = sameProject && report && r && !nextTab && !savedView;
    const input = document.activeElement;
    const caret =
      follow && ["query", "changeQuery"].includes(input?.id)
        ? [
            input.id,
            input.selectionStart,
            input.selectionEnd,
            input.selectionDirection,
          ]
        : null;
    const view =
      savedView?.key === target && savedView?.report === r?.id
        ? savedView
        : follow
          ? captureWorkspace({ selected, report, tab, inspected, panels })
          : null;
    if (follow && report.id !== r.id) {
      // Row numbers belong to the old run. Keep the user's filters, not its indices.
      view.expanded = undefined;
      view.resultsPage = 0;
      view.firstBar = undefined;
    }
    const previousRef = sameProject && $("ref")?.value;
    globalState = registry;
    selected = target;
    project = pr;
    report = r;
    inspected = id && id !== pr?.history[0]?.id ? id : 0;
    tab = nextTab ?? (sameProject ? tab : "tests");
    if (!project) {
      aside();
      panels.clear();
      document.title = "Proofrun · 프로젝트 검증";
      $("title").innerHTML = '<strong class="idleTitle">Proofrun</strong>';
      $("status").replaceChildren();
      $("content").innerHTML =
        '<div class="box empty"><h2>첫 프로젝트를 등록하세요.</h2><p>작업 폴더와 최근 커밋을 나란히 검사할 수 있습니다.</p><button id="newProject" class="primary">프로젝트 등록</button></div>';
      $("newProject").onclick = () => register(null, select);
      return;
    }
    try {
      sessionStorage.setItem("proof.activeProject", selected);
      localStorage.setItem("proof.project", selected);
    } catch {}
    if (!reuse) aside();
    render(reuse, previousRef, view);
    if (view) {
      restoreWorkspace(view, navigate);
      if (caret && !$("modal").open) {
        const [id, ...range] = caret;
        $(id)?.focus({ preventScroll: true });
        $(id)?.setSelectionRange(...range);
      }
    } else if (
      (fromHistory || (key && !sameProject && token > 1)) &&
      !$("modal").open
    )
      showSummary();
  } catch (e) {
    if (token !== generation) return;
    if (
      project &&
      registry.projects.some((p) => p.key === selected) &&
      (!target || target === selected)
    ) {
      toast(e.message);
      return;
    }
    selected = target;
    project = report = null;
    globalState = registry;
    panels.clear();
    aside();
    const unavailable = registry.projects.find((p) => p.key === target);
    $("title").innerHTML =
      '<strong class="idleTitle">' +
      h(unavailable?.label || "Proofrun") +
      "</strong>";
    document.title = unavailable
      ? unavailable.label + " · Proofrun"
      : "Proofrun";
    $("status").replaceChildren();
    const reason =
      unavailable && e.message === "등록할 폴더를 찾을 수 없습니다."
        ? "등록된 폴더가 이동되었거나 삭제되었습니다. 폴더를 원래 위치에 두고 다시 시도하거나 설정에서 등록을 해제하세요."
        : e.message;
    $("content").innerHTML =
      '<div class="box empty"><h2>프로젝트를 열 수 없습니다.</h2><p>' +
      h(reason) +
      '</p><button id="retry">다시 시도</button>' +
      (unavailable ? ' <button id="reset">설정 변경</button>' : "") +
      "</div>";
    $("retry").onclick = () => select(target);
    if (unavailable) $("reset").onclick = () => register(unavailable, select);
  } finally {
    if (token === generation) {
      changing = false;
      lockActions();
      $("work").removeAttribute("aria-busy");
    }
  }
}
function header(previousRef) {
  const s = project.source;
  const branch = s.git
    ? `<span class="branch" title="${h(s.branch || "HEAD")}">${icon(
        "GitBranch",
      )}<code>${h(s.branch || "HEAD")}</code></span>`
    : "";
  $("title").innerHTML = `<div class="pagehead">
    <div class="identity"><h1 title="${h(project.label)}">${h(
      project.label,
    )}</h1><button id="settings" title="프로젝트 설정" class="flat" aria-label="설정">${icon(
      "Settings2",
    )}</button>${branch}</div>
    <div class="actions"><div class="choice">${icon(
      "HardDrive",
    )}<select id="ref" aria-label="실행 대상"><option value="worktree">작업 폴더</option>${
      s.head ? '<option value="HEAD">최근 커밋</option>' : ""
    }</select>${icon("ChevronDown")}</div>
    <button class="primary" id="run" title="검증 실행 (⌘ Enter)">${icon(
      "Play",
    )}검증 실행<kbd>${
      /Mac/.test(navigator.platform) ? "⌘" : "Ctrl"
    } ↵</kbd></button></div></div>`;
  if (previousRef === "HEAD" && s.head) $("ref").value = previousRef;
  enhanceChoices($("title"));
  $("settings").onclick = () => register(project, select);
  $("run").onclick = () => launch(1, $("ref").value);
  document.title = project.label + " · Proofrun";
}
function lockActions() {
  const locked =
    changing || !!globalState.busy[selected] || starting.has(selected);
  if ($("settings")) $("settings").disabled = changing;
  for (const b of document.querySelectorAll("#toolbox [data-tool]"))
    b.disabled = changing || !project;
  if ($("pin") && !$("pin").hasAttribute("aria-busy"))
    $("pin").disabled = locked;
  if ($("run")) $("run").disabled = locked;
}
function updateStatus() {
  const state =
    globalState.busy[selected] ||
    (starting.has(selected) ? { step: "실행 준비 중", elapsed: 0 } : null);
  if ($("onboarding")) {
    $("onboarding").querySelector("h2").textContent = state
      ? "첫 검증을 진행하고 있습니다"
      : "첫 검증을 실행하세요";
    $("onboarding").querySelector("p").textContent = state
      ? "완료되면 여기에 결과가 표시됩니다."
      : "실행 대상을 선택한 뒤 검증 실행을 누르세요.";
  }
  lockActions();
  $("run")?.setAttribute("aria-busy", String(!!state));
  if ($("ref") && $("ref").disabled !== !!state) {
    $("ref").disabled = !!state;
    syncChoice($("ref"));
  }
  let message = state
    ? `<div class="notice">${icon("RefreshCw")}${h(state.step)} · ${
        state.elapsed
      }초</div>`
    : globalState.watchErrors?.[selected]
      ? `<div class="notice">${h(globalState.watchErrors[selected])}</div>`
      : isWatching()
        ? '<div class="notice">파일을 저장하면 자동으로 검사합니다.<button id="showWatch">감시 설정</button></div>'
        : "";
  if (inspected && report)
    message += `<div class="notice">이전 기록 #${report.id}<button id="latest">최신 결과 보기</button></div>`;
  const status = $("status");
  if (status.innerHTML === message) return;
  status.innerHTML = message;
  if ($("latest"))
    $("latest").onclick = () => select(selected, null, "tests", true);
  if ($("showWatch")) $("showWatch").onclick = () => toolsHandler("watch");
}
function navigate(next) {
  if (next === tab && panels.has(next)) return;
  tab = next;
  section();
}
function showSummary() {
  $("work").focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
const headerObserver = new IntersectionObserver(([entry]) => {
  $("work").classList.toggle(
    "past-header",
    entry.boundingClientRect.bottom <= 0,
  );
});
headerObserver.observe(document.querySelector("main > header"));
function showRun(id) {
  if (!changing && Number(id) === report?.id) {
    navigate("tests");
    return showSummary();
  }
  select(selected, Number(id), "tests", true);
}
function render(reuse, previousRef, view) {
  if (!$("modal").open) closeChoice();
  panels.clear();
  if (!reuse) header(previousRef);
  const r = report;
  const files = (r?.source || project.source).changes.length;
  const names = [
    ["tests", "테스트", r?.counts.total],
    ["changed", "변경 파일", files],
    ["history", "실행 기록"],
    ["review", "비교 및 분석"],
  ];
  $("content").innerHTML =
    (r
      ? headline(r, project)
      : '<section class="empty" id="onboarding"><h2></h2><p></p></section>') +
    `<div class="desk ${r ? "" : "no-report"}"><section class="core">
 ${r?.tests.length ? timeChart() : ""}<div class="tabs">${names
   .map(
     ([id, t, count]) =>
       `<button data-tab="${id}" aria-pressed="${tab === id}">${t}${
         count != null ? `<small>${count}</small>` : ""
       }</button>`,
   )
   .join(
     "",
   )}<button id="toSummary" title="맨 위로" aria-label="검증 결과 맨 위로">${icon(
   "ArrowUp",
 )}</button></div>
 <div id="section" tabindex="-1"></div></section>${
   r ? inspector(r, project) : ""
 }</div>`;
  updateStatus();
  document.querySelectorAll("[data-tab]").forEach(
    (b) =>
      (b.onclick = () => {
        const deep =
          $("section").getBoundingClientRect().top <
          b.parentElement.offsetHeight;
        navigate(b.dataset.tab);
        if (deep) $("section").scrollIntoView({ block: "start" });
      }),
  );
  $("toSummary").onclick = showSummary;
  if ($("pin"))
    $("pin").onclick = () =>
      busy($("pin"), async () => {
        const button = $("pin");
        button.setAttribute("aria-busy", "true");
        const id = report.id,
          key = selected;
        try {
          await api("/" + key + "/baseline", {
            number: project.baseline === id ? null : id,
          });
          if (key === selected && report?.id === id) {
            await select(key, id);
            toast("다음 검증부터 적용됩니다.");
          }
        } finally {
          button.removeAttribute("aria-busy");
        }
      });
  if ($("compose")) $("compose").onclick = () => toolsHandler("draft");
  if (r) attachInspector(r, navigate, showRun, view);
  section();
}

function section() {
  dismissUndo();
  if (!$("modal").open) closeChoice();
  const r = report;
  const host = $("section");
  document
    .querySelectorAll("[data-tab]")
    .forEach((btn) =>
      btn.setAttribute("aria-pressed", String(tab === btn.dataset.tab)),
    );
  // Keep existing controls, filters and expanded rows intact on tab changes.
  if (panels.has(tab)) {
    host.replaceChildren(panels.get(tab));
    return;
  }
  const b = document.createElement("div");
  panels.set(tab, b);
  host.replaceChildren(b);
  if (tab === "changed") {
    showChanges(b, r?.source || project.source, r);
    return;
  }
  if (tab === "history") {
    b.innerHTML =
      project.history
        .map((item) => {
          const current = r?.id === item.id;
          const pinned = project.baseline === item.id;
          const date = dt(item.created);
          return `<button class="history" data-run="${
            item.id
          }" aria-current="${current}">
          <b>#${item.id}${pinned ? " 기준" : ""}${
            current ? "<small>보는 중</small>" : ""
          }</b>
          <span>${refName(item)}${
            item.repeat > 1 ? " ×" + item.repeat : ""
          }<small>${date}</small></span>
          <span>${item.counts.passed} / ${item.counts.total}</span>${badge(
            item.verdict,
          )}</button>`;
        })
        .join("") || '<p class="hint">아직 실행 기록이 없습니다.</p>';
    b.querySelectorAll("[data-run]").forEach(
      (btn) => (btn.onclick = () => showRun(btn.dataset.run)),
    );
    return;
  }
  if (!r) {
    if (tab === "review")
      b.innerHTML =
        '<div class="hint">첫 검증 결과를 기준으로 지정하면 다음 검증부터 비교할 수 있습니다.</div>';
    return;
  }
  if (tab === "review") {
    showComparison(b, r, project);
    return;
  }
  testList(b, r);
}
async function launch(repeat, ref, owner = selected) {
  if (!project || owner !== selected || changing) {
    fail(Error("프로젝트를 다시 확인한 뒤 검사를 시작하세요."));
    return;
  }
  if (globalState.busy[selected] || starting.has(selected))
    return toast("이미 검증 중입니다.");
  const key = selected;
  const trigger = repeat > 1 ? $("loop") : $("run");
  starting.add(key);
  updateStatus();
  try {
    const v = await api("/" + key + "/run", { ref, repeat });
    manualJobs.set(key, v.job);
    if (key === selected && trigger?.isConnected) {
      inspected = 0;
      if (repeat > 1 && $("modal").open) close();
    }
    await refresh();
  } catch (e) {
    if (
      key === selected &&
      trigger?.isConnected &&
      (repeat === 1 ? !$("modal").open : $("modal").open)
    )
      fail(e);
    else toast(e.message);
  } finally {
    starting.delete(key);
    if (key === selected) updateStatus();
  }
}
function toolsHandler(tool) {
  if (!project || changing) return;
  const owner = selected;
  openTool(tool, {
    project,
    report,
    watching: isWatching(),
    launch: (repeat, ref) => launch(repeat, ref, owner),
    refresh,
  });
}
let refreshSerial = 0;
async function refresh() {
  if (changing) return;
  const serial = ++refreshSerial;
  const key = selected,
    old = globalState,
    seq = generation;
  const g = await api();
  if (key !== selected || seq !== generation || serial !== refreshSerial)
    return;
  globalState = g;
  for (const [jobKey, job] of manualJobs) {
    if (g.busy[jobKey]) continue;
    manualJobs.delete(jobKey);
    const result = await api("/jobs/" + job);
    if (result.error) toast(result.error);
    if (result.run && key === jobKey && seq === generation && !inspected) {
      await select(key, null, "tests");
      return;
    }
  }
  if (seq !== generation || serial !== refreshSerial) return;
  const row = g.projects.find((p) => p.key === key);
  if (!row && (key || g.projects.length)) return select(key);
  if (!project && $("retry") && $("local").classList.contains("offline"))
    return select(key);
  if (
    row &&
    project &&
    (row.baseline !== project.baseline ||
      row.label !== project.label ||
      row.engine !== project.engine)
  )
    return select(key, inspected);
  if (
    row &&
    project &&
    row.latest !== (project.history[0]?.id || null) &&
    !g.busy[key]
  ) {
    await select(key, inspected || null);
    return;
  }
  if (
    JSON.stringify([old.projects, old.watching, Object.keys(old.busy)]) !==
    JSON.stringify([g.projects, g.watching, Object.keys(g.busy)])
  )
    aside();
  updateStatus();
}
async function polling() {
  try {
    if (!document.hidden) {
      await refresh();
      $("local").classList.remove("offline");
      $("local").querySelector("span").textContent = "로컬 서버";
    }
  } catch {
    $("local").classList.add("offline");
    $("local").querySelector("span").textContent = "연결 끊김";
    if ($("status")) $("status").textContent = "로컬 서버 연결을 확인하세요.";
  }
  setTimeout(polling, Object.keys(globalState.busy).length ? 750 : 3500);
}
const targetRun = /^#run\/([\w-]{1,100})\/([1-9]\d{0,14})$/.exec(location.hash);
const returning = takeWorkspace();
const saved = targetRun ? null : returning;
let first;
try {
  first = localStorage.getItem("proof.project");
} catch {}
await select(
  targetRun?.[1] ?? saved?.key ?? first,
  targetRun ? Number(targetRun[2]) : saved?.inspected || null,
  undefined,
  false,
  saved,
);
if (targetRun) {
  history.replaceState(history.state, "", location.pathname);
  if (targetRun[1] !== selected)
    toast("요청한 프로젝트가 등록되어 있지 않습니다.");
}
// The first selection already fetched the registry. Avoid a second request
// immediately after paint, except for recovery and jobs already in progress.
if (project && !Object.keys(globalState.busy).length) setTimeout(polling, 3500);
else polling();

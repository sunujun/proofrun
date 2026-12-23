import { $, h, n, icon, label, copy, toast, dismissUndo } from "./helpers.js";
import { enhanceChoices } from "./choices.js";

const sec = (m) => (m < 1000 ? n(m) + " ms" : n(m / 1000) + " s");
const statusName = (s) =>
  ({ failed: "실패", skipped: "건너뜀", passed: "통과", missing: "누락" })[s] ||
  s;
const mark = (s) =>
  icon(s === "passed" ? "Check" : s === "failed" ? "X" : "Minus");
const refName = (r) =>
  r.ref === "HEAD"
    ? "최근 커밋"
    : r.trigger === "watch"
      ? "저장 감지"
      : "작업 폴더";
const stamp = (t) =>
  new Date(t).toLocaleString("ko-KR", {
    month: "long",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
const shortPath = (path) => {
  const i = path.lastIndexOf("/") + 1;
  return `<span class="path">${h(path.slice(0, i))}</span>${h(path.slice(i))}`;
};
const verdictName = (v) =>
  ({ block: "실패", pass: "통과", error: "실행 오류", review: "검토 필요" })[
    v
  ] || "실행 전";

export function headline(r, p) {
  const c = r.counts,
    v = r.verdict,
    pinned = p.baseline === r.id;
  const title =
    v === "error"
      ? "검증 중단"
      : c.failed
        ? `테스트 ${n(c.failed)}개 실패`
        : r.delta?.removed
          ? `테스트 ${r.delta.removed}개 누락`
          : c.skipped
            ? `테스트 ${c.skipped}개 건너뜀`
            : `${n(c.passed)}개 모두 통과`;
  const delta = r.delta;
  const changes = delta
    ? [
        delta.added ? `${delta.added}개 추가` : "",
        delta.removed ? `${delta.removed}개 누락` : "",
        delta.regressed ? `${delta.regressed}개 실패 또는 건너뜀` : "",
        delta.fixed ? `${delta.fixed}개 복구` : "",
        delta.other ? `${delta.other}개 상태 변경` : "",
      ].filter(Boolean)
    : [];
  const summary =
    changes.length > 0 && changes.length <= 2
      ? `기준 #${r.baseline} 대비 ${changes.join(", ")}`
      : `기준 #${r.baseline}과 비교`;
  const brief =
    r.error ||
    (r.unstable
      ? `${r.repeat}번 중 결과가 바뀐 테스트가 ${r.unstable}개 있습니다.`
      : "");
  return `<section class="hero ${v}" aria-label="검증 결과"><div class="headline">
  <h2><span class="seal">${icon(v === "pass" ? "Check" : v === "review" ? "CircleAlert" : "X")}</span>${title}
  ${r.tests.length ? `<span class="elapsed" title="${r.repeat > 1 ? "전체 실행 시간의 중앙값" : "전체 실행 시간"}">${icon("Clock3")}${sec(r.durationMs)}</span>` : ""}</h2>
  <p><button id="runHistory" class="plain">검증 #${r.id}</button>
    ${r.repeat > 1 ? `<span>${r.repeat}회 반복</span>` : ""}
    ${delta ? `<button id="compare" class="plain">${summary}</button>` : `<span>${refName(r)}</span><span>${stamp(r.created)}</span>`}
  </p></div>
  <div class="report-actions">
   ${r.tests.length ? `<button id="pin" aria-pressed="${pinned}">${icon(pinned ? "Check" : "Flag")}${pinned ? "기준 해제" : "기준으로 지정"}</button>` : ""}
   <button id="compose">${icon("FileText")}인계 문서</button></div>
  ${brief ? `<div class="alert">${h(brief)}</div>` : ""}</section>`;
}
const metric = (s, value) => `<div><dt>${s}</dt><dd>${value}</dd></div>`;
export function inspector(r, p) {
  const hash = r.source?.head;
  const recent = p.history.slice(0, 5);
  const count = r.counts;
  const date = (t) =>
    new Date(t)
      .toLocaleString("ko-KR", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
      })
      .replace(/(\d+)\.\s*(\d+)\.\s*/, "$1/$2 ");
  return `<div class="inspector">
  <section class="facts"><h3>실행 정보<code>#${r.id}</code></h3>
    <dl>${metric("실행 시각", date(r.created))}
      ${metric("실행 대상", refName(r))}
      ${metric("실행기", label[r.engine] || label[p.engine])}
      ${metric(r.repeat > 1 ? "실행 중앙값" : "실행 시간", r.verdict === "error" ? "—" : sec(r.durationMs))}
      ${hash ? metric("커밋", `<button id="copyHash" class="plain" title="커밋 해시 복사">${h(hash.slice(0, 7))}${icon("Copy")}</button>`) : ""}
      ${metric("현재 기준", p.baseline ? `<button class="plain jump" data-jump="${p.baseline}">#${p.baseline}${icon("ArrowUpRight")}</button>` : "미지정")}
    </dl>
  </section>
  ${
    count.total
      ? `<section class="distribution"><h3>검증 결과</h3>
   <div class="counts">${[
     ["passed", "통과"],
     ["failed", "실패"],
     ["skipped", "건너뜀"],
   ]
     .map(
       ([key, name]) =>
         `<button data-status="${key}" class="${key}">${mark(key)}${name}<b>${count[key]}</b></button>`,
     )
     .join("")}</div></section>`
      : ""
  }
  ${
    recent.length
      ? `<section class="recent"><h3>최근 실행<button class="flat" id="allRuns">전체 보기</button></h3>
  ${recent.map((item) => `<button data-jump="${item.id}" aria-current="${r.id === item.id}"><span class="${item.verdict}" aria-label="${verdictName(item.verdict)}">${icon(item.verdict === "pass" ? "CircleCheck" : item.verdict === "review" ? "CircleAlert" : "CircleX")}</span><code>#${item.id}</code><time>${date(item.created)}</time><code>${item.verdict === "error" ? "—" : sec(item.durationMs)}</code></button>`).join("")}</section>`
      : ""
  }
 </div>`;
}

export function timeChart() {
  return `<section class="plot" aria-label="소요 시간 비교">
 <div class="plot-title"><h3 id="axisLabel">소요 시간</h3>
 <div class="mode"><button id="testMode" aria-pressed="true">테스트별</button><button id="fileMode" aria-pressed="false">파일별</button></div>
 <div id="pages"><button aria-label="이전 구간" class="flat" id="backPage">${icon("ChevronDown")}</button><span id="page"></span><button class="flat" aria-label="다음 구간" id="nextPage">${icon("ChevronDown")}</button></div>
 </div>
 <div class="graph">
 <div id="ticks" aria-hidden="true"></div>
 <div id="bars" role="group" aria-label="소요 시간 그래프, 화살표로 탐색하고 Enter로 결과 열기"></div>
 <div id="barTip" hidden></div></div>
 <div class="plot-foot"><span id="chartLegend"></span><button class="plain" id="slowest"></button></div>
 </section>`;
}

let observer;
function drawChart(r, navigate, view) {
  const bars = $("bars"),
    tip = $("barTip");
  const tests = r.tests.map((t, index) => ({ ...t, index }));
  const fileMap = new Map();
  for (const t of tests) {
    if (!fileMap.has(t.file))
      fileMap.set(t.file, { ...t, name: t.file, durationMs: 0, count: 0 });
    const f = fileMap.get(t.file);
    f.durationMs += t.durationMs;
    f.count++;
    if (
      t.status === "failed" ||
      (f.status === "passed" && t.status === "skipped")
    )
      f.status = t.status;
  }
  const files = [...fileMap.values()].sort(
    (a, b) => b.durationMs - a.durationMs,
  );
  const remembered = new Map();
  let data = view?.files ? files : tests,
    anchor = Math.max(
      0,
      data.findIndex((item) => item.index === Number(view?.firstBar)),
    ),
    capacity = 0,
    active = 0;
  const shell = $("shell");
  const coarse = matchMedia("(pointer:coarse)");
  function target() {
    // Size a page for the narrower of the two sidebar states. The work
    // area may already be capped by max-width, or translated on phones.
    const rail =
      getComputedStyle(shell).display === "grid"
        ? $("rail").getBoundingClientRect().width
        : 0;
    const available = shell.getBoundingClientRect().width - rail;
    const extra = Math.max(
      0,
      $("work").getBoundingClientRect().width - available,
    );
    const width = Math.round(bars.getBoundingClientRect().width - extra);
    const slot = data === files ? 92 : coarse.matches ? 44 : 26;
    return Math.max(1, Math.min(data.length, 32, Math.floor(width / slot)));
  }
  function jump(t) {
    hide();
    navigate("tests");
    const previousPage = Number($("rows")?.dataset.page || 0);
    $("rows")?.revealTest?.(t.index);
    let item = $("case-" + t.index);
    // The file bar represents the sum of every test in the file. A partial
    // match would show a different time and pass count from the selected bar.
    if (
      data === files &&
      Number(item?.closest("details").dataset.total) !== t.count
    )
      item = null;
    if (!item && $("query")) {
      const query = $("query"),
        filter = $("filter");
      const savedQuery = query.value,
        savedFilter = filter.value;
      query.value = filter.value = "";
      filter.dispatchEvent(new Event("change"));
      toast(
        data === files
          ? "파일의 전체 결과를 표시했습니다."
          : "숨겨진 항목을 표시했습니다.",
        "검색 조건 복원",
        () => {
          if (!bars.isConnected) return;
          navigate("tests");
          query.value = savedQuery;
          filter.value = savedFilter;
          filter.dispatchEvent(new Event("change"));
          $("rows")?.setPage?.(previousPage);
          query.focus({ preventScroll: true });
          $("section").scrollIntoView({ block: "start" });
        },
      );
      $("rows")?.revealTest?.(t.index);
      item = $("case-" + t.index);
    }
    if (!item) return;
    const group = item.closest("details");
    group.open = true;
    const dest = data === tests ? item : group.querySelector("summary");
    dest.focus({ preventScroll: true });
    dest.scrollIntoView({ block: "center" });
  }
  function hide() {
    tip.hidden = true;
    document
      .querySelectorAll("#rows .is-active")
      .forEach((el) => el.classList.remove("is-active"));
  }
  function show(button, t) {
    hide();
    const item = $("case-" + t.index);
    if (item) {
      const parent = item.closest("details");
      const highlight =
        data === files || !parent.open ? parent.querySelector("summary") : item;
      highlight.classList.add("is-active");
    }
    tip.innerHTML = `<b>${statusName(t.status)}　${sec(t.durationMs)}</b>${data === tests ? `<span>${h(t.file)}</span>` : ""}${h(t.name)}`;
    tip.hidden = false;
    const x = bars.offsetLeft + button.offsetLeft + button.offsetWidth / 2;
    tip.style.left =
      Math.min(
        Math.max(0, x - tip.offsetWidth / 2),
        tip.parentElement.clientWidth - tip.offsetWidth,
      ) + "px";
  }
  function render() {
    hide();
    const byFile = data === files;
    const highest = data.reduce((a, b) =>
      a.durationMs >= b.durationMs ? a : b,
    );
    const peak = highest.durationMs || 1;
    const magnitude = Math.pow(10, Math.floor(Math.log10(peak)));
    const max = (Math.ceil((peak * 2) / magnitude) * magnitude) / 2;
    const pages = Math.ceil(data.length / capacity);
    // A viewport resize should keep the current item in view.
    const page = Math.floor(anchor / capacity);
    const start = page * capacity;
    const slice = data.slice(start, start + capacity);
    $("testMode").setAttribute("aria-pressed", String(!byFile));
    $("fileMode").setAttribute("aria-pressed", String(byFile));
    $("pages").hidden = pages <= 1;
    $("page").textContent = `${page + 1}/${pages}`;
    $("backPage").disabled = page === 0;
    $("nextPage").disabled = page >= pages - 1;
    $("nextPage").onclick = () => {
      anchor = start + capacity;
      render();
    };
    $("backPage").onclick = () => {
      anchor = start - capacity;
      render();
    };
    $("axisLabel").textContent = byFile
      ? "파일별 합계"
      : r.repeat > 1
        ? "소요 시간 중앙값"
        : "소요 시간";
    $("chartLegend").textContent = byFile
      ? "테스트 시간 합계가 긴 순서"
      : pages === 1
        ? `테스트 ${tests.length}개`
        : `테스트 ${start + 1}–${start + slice.length} / ${tests.length}`;
    const peakLabel = byFile ? "최장" : `최장 ${highest.index + 1}번`;
    $("slowest").innerHTML =
      `${peakLabel} <strong>${sec(highest.durationMs)}</strong>${icon("ChevronDown")}`;
    $("slowest").title = highest.name;
    $("slowest").onclick = () => {
      anchor = data.indexOf(highest);
      if (page !== Math.floor(anchor / capacity)) render();
      jump(highest);
    };
    // Keep long-running suites inside the mobile axis gutter.
    const divisor = max >= 1000 ? 1000 : 1;
    const unit = divisor === 1 ? " ms" : " s";
    const axis = (v) => Number((v / divisor).toPrecision(3)).toString();
    $("ticks").innerHTML = [1, 0.5, 0]
      .map(
        (step) => `<span>${axis(max * step)}${step === 1 ? unit : ""}</span>`,
      )
      .join("");
    bars.classList.toggle("by-file", byFile);
    active = 0;
    bars.innerHTML = slice
      .map((t, i) => {
        const text = byFile
          ? t.file
              .split("/")
              .at(-1)
              .replace(/\.(?:test|spec)\.[^.]+$/, "")
          : String(t.index + 1).padStart(2, "0");
        const rating =
          t.status === "passed" ? "" : t.status === "failed" ? "×" : "–";
        const height = (t.durationMs / max) * 100;
        return `<button data-test="${t.index}" class="${t.status}${t === highest ? " longest" : ""}" tabindex="${i === 0 ? 0 : -1}" aria-label="${h(t.name)}, ${sec(t.durationMs)}, ${statusName(t.status)}"><i style="height:${height}%"${height ? "" : " hidden"}></i><span>${rating}${h(text)}</span></button>`;
      })
      .join("");
    const items = [...bars.children];
    items.forEach((button, i) => {
      const t = slice[i];
      button.onmouseenter = () => show(button, t);
      button.onfocus = () => {
        items[active].tabIndex = -1;
        active = i;
        button.tabIndex = 0;
        show(button, t);
      };
      button.onmouseleave = button.onblur = hide;
      button.onkeydown = (e) => {
        if (e.key === "Escape") hide();
        if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(e.key)) return;
        e.preventDefault();
        const offset =
          e.key === "Home"
            ? 0
            : e.key === "End"
              ? items.length - 1
              : i + (e.key === "ArrowRight" ? 1 : -1);
        const next = start + offset;
        if (next < 0 || next >= data.length) return;
        if (items[offset]) items[offset].focus();
        else {
          anchor = next;
          render();
          bars.children[next % capacity].focus({ preventScroll: true });
        }
      };
      button.onclick = () => jump(t);
    });
  }
  function resize() {
    if (!bars.isConnected) return;
    const step = target();
    if (capacity === step) return;
    const index = bars.contains(document.activeElement)
      ? Array.from(bars.children).indexOf(document.activeElement)
      : -1;
    if (index >= 0) anchor = Math.floor(anchor / capacity) * capacity + index;
    capacity = step;
    render();
    if (index >= 0)
      bars.children[anchor % capacity].focus({ preventScroll: true });
  }
  function choose(list) {
    if (list === data) return;
    remembered.set(data, anchor);
    data = list;
    anchor = remembered.get(list) ?? 0;
    capacity = target();
    render();
  }
  $("testMode").onclick = () => choose(tests);
  $("fileMode").onclick = () => choose(files);
  // Only the outer width drives pagination. Flexbox interpolates the
  // existing bars during a sidebar slide, including rapid reversals.
  let previousWidth = shell.clientWidth;
  resize();
  observer = new ResizeObserver(([entry]) => {
    const width = Math.round(entry.contentRect.width);
    if (previousWidth === width) return;
    previousWidth = width;
    resize();
  });
  observer.observe(shell);
}

export function attachInspector(r, navigate, showRun, view) {
  observer?.disconnect();
  if ($("copyHash")) $("copyHash").onclick = () => copy(r.source.head);
  function go(name) {
    navigate(name);
    $("section").focus({ preventScroll: true });
    $("section").scrollIntoView({ block: "start" });
  }
  if ($("allRuns")) $("allRuns").onclick = () => go("history");
  if ($("runHistory")) $("runHistory").onclick = () => go("history");
  if ($("compare")) $("compare").onclick = () => go("review");
  document
    .querySelectorAll("[data-jump]")
    .forEach((b) => (b.onclick = () => showRun(b.dataset.jump)));
  document.querySelectorAll("[data-status]").forEach(
    (b) =>
      (b.onclick = () => {
        navigate("tests");
        const filter = $("filter");
        if (!filter) return;
        $("query").value = "";
        filter.value = b.dataset.status;
        filter.dispatchEvent(new Event("change"));
        $("filter-button").focus({ preventScroll: true });
        $("section").scrollIntoView({ block: "start" });
      }),
  );
  if ($("bars")) drawChart(r, navigate, view);
}

export function testList(b, r) {
  if (!r.tests.length) {
    b.innerHTML =
      '<p class="hint">실행을 끝내지 못해 표시할 결과가 없습니다.</p>';
    return;
  }
  const counts = r.counts;
  b.innerHTML = `<div class="filter">
   <div class="search">${icon("Search")}<input id="query" type="search" aria-label="테스트 검색" placeholder="파일명 또는 테스트 검색" autocomplete="off"><kbd>/</kbd></div>
   <div class="choice">${icon("ListFilter")}<select aria-label="결과 필터" id="filter"><option value="">전체 결과</option><option value="failed">실패 (${counts.failed})</option><option value="skipped">건너뜀 (${counts.skipped})</option><option value="unstable">결과 변동 (${r.unstable || 0})</option><option value="passed">통과 (${counts.passed})</option></select>${icon("ChevronDown")}</div>
   <div class="choice order">${icon("Sort")}<select id="sort" aria-label="테스트 정렬"><option value="status">기본 순</option><option value="time">느린 순</option><option value="name">이름순</option></select>${icon("ChevronDown")}</div>
   <button id="expand" aria-label="모두 펼치기"></button>
 </div>
 <div class="query-state" hidden><output id="matchCount" for="query filter"></output>
 <button id="clearTests" class="plain">${icon("X")}조건 지우기</button></div>
 <div class="result-pages" hidden><span role="status"></span><div><button type="button" id="resultsPrev">이전</button><button type="button" id="resultsNext">다음</button></div></div>
 <div id="rows"></div>
 <div class="result-pages more-pages" hidden><span></span><div><button type="button">이전</button><button type="button">다음</button></div></div>`;
  enhanceChoices(b);
  const expand = $("expand");
  const state = b.querySelector(".query-state"),
    count = $("matchCount");
  const list = $("rows");
  const pagers = [...b.querySelectorAll(".result-pages")];
  const firstIndex = new Map();
  const tests = r.tests.map((t, index) => {
    if (!firstIndex.has(t.file)) firstIndex.set(t.file, index);
    return {
      ...t,
      index,
      search: (t.file + " " + t.name).normalize().toLowerCase(),
    };
  });
  const update = () => {
    const open = !!list.querySelector("details:not([open])");
    const label =
      (pagers[0].hidden ? "" : "현재 구간 ") +
      (open ? "모두 펼치기" : "모두 접기");
    if (expand.title === label) return;
    expand.title = label;
    expand.setAttribute("aria-label", expand.title);
    expand.innerHTML = icon(open ? "Expand" : "Collapse");
  };
  const highlight = (e, active) => {
    const row = e.target.closest("article");
    if (!row) return;
    const index = Number(row.id.slice(5));
    const bars = $("bars");
    if (!bars || !bars.children.length) return;
    const file = $("fileMode")?.getAttribute("aria-pressed") === "true";
    const idx = file ? firstIndex.get(tests[index].file) : index;
    bars
      .querySelector('[data-test="' + idx + '"]')
      ?.classList.toggle("is-active", active);
  };
  $("rows").onmouseover = (e) => highlight(e, true);
  $("rows").onmouseout = (e) => highlight(e, false);
  expand.onclick = () => {
    const open = $("rows").querySelector("details:not([open])") != null;
    $("rows")
      .querySelectorAll("details")
      .forEach((group) => {
        group.open = open;
      });
    update();
  };
  const limit = 160;
  let pages = [],
    position = 0,
    totalMatches = 0,
    sort,
    reason;
  const severity = (tests) =>
    tests.some((t) => t.status === "failed")
      ? 0
      : tests.some((t) => t.status === "skipped")
        ? 1
        : 2;
  const fill = () => {
    dismissUndo();
    const q = $("query").value.trim().normalize().toLowerCase(),
      f = $("filter").value;
    const grouped = new Map();
    let matches = 0;
    tests.forEach((t) => {
      if (f && (f === "unstable" ? !t.unstable : f !== t.status)) return;
      if (q && !t.search.includes(q)) return;
      matches++;
      if (!grouped.has(t.file)) grouped.set(t.file, []);
      grouped.get(t.file).push(t);
    });
    sort = $("sort").value;
    const total = (rows) => rows.reduce((sum, t) => sum + t.durationMs, 0);
    const groupRows = [...grouped].sort((a, b) =>
      sort === "time"
        ? total(b[1]) - total(a[1])
        : sort === "name"
          ? a[0].localeCompare(b[0])
          : severity(a[1]) - severity(b[1]),
    );
    if (sort !== "status")
      for (const [, rows] of groupRows)
        rows.sort((a, b) =>
          sort === "time"
            ? b.durationMs - a.durationMs
            : a.name.localeCompare(b.name),
        );

    state.hidden = !q && !f;
    count.textContent = `전체 ${n(r.tests.length)}개 중 ${n(matches)}개`;
    reason =
      !q && f
        ? {
            failed: "실패한 테스트가 없습니다.",
            unstable: "반복 실행 중 결과가 바뀐 테스트가 없습니다.",
            skipped: "건너뛴 테스트가 없습니다.",
            passed: "통과한 테스트가 없습니다.",
          }[f]
        : "검색 조건에 맞는 테스트가 없습니다.";
    // Keep files together unless a single file exceeds a page. The file
    // heading and the chart always describe the full matching group.
    totalMatches = matches;
    pages = [];
    let seen = 0;
    for (const [file, rows] of groupRows) {
      for (let offset = 0; offset < rows.length; offset += limit) {
        const subset = rows.slice(offset, offset + limit);
        let page = pages.at(-1);
        if (!page || page.size + subset.length > limit) {
          page = { groups: [], size: 0, first: seen + 1 };
          pages.push(page);
        }
        page.groups.push({ file, rows, offset, subset });
        page.size += subset.length;
        seen += subset.length;
      }
    }
    renderPage(0);
    if (!matches && !state.hidden) {
      list.querySelector(".hint").scrollIntoView({ block: "nearest" });
    }
  };
  function renderPage(index) {
    position = index;
    list.dataset.page = String(position);
    const page = pages[position];
    for (const pager of pagers) {
      pager.hidden = pages.length < 2;
      if (pager.hidden) continue;
      pager.querySelector("span").textContent =
        `${n(page.first)}–${n(page.first + page.size - 1)} / ${n(totalMatches)}개`;
      pager.querySelector("button:first-child").disabled = index === 0;
      pager.querySelector("button:last-child").disabled =
        index === pages.length - 1;
    }
    list.innerHTML =
      (page?.groups || [])
        .map(({ file, rows, offset, subset }, i) => {
          const passed = rows.filter((t) => t.status === "passed").length;
          const state = ["failed", "skipped", "passed"][severity(rows)];
          const ratio =
            state === "passed"
              ? mark(state) + passed + "/" + rows.length
              : "통과 " + passed + "/" + rows.length;
          const duration = rows.reduce((total, t) => total + t.durationMs, 0);
          const open =
            state !== "passed" ||
            !b.querySelector(".query-state").hidden ||
            pages.length > 1 ||
            (i === 0 && (rows.length <= 8 || sort !== "status"));
          const part =
            rows.length > subset.length
              ? `<span class="file-slice">파일 내 ${n(offset + 1)}–${n(offset + subset.length)}번째</span>`
              : "";
          return `<details data-total="${rows.length}" ${open ? "open" : ""}><summary>${icon("ChevronDown")}<span class="source">${shortPath(file)}${part}</span><span class="ratio ${state}" aria-label="통과 ${passed}개, 전체 ${rows.length}개">${ratio}</span><time title="검색에 해당하는 파일 내 테스트 시간의 합계">${sec(duration)}</time></summary>
   ${subset
     .map(
       (
         t,
       ) => `<article tabindex="-1" id="case-${t.index}" class="${t.status}"><div class="test-line"><code class="ordinal">${String(t.index + 1).padStart(2, "0")}</code>${mark(t.status)}<span>${h(t.name)}</span><time>${sec(t.durationMs)}</time></div>
     ${t.trace ? `<small class="trace">회차별 결과　${t.trace.map(statusName).join(" → ")}</small>` : ""}
     ${t.message ? `<pre>${h(t.message)}</pre>` : ""}</article>`,
     )
     .join("")}</details>`;
        })
        .join("") || `<p class="hint">${reason}</p>`;
    $("rows")
      .querySelectorAll("details")
      .forEach((el) => (el.ontoggle = update));
    expand.disabled = !totalMatches;
    update();
  }
  list.setPage = (i) => {
    if (i >= 0 && i < pages.length && position !== i) renderPage(i);
  };
  list.revealTest = (index) => {
    if (list.querySelector("#case-" + index)) return;
    const page = pages.findIndex((p) =>
      p.groups.some((group) =>
        group.subset.some((test) => test.index === index),
      ),
    );
    list.setPage(page);
  };
  for (const pager of pagers) {
    pager.querySelectorAll("button").forEach(
      (button, i) =>
        (button.onclick = () => {
          list.setPage(position + (i ? 1 : -1));
          if (pager !== pagers[0]) {
            const target = pagers[0].querySelectorAll("button");
            target[target[i].disabled ? 1 - i : i].focus({
              preventScroll: true,
            });
            $("section").scrollIntoView({ block: "start" });
          }
        }),
    );
  }
  $("query").oninput = $("filter").onchange = $("sort").onchange = fill;
  $("clearTests").onclick = () => {
    $("query").value = "";
    $("filter").value = "";
    $("filter").dispatchEvent(new Event("change"));
    $("query").focus({ preventScroll: true });
  };
  fill();
}

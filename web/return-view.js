// One tab, one round trip. A fresh visit to the workspace still opens the
// latest run. Queries and filters never go into the URL or the database.
import { $ } from "./helpers.js";
import { syncChoice } from "./choices.js";
const slot = "proof.returnFromFold";

export function captureWorkspace({ selected, report, tab, inspected, panels }) {
  if (!selected || !report) return;
  const tests = panels.get("tests");
  return {
    key: selected,
    report: report.id,
    inspected,
    tab,
    y: window.scrollY,
    ref: $("ref")?.value,
    files: $("fileMode")?.getAttribute("aria-pressed") === "true",
    firstBar: $("bars")?.firstElementChild?.dataset.test,
    query: tests?.querySelector("#query")?.value,
    filter: tests?.querySelector("#filter")?.value,
    sort: tests?.querySelector("#sort")?.value,
    resultsPage: Number(tests?.querySelector("#rows")?.dataset.page || 0),
    changeQuery: panels.get("changed")?.querySelector("#changeQuery")?.value,
    expanded: tests
      ? [...tests.querySelectorAll("#rows details")].map((el) => el.open)
      : [],
  };
}
export function rememberWorkspace(state) {
  if (!state) return;
  try {
    sessionStorage.setItem(slot, JSON.stringify(state));
  } catch {}
}

export function takeWorkspace() {
  try {
    const value = sessionStorage.getItem(slot);
    sessionStorage.removeItem(slot);
    if (
      !value ||
      (document.referrer !== location.origin + "/fold.html" &&
        document.referrer !== location.origin + "/lab.html" &&
        performance.getEntriesByType("navigation")[0]?.type !== "back_forward")
    )
      return;
    const state = JSON.parse(value);
    if (
      ["tests", "changed", "history", "review"].includes(state?.tab) &&
      typeof state.key === "string" &&
      Number.isSafeInteger(state.report) &&
      (!state.inspected || state.inspected === state.report)
    )
      return state;
  } catch {}
}

export function restoreWorkspace(saved, navigate) {
  if (saved.ref && $("ref")?.querySelector('option[value="HEAD"]')) {
    $("ref").value = saved.ref === "HEAD" ? "HEAD" : "worktree";
    syncChoice($("ref"));
  }
  if (saved.query !== undefined) {
    navigate("tests");
    if ($("query")) {
      $("query").value = saved.query;
      $("filter").value = saved.filter;
      $("sort").value = saved.sort;
      syncChoice($("sort"));
      $("filter").dispatchEvent(new Event("change"));
      if (Number.isSafeInteger(saved.resultsPage))
        $("rows")?.setPage?.(saved.resultsPage);
      if (saved.expanded)
        document.querySelectorAll("#rows details").forEach((el, i) => {
          el.open = !!saved.expanded[i];
        });
    }
  }
  if (saved.changeQuery) {
    navigate("changed");
    if ($("changeQuery")) {
      $("changeQuery").value = saved.changeQuery;
      $("changeQuery").dispatchEvent(new Event("input"));
    }
  }
  navigate(saved.tab);
  window.scrollTo(0, saved.y);
}

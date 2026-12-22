import { closeChoice, enhanceChoices } from "./choices.js";
export const $ = (id) => document.getElementById(id);
export const h = (s = "") =>
  String(s).replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
// The local server sends no-store. Reuse the bundled symbols across tab
// changes so dynamically inserted controls have their icon on first paint.
let iconPath = "/icons.svg";
async function prepareIcons() {
  const response = await fetch(iconPath);
  if (!response.ok) return;
  const svg = new DOMParser().parseFromString(
    await response.text(),
    "image/svg+xml",
  ).documentElement;
  if (svg.localName !== "svg") return;
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("width", "0");
  svg.setAttribute("height", "0");
  svg.style.position = "absolute";
  document.body.prepend(svg);
  iconPath = "";
}
prepareIcons().catch(() => {}); // Keep external <use> references as a fallback.
export const icon = (id) =>
  `<svg class="ic" aria-hidden="true"><use href="${iconPath}#${id}"/></svg>`;
export const badge = (state) =>
  '<span class="badge ' +
  (state || "fresh") +
  '">' +
  ({
    pass: "통과",
    review: "검토 필요",
    block: "실패",
    error: "실행 오류",
    running: "실행 중",
  }[state] || "실행 전") +
  "</span>";
export const n = (d) =>
  Number(d).toLocaleString("ko-KR", { maximumFractionDigits: 2 });
export const dt = (d) =>
  new Date(d).toLocaleString("ko-KR", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
export const api = async (path = "", data) => {
  const res = await fetch(
    "/api/projects" + path,
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Proofrun": "local",
          },
          body: JSON.stringify(data),
        },
  ).catch(() => {
    throw Error(
      "로컬 서버에 연결할 수 없습니다. 서버를 확인하고 다시 시도하세요.",
    );
  });
  if (!res.ok) {
    const msg = (await res.json().catch(() => ({}))).detail;
    throw Error(
      typeof msg === "string"
        ? msg
        : "요청을 처리할 수 없습니다. 입력값과 서버를 확인하세요.",
    );
  }
  return res.json().catch(() => {
    throw Error("서버 응답을 읽지 못했습니다. 다시 시도하세요.");
  });
};
export function popup(title, content) {
  closeChoice();
  dismissToast();
  $("heading").textContent = title;
  $("body").innerHTML = content;
  enhanceChoices($("body"));
  if (!$("modal").open) $("modal").showModal();
  $("modal").scrollTop = 0;
}
export const close = () => $("modal").close();
$("modal").addEventListener("close", () => {
  if ($("modal").open) return;
  closeChoice();
  if ($("modal").contains($("toast"))) dismissToast();
});
$("close").onclick = close;
let timer;
export function dismissUndo() {
  if ($("toast").querySelector("button")) dismissToast();
}
export function dismissToast() {
  const t = $("toast");
  clearTimeout(timer);
  t.hidden = true;
  t.replaceChildren();
}
export function toast(s, actionLabel, action) {
  clearTimeout(timer);
  const t = $("toast");
  ($("modal").open ? $("modal") : document.body).append(t);
  t.textContent = s;
  if (action) {
    const button = document.createElement("button");
    button.textContent = actionLabel;
    button.onclick = () => {
      dismissToast();
      action();
    };
    t.append(button);
  }
  t.hidden = false;
  timer = setTimeout(dismissToast, action ? 8000 : 4200);
}
export function fail(err) {
  const node = $("formError");
  if (node && $("modal").open) {
    node.hidden = false;
    node.textContent = err.message || "입력을 확인하세요.";
  } else toast(err.message || "로컬 서버를 확인하세요.");
}
export const busy = async (btn, fn) => {
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    await fn();
  } catch (e) {
    fail(e);
  } finally {
    btn.disabled = false;
  }
};
export async function copy(text) {
  const modal = $("modal");
  const original = modal.open ? $("body").firstElementChild : null;
  const current = () =>
    original ? modal.open && original.isConnected : !modal.open;
  try {
    await navigator.clipboard.writeText(text);
    if (current()) toast("복사했습니다.");
  } catch {
    if (!current()) return;
    if (original && $("markdown")?.value === text) {
      $("markdown").select();
      toast(
        /Mac/.test(navigator.platform)
          ? "⌘C로 복사하세요."
          : "Ctrl+C로 복사하세요.",
      );
    } else {
      popup(
        "복사할 내용",
        '<textarea rows="14" readonly>' + h(text) + "</textarea>",
      );
      $("body").querySelector("textarea").select();
    }
  }
}
export function download(text, file) {
  const a = document.createElement("a");
  const url = URL.createObjectURL(
    new Blob([text], { type: "text/plain;charset=utf-8" }),
  );
  a.href = url;
  a.download = file;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}
export const label = {
  vitest: "Vitest",
  jest: "Jest",
  node: "Node.js",
  pytest: "pytest",
  unittest: "unittest",
};

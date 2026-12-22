// The select remains the form value and sizes its control. A single popup is
// mounted in the active dialog (or body) so it can extend beyond a narrow row.
let active;
// Use the same Lucide paths as icons.svg without a fetch on each menu open.
const check =
  '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>';
const chevron =
  '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

export function closeChoice(restoreFocus = false) {
  if (!active) return;
  const { list, button, events } = active;
  active = null;
  events.abort();
  list.remove();
  button.setAttribute("aria-expanded", "false");
  button.removeAttribute("aria-controls");
  button.removeAttribute("aria-activedescendant");
  if (restoreFocus && button.isConnected) button.focus({ preventScroll: true });
}

export function syncChoice(select) {
  const button = select.parentElement.querySelector(".choice-button");
  if (!button) return;
  const label = select.selectedOptions[0]?.text ?? "";
  if (button.textContent !== label) button.textContent = label;
  button.disabled = select.disabled;
  if (button.disabled && active?.button === button) closeChoice();
}

function place(button, list) {
  const bounds = button.getBoundingClientRect();
  const gap = 6,
    edge = 10;
  const w = document.documentElement.clientWidth;
  const h = window.innerHeight;
  if (!button.isConnected || bounds.bottom <= 0 || bounds.top >= h) {
    closeChoice();
    return;
  }
  list.style.minWidth = Math.min(bounds.width, w - edge * 2) + "px";
  const rightAligned =
    button.closest(".filter, .actions") && bounds.left > w / 2;
  const x = rightAligned ? bounds.right - list.offsetWidth : bounds.left;
  list.style.left =
    Math.max(edge, Math.min(x, w - edge - list.offsetWidth)) + "px";
  const above = bounds.top - gap - edge,
    below = h - bounds.bottom - gap - edge;
  const up = below < list.scrollHeight + 2 && above > below;
  list.style.maxHeight = Math.max(0, up ? above : below) + "px";
  list.style.top =
    (up ? bounds.top - list.offsetHeight - gap : bounds.bottom + gap) + "px";
}

function openChoice(button, select, key) {
  closeChoice();
  if (select.disabled || !select.options.length) return;
  const list = document.createElement("div");
  list.className = "choice-list";
  list.id = select.id + "-options";
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", button.getAttribute("aria-label"));
  const events = new AbortController();
  let index = select.selectedIndex;
  function move(to, scroll = true) {
    index = Math.max(0, Math.min(to, list.children.length - 1));
    const next = list.children[index];
    list.querySelector(".current")?.classList.remove("current");
    next.classList.add("current");
    button.setAttribute("aria-activedescendant", next.id);
    if (scroll) {
      if (next.offsetTop < list.scrollTop) list.scrollTop = next.offsetTop - 4;
      const bottom = next.offsetTop + next.offsetHeight;
      if (bottom > list.scrollTop + list.clientHeight)
        list.scrollTop = bottom - list.clientHeight + 4;
    }
  }
  function choose(i) {
    closeChoice(true);
    if (select.selectedIndex === i) return;
    select.selectedIndex = i;
    for (const name of ["input", "change"])
      select.dispatchEvent(new Event(name, { bubbles: true }));
  }
  for (const option of select.options) {
    const item = document.createElement("div");
    const i = option.index;
    item.id = list.id + "-" + i;
    item.setAttribute("role", "option");
    item.setAttribute("aria-selected", String(option.selected));
    item.innerHTML = check;
    const parts = option.text.match(/^(.*) \((\d+)\)$/);
    item.append(parts ? parts[1] : option.text);
    if (parts) {
      const count = document.createElement("span");
      count.textContent = parts[2];
      item.append(count);
    }
    item.onpointermove = (e) => {
      if (e.pointerType === "mouse" && index !== i) move(i, false);
    };
    item.onclick = () => choose(i);
    list.append(item);
  }
  button.focus({ preventScroll: true });
  (select.closest("dialog") || document.body).append(list);
  button.setAttribute("aria-expanded", "true");
  button.setAttribute("aria-controls", list.id);
  active = { button, list, events };
  const align = () => place(button, list);
  align();
  move(key === "Home" ? 0 : key === "End" ? list.children.length - 1 : index);
  list.onmousedown = (e) => e.preventDefault();
  const capture = { capture: true, signal: events.signal };
  const outside = (e) => {
    if (!button.contains(e.target) && !list.contains(e.target)) closeChoice();
  };
  document.addEventListener("pointerdown", outside, capture);
  document.addEventListener("focusin", outside, capture);
  window.addEventListener("resize", align, capture);
  window.addEventListener(
    "scroll",
    (e) => {
      if (e.target !== list) align();
    },
    capture,
  );
  let search = "",
    last = 0;
  document.addEventListener(
    "keydown",
    (e) => {
      if (e.key === "Tab") return closeChoice();
      if (e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return;
      e.stopPropagation();
      e.preventDefault();
      switch (e.key) {
        case "Escape":
          closeChoice(true);
          break;
        case "ArrowDown":
          move(index + 1);
          break;
        case "ArrowUp":
          move(index - 1);
          break;
        case "Home":
          move(0);
          break;
        case "End":
          move(list.children.length - 1);
          break;
        case "Enter":
        case " ":
          choose(index);
          break;
        default:
          if (e.key.length !== 1) return;
          search =
            (e.timeStamp - last < 600 ? search : "") + e.key.toLowerCase();
          last = e.timeStamp;
          const pos = Array.from(select.options).findIndex((o) =>
            o.text.toLowerCase().startsWith(search),
          );
          if (pos >= 0) move(pos);
      }
    },
    capture,
  );
}

export function enhanceChoices(root) {
  for (const select of root.querySelectorAll("select:not([multiple])")) {
    if (select.hasAttribute("aria-hidden")) continue;
    const label = select.labels[0];
    const name =
      select.getAttribute("aria-label") ||
      label?.firstChild?.textContent.trim() ||
      "";
    let wrap = select.closest(".choice");
    if (!wrap) {
      wrap = document.createElement("span");
      wrap.className = "choice";
      select.replaceWith(wrap);
      wrap.append(select);
      wrap.insertAdjacentHTML("beforeend", chevron);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "choice-button";
    button.id = select.id + "-button";
    button.setAttribute("role", "combobox");
    button.setAttribute("aria-label", name);
    button.setAttribute("aria-haspopup", "listbox");
    button.setAttribute("aria-expanded", "false");
    select.after(button);
    if (label) label.htmlFor = button.id;
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    select.onfocus = () => button.focus();
    select.addEventListener("change", () => syncChoice(select));
    button.onclick = () => {
      if (active?.button === button) closeChoice(true);
      else openChoice(button, select);
    };
    button.onkeydown = (e) => {
      if (["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
        e.preventDefault();
        openChoice(button, select, e.key);
      }
    };
    syncChoice(select);
  }
}

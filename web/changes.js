import { copy, h, icon, n } from "./helpers.js";

const actions = {
  added: "추가",
  deleted: "삭제",
  modified: "수정",
  untracked: "미추적",
  renamed: "이름 변경",
  conflict: "충돌",
};

const searchable = (text) => text.normalize().toLowerCase();

export function showChanges(container, src, report) {
  const files = src.changes;
  const scope = report ? `검증 #${h(report.id)} 시점` : "현재 작업 폴더";
  if (!files.length) {
    container.innerHTML = `<p class="note">${scope} · 변경 파일 0개</p>
      <p class="hint">${src.git ? "기록된 변경 사항이 없습니다." : "Git을 사용하지 않는 폴더입니다."}</p>`;
    return;
  }

  container.innerHTML = `
    <div class="changes-tools">
      <div class="search">${icon("Search")}<input type="search" id="changeQuery" autocomplete="off" aria-label="변경 파일 검색" placeholder="파일명 또는 경로 검색"></div>
      <span>${scope} · <output for="changeQuery"></output></span>
    </div>
    <div class="changes-list"></div>
    <p class="changes-empty hint" hidden>일치하는 파일이 없습니다. <button class="plain">검색 지우기</button></p>`;

  const input = container.querySelector("input");
  const count = container.querySelector("output");
  const list = container.querySelector(".changes-list");
  const empty = container.querySelector(".changes-empty");
  const names = files.map(({ path }) => searchable(path));
  list.innerHTML = files
    .map(({ path, status }, i) => {
      const split = path.lastIndexOf("/") + 1;
      return `<div class="file">${icon("FileCode2")}
      <span><span class="path">${h(path.slice(0, split))}</span>${h(path.slice(split))}</span>
      <small>${h(actions[status] ?? status)}</small>
      <button class="flat" data-index="${i}" title="상대 경로 복사" aria-label="상대 경로 복사 · ${h(path)}">${icon("Copy")}</button>
    </div>`;
    })
    .join("");
  list.onclick = (event) => {
    const button = event.target.closest("button[data-index]");
    if (button) copy(files[button.dataset.index].path);
  };
  const rows = Array.from(list.children);
  function filter() {
    const query = searchable(input.value.trim());
    let matches = 0;
    rows.forEach((row, i) => {
      const match = names[i].includes(query);
      if (row.hidden === match) row.hidden = !match;
      if (match) matches++;
    });
    count.textContent = query
      ? `${n(matches)} / ${n(files.length)}개`
      : `${n(files.length)}개`;
    empty.hidden = matches > 0;
    if (!matches) empty.scrollIntoView({ block: "nearest" });
  }
  input.oninput = filter;
  empty.querySelector("button").onclick = () => {
    input.value = "";
    filter();
    input.focus();
  };
  filter();
}

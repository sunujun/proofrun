const root = document.documentElement;
const readSetting = (key) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
root.dataset.appearance =
  readSetting("proof.appearance") === "day" ? "day" : "night";
// Apply desktop geometry before the stylesheet paints the shell.
root.classList.toggle("compact", readSetting("proof.compact") === "1");
window.addEventListener("DOMContentLoaded", () => {
  const btn = document.getElementById("theme");
  function update() {
    const isDark = root.dataset.appearance === "night";
    btn.title = isDark ? "밝은 테마로 전환" : "어두운 테마로 전환";
    btn.setAttribute("aria-label", btn.title);
    btn.innerHTML = `<svg aria-hidden="true" class="ic"><use href="/icons.svg#${isDark ? "Sun" : "Moon"}"/></svg>`;
  }
  btn.onclick = () => {
    root.dataset.appearance =
      root.dataset.appearance === "night" ? "day" : "night";
    try {
      localStorage.setItem("proof.appearance", root.dataset.appearance);
    } catch {}
    update();
  };
  window.addEventListener("pageshow", (event) => {
    if (!event.persisted) return;
    root.dataset.appearance =
      readSetting("proof.appearance") === "day" ? "day" : "night";
    update();
  });
  update();
});

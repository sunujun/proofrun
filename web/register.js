import { $, h, api, popup, close, toast, label } from "./helpers.js";
import { syncChoice } from "./choices.js";

const formError =
  '<p hidden class="errorText" id="formError" role="alert"></p>';
const active = (node) => node.isConnected && $("modal").open;

export function register(existing, select) {
  const engines = Object.entries(label)
    .map(
      ([id, title]) =>
        `<option value="${id}" ${existing?.engine === id ? "selected" : ""}>${title}</option>`,
    )
    .join("");
  popup(
    existing ? "프로젝트 설정" : "프로젝트 등록",
    `<form id="register">
      <label for="folder">프로젝트 폴더</label>
      <div class="row"><input id="folder" required placeholder="~/Documents/my-project"
        aria-describedby="folderHint folderError" value="${h(existing?.path)}" ${existing ? "readonly" : ""}>
        <button id="inspect" type="button">감지</button></div>
      <p hidden class="errorText" id="folderError" role="alert"></p>
      <p class="hint" id="folderHint">${
        existing
          ? "폴더 경로는 변경할 수 없습니다. 다른 폴더는 새 프로젝트로 등록하세요."
          : "대상 폴더에서 pwd로 확인한 경로를 붙여 넣고 Enter를 누르세요. Mac에서는 Finder에서 ⌥⌘C로 복사할 수 있습니다."
      }</p>
      <label for="name">표시 이름</label>
      <input maxlength="60" id="name" value="${h(existing?.label)}" placeholder="기본값은 폴더 이름입니다">
      <label for="engine">테스트 실행기</label>
      <select id="engine"><option value="auto">자동 감지</option>${engines}</select>
      <p id="detected" class="hint" aria-live="polite"></p>
      <div class="explain">${existing ? "저장하면 이 프로젝트의 자동 감시가 꺼집니다." : "이미 등록한 폴더를 저장하면 설정이 바뀌고 자동 감시가 꺼집니다."} 코드를 임시 폴더에 복사하며 이 Mac에 설치된 의존성과 사용자 권한으로 테스트를 실행합니다.</div>
      <label class="line"><input required type="checkbox" id="trust">직접 관리하거나 신뢰하는 코드입니다.</label>
      ${formError}
      <div class="row end">
        ${existing ? '<button type="button" id="forget" class="danger">등록 해제</button>' : ""}
        <button type="submit" class="primary" id="save">저장</button>
      </div>
    </form>`,
  );

  const form = $("register"),
    input = $("folder"),
    name = $("name");
  const inspect = $("inspect"),
    engine = $("engine"),
    trust = $("trust");
  const detected = $("detected"),
    save = $("save"),
    error = $("folderError");
  const path = () =>
    input.value
      .trim()
      .replace(/^["']|["']$/g, "")
      .trim();
  let revision = 0,
    manualName = !!existing,
    manualEngine = false;
  function folderError(message = "") {
    error.textContent = message;
    error.hidden = !message;
    input.setAttribute("aria-invalid", String(!!message));
    if (message) input.focus();
  }
  name.oninput = () => {
    manualName = !!name.value.trim();
  };
  engine.addEventListener("change", () => {
    manualEngine = true;
  });
  input.oninput = () => {
    // Any pending inspection, inferred values and trust belong to the old folder.
    revision++;
    folderError();
    $("formError").hidden = true;
    detected.textContent = "";
    if (!manualName) name.value = "";
    engine.value = "auto";
    manualEngine = false;
    syncChoice(engine);
    trust.checked = false;
    inspect.disabled = !path();
    save.disabled = false;
  };

  inspect.disabled = !path();
  input.onkeydown = (event) => {
    if (event.key !== "Enter" || event.isComposing) return;
    event.preventDefault();
    if (path()) inspect.click();
    else folderError("프로젝트 폴더 경로를 입력하세요.");
  };
  inspect.onclick = async () => {
    const request = ++revision;
    const current = () => active(form) && request === revision;
    inspect.disabled = save.disabled = true;
    folderError();
    $("formError").hidden = true;
    detected.textContent = "";
    try {
      const result = await api("/inspect", { folder: path() });
      if (!current()) return;
      if (!manualName) name.value = result.label;
      if (!manualEngine) {
        engine.value = result.engines[0] || "auto";
        syncChoice(engine);
      }
      detected.textContent = result.engines.length
        ? "감지한 실행기 · " + result.engines.map((id) => label[id]).join(", ")
        : "자동 감지하지 못했습니다. 실행기를 직접 선택할 수 있습니다.";
    } catch (err) {
      if (current()) folderError(err.message);
    } finally {
      if (current()) inspect.disabled = save.disabled = false;
    }
  };

  form.onsubmit = (event) => {
    event.preventDefault();
    if (!path()) return folderError("프로젝트 폴더 경로를 입력하세요.");
    persist(
      save,
      "",
      {
        folder: path(),
        label: name.value,
        engine: engine.value,
        trusted: trust.checked,
      },
      select,
    );
  };
  if (existing) $("forget").onclick = () => popupForget(existing, select, form);
  (existing ? name : input).focus({ preventScroll: true });
}

function popupForget(project, select, form) {
  popup(
    "등록 해제",
    `<p>${h(project.label)}의 로컬 검증 기록과 설정을 지웁니다. 원본 프로젝트는 유지됩니다.</p>
      ${formError}<div class="row end"><button id="cancelForget">취소</button><button class="danger" id="yes">등록과 기록 지우기</button></div>`,
  );
  $("cancelForget").onclick = () => {
    $("heading").textContent = "프로젝트 설정";
    $("body").replaceChildren(form);
    $("forget").focus();
  };
  $("cancelForget").focus();
  const yes = $("yes");
  yes.onclick = () => persist(yes, "/" + project.key + "/forget", {}, select);
}

async function persist(button, url, data, select) {
  if (button.disabled) return;
  const controls = Array.from(
    $("body").querySelectorAll("button:enabled, input:enabled, select:enabled"),
  );
  controls.forEach((el) => {
    el.disabled = true;
  });
  try {
    const result = await api(url, data);
    if (!active(button)) return;
    close();
    await select(url ? null : result.key, null, "tests");
    if (!url) toast("프로젝트를 저장했습니다.");
  } catch (error) {
    if (!active(button)) return;
    controls.forEach((el) => {
      el.disabled = false;
    });
    $("formError").textContent = error.message;
    $("formError").hidden = false;
    $("formError").scrollIntoView({ block: "nearest" });
  }
}

// Local, read-only text contrast smoke test. Uses solid CSS backgrounds, not pixels.
import { base, mockWorkspace } from "./ui-fixtures.mjs";
import { chromium } from "playwright";

async function inspectText() {
  await document.fonts.ready;
  await new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(resolve)),
  );
  const ctx = document
    .createElement("canvas")
    .getContext("2d", { willReadFrequently: true });
  function color(css) {
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = css;
    ctx.fillRect(0, 0, 1, 1);
    return Array.from(ctx.getImageData(0, 0, 1, 1).data, (x) => x / 255);
  }
  function luminance(rgb) {
    return rgb
      .slice(0, 3)
      .reduce(
        (sum, x, i) =>
          sum +
          [0.2126, 0.7152, 0.0722][i] *
            (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4),
        0,
      );
  }
  const mix = (fg, bg, alpha) =>
    bg.map((x, i) => alpha * fg[i] + (1 - alpha) * x);
  const layers = new Map();
  function background(el) {
    if (!el) return [1, 1, 1];
    if (!layers.has(el)) {
      const bg = color(getComputedStyle(el).backgroundColor);
      layers.set(
        el,
        bg[3] === 1 ? bg : mix(bg, background(el.parentElement), bg[3]),
      );
    }
    return layers.get(el);
  }
  const failures = [];
  let tested = 0;
  for (const el of document.querySelectorAll("body *")) {
    if (
      el.closest("svg,option,:disabled,[hidden]") ||
      !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) ||
      !el.getClientRects().length
    )
      continue;
    const placeholder = el.matches(":placeholder-shown");
    if (
      !placeholder &&
      !el.matches("select,textarea,input") &&
      !Array.from(el.childNodes).some(
        (node) => node.nodeType === 3 && node.data.trim(),
      )
    )
      continue;
    const style = getComputedStyle(el, placeholder ? "::placeholder" : null);
    const size = parseFloat(style.fontSize);
    const target =
      size >= 24 || (size >= 56 / 3 && +style.fontWeight >= 700) ? 3 : 4.5;
    const bg = background(el),
      ink = color(style.color);
    const a = luminance(bg),
      b = luminance(mix(ink, bg, ink[3] * Number(style.opacity)));
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    tested++;
    if (ratio >= target) continue;
    const part = (e) =>
      e.id
        ? "#" + CSS.escape(e.id)
        : e.localName +
          (e.classList[0] ? "." + CSS.escape(e.classList[0]) : "");
    const selector =
      (el.id ? "" : part(el.parentElement) + " > ") +
      part(el) +
      (placeholder ? "::placeholder" : "");
    failures.push({ selector, ratio, target });
  }
  return {
    theme:
      luminance(background(document.querySelector("main"))) < 0.18
        ? "dark"
        : "light",
    tested,
    failures,
  };
}

const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    colorScheme: "light",
    locale: "ko-KR",
    reducedMotion: "reduce",
    serviceWorkers: "block",
  });
  const errors = [];
  await mockWorkspace(page, errors);
  await page.goto(base);
  await page
    .locator("#rows details")
    .first()
    .waitFor({ state: "attached", timeout: 7000 });
  const unique = new Map();
  const themes = new Set();
  for (let pass = 0; pass < 2; pass++) {
    await page.setViewportSize({ width: 1440, height: 940 });
    if (pass) {
      const toggle = page.locator("#theme");
      if (!(await toggle.isVisible())) {
        console.log(
          "No visible #theme at 1440px. Only the initial theme was checked.",
        );
        break;
      }
      await toggle.click();
      await page.mouse.move(0, 0);
    }
    for (const width of [1440, 821, 375]) {
      await page.setViewportSize({ width, height: width === 1440 ? 940 : 844 });
      const { theme, tested, failures } = await page.evaluate(inspectText);
      themes.add(theme);
      console.log(
        theme,
        width,
        tested + " text elements, " + failures.length + " below target",
      );
      for (const issue of failures) {
        const key = theme + " " + issue.selector;
        if (!unique.has(key) || unique.get(key).ratio > issue.ratio)
          unique.set(key, { ...issue, width });
      }
    }
  }
  if (themes.size < 2)
    console.warn("Only one main background brightness detected.");
  for (const [key, { ratio, target, width }] of [...unique]
    .sort((a, b) => a[1].ratio - b[1].ratio)
    .slice(0, 10))
    console.log(key, width + "px", ratio.toFixed(3) + " < " + target);
  if (errors.length) throw Error(errors.join(", "));
  if (unique.size) process.exitCode = 1;
} finally {
  await browser.close();
}

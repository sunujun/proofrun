// Use an ephemeral static server. The test suite stubs API requests in Chromium.
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname } from "node:path";
const types = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
};
let server;
if (!process.env.PROOFRUN_URL) {
  server = createServer(async (req, res) => {
    const path = req.url.split("?", 1)[0];
    const name = path === "/" ? "index.html" : path.slice(1);
    const mime = types[extname(name)];
    if (req.method === "GET" && mime && /^[a-z0-9_.-]+$/i.test(name)) {
      try {
        const bytes = await readFile(
          new URL("../web/" + name, import.meta.url),
        );
        res.writeHead(200, { "Content-Type": mime }).end(bytes);
        return;
      } catch {}
    }
    res.writeHead(404).end();
  });
  await new Promise((resolve, reject) =>
    server.on("error", reject).listen(0, "127.0.0.1", resolve),
  );
  process.env.PROOFRUN_URL = "http://127.0.0.1:" + server.address().port;
}
try {
  const suites = [
    "rail",
    "chart-motion",
    "design-check",
    "choices",
    "changes",
    "contrast",
    "journeys",
    "interactions",
    "registration",
    "ui-states",
    "qa-tools",
    "qa-results",
    "large-results",
    "workspace-races",
    "studio",
    "tool-journey",
  ];
  for (const suite of suites) {
    console.log("Running", suite);
    await import("./" + suite + ".mjs");
  }
} finally {
  server?.close();
}

import { execFileSync, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import {
  appendFileSync,
  chmodSync,
  existsSync,
  mkdirSync,
  readFileSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));
const dir = join(root, ".pg");
const data = join(dir, "data");
const file = join(dir, "dsn");
const pkg = join(
  root,
  `node_modules/@embedded-postgres/${process.platform}-${process.arch}/native/bin`,
);
const ctl = join(pkg, "pg_ctl");
const command = process.argv[2] ?? "status";
const options = {
  cwd: dir,
  stdio: ["ignore", "inherit", "inherit"],
  timeout: 45000,
};
const running = () =>
  existsSync(join(data, "PG_VERSION")) &&
  spawnSync(ctl, ["-D", data, "status"], { cwd: dir, stdio: "ignore" })
    .status === 0;

function init() {
  if (existsSync(join(data, "PG_VERSION"))) {
    if (!existsSync(file))
      throw Error(
        "기존 데이터베이스의 .pg/dsn 파일을 찾을 수 없습니다. 백업에서 복원하세요.",
      );
    return;
  }
  const password = randomBytes(32).toString("hex");
  const temp = join(dir, "temporary-password");
  writeFileSync(temp, password + "\n", { mode: 0o600, flag: "wx" });
  try {
    execFileSync(
      join(pkg, "initdb"),
      [
        "-D",
        data,
        "--encoding=UTF8",
        "--locale=C",
        "--username=review",
        "--auth=scram-sha-256",
        "--pwfile=" + temp,
      ],
      options,
    );
  } finally {
    unlinkSync(temp);
  }
  // Socket paths are relative to the cluster directory. Disable all TCP listeners.
  appendFileSync(
    join(data, "postgresql.conf"),
    [
      "",
      "listen_addresses = ''",
      "unix_socket_directories = '..'",
      "unix_socket_permissions = 0700",
      "port = 55427",
      "shared_buffers = 24MB",
      "max_connections = 20",
      "",
    ].join("\n"),
  );
  saveConnection(password);
}

function saveConnection(password) {
  const uri = `postgresql://review:${password}@localhost/postgres?host=${encodeURIComponent(dir)}&port=55427&connect_timeout=3`;
  writeFileSync(file, uri + "\n", { mode: 0o600 });
  chmodSync(file, 0o600);
}

// The socket moves with the checkout. Keep the password and update only
// the generated connection string, never the user's external DATABASE_URL.
function refreshConnection() {
  const saved = readFileSync(file, "utf8").trim();
  const match = saved.match(
    /^postgresql:\/\/review:([0-9a-f]{64})@localhost\/postgres\?host=([^&]+)&/,
  );
  if (!match) throw Error(".pg/dsn 형식을 확인하세요.");
  if (match[2] !== encodeURIComponent(dir)) saveConnection(match[1]);
}

function check() {
  if (!running())
    throw Error(
      "내장 PostgreSQL이 실행 중이 아닙니다. ./start.sh 로 서버를 켜세요.",
    );
  execFileSync(
    join(root, ".venv/bin/python"),
    [
      "-c",
      [
        "from pathlib import Path",
        "import psycopg",
        "with psycopg.connect(Path('dsn').read_text().strip()) as conn:",
        "    row = conn.execute(\"SELECT version(), inet_server_addr() IS NULL, current_setting('listen_addresses')\").fetchone()",
        '    if not row[1] or row[2]: raise RuntimeError("Expected a private Unix socket")',
        '    print(" ".join(row[0].split()[:2]), "ready on private socket")',
      ].join("\n"),
    ],
    options,
  );
}

function main() {
  if (!existsSync(ctl)) {
    throw Error(
      `내장 PostgreSQL을 찾지 못했습니다 (${process.platform}-${process.arch}). ./setup.sh 를 실행하거나 DATABASE_URL로 별도 PostgreSQL을 지정하세요.`,
    );
  }
  if (process.getuid?.() === 0)
    throw Error("내장 PostgreSQL은 일반 사용자 계정에서 실행하세요.");
  if (command === "check-install") {
    execFileSync(ctl, ["--version"], { stdio: "inherit" });
    return;
  }
  process.umask(0o077);
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  chmodSync(dir, 0o700);
  if (command === "start") {
    if (Buffer.byteLength(join(dir, ".s.PGSQL.55427")) >= 104) {
      throw Error(
        "내장 PostgreSQL 소켓 경로가 너무 깁니다. 더 짧은 경로(예: ~/proofrun)로 옮기거나 DATABASE_URL을 지정하세요.",
      );
    }
    if (!running()) {
      init();
      refreshConnection();
      execFileSync(
        ctl,
        ["-D", data, "-l", join(dir, "server.log"), "-w", "-t", "30", "start"],
        options,
      );
    }
    check();
  } else if (command === "stop") {
    if (running())
      execFileSync(
        ctl,
        ["-D", data, "-m", "fast", "-w", "-t", "30", "stop"],
        options,
      );
  } else if (command === "status") {
    check();
  } else {
    throw Error("Usage: node pg-local.mjs start|status|stop");
  }
}

try {
  main();
} catch (error) {
  console.error(
    "Proofrun ·",
    error.code === "ENOENT"
      ? "설치 파일을 찾을 수 없습니다. ./setup.sh 를 실행하세요."
      : error.message,
  );
  process.exitCode = 1;
}

"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const platform = require("../npm/lib/platform.js");
const hosttools = require("../npm/lib/hosttools.js");
const installLib = require("../npm/lib/install.js");
const update = require("../npm/lib/update.js");

const TABLE = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "clogem", "data", "host_tools.json"), "utf8"),
);

function tmp(prefix) {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

// ---------------------------------------------------------------- Node version (#49)
test("Node below 20 is refused with a message that names nvm and the version", () => {
  assert.equal(platform.checkNode("20.0.0").ok, true);
  assert.equal(platform.checkNode("22.22.2").ok, true);
  for (const v of ["18.19.1", "19.9.0", "16.20.2"]) {
    const r = platform.checkNode(v);
    assert.equal(r.ok, false);
    assert.match(r.message, new RegExp(v.replace(/\./g, "\\.")));
    assert.match(r.message, /Node(\.js)? 20/);
    assert.match(r.message, /nvm/);
  }
});

test("package.json and the table agree on the minimum Node", () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "package.json"), "utf8"));
  assert.equal(pkg.engines.node, ">=20");
  assert.equal(TABLE.min_node, 20);
  assert.equal(pkg.os, undefined, "an os field would block WSL and hide the WSL message");
});

// ---------------------------------------------------------------- WSL only (#50)
test("native Windows gets the WSL message and WSL itself is treated as Linux", () => {
  assert.equal(platform.isNativeWindows("win32"), true);
  assert.equal(platform.isNativeWindows("linux"), false);
  const msg = platform.nativeWindowsMessage();
  assert.match(msg, /WSL/);
  assert.match(msg, /wsl --install/);
  assert.match(msg, /npm install -g @shywolf\/clogem/);
  assert.equal(platform.isWsl({ WSL_DISTRO_NAME: "Ubuntu" }, ""), true);
  assert.equal(platform.isWsl({}, "Linux version 5.15.0-microsoft-standard-WSL2"), true);
  assert.equal(platform.isWsl({}, "Linux version 6.8.0-generic"), false);
});

test("WSL warnings cover /mnt/c projects and a Windows-side npm", () => {
  const none = platform.wslWarnings({ isWsl: false, cwd: "/mnt/c/x", pkgRoot: "/mnt/c/npm" });
  assert.deepEqual(none, []);
  const clean = platform.wslWarnings({ isWsl: true, cwd: "/home/u/proj", pkgRoot: "/home/u/.nvm/lib/clogem" });
  assert.deepEqual(clean, []);
  const bad = platform.wslWarnings({ isWsl: true, cwd: "/mnt/c/Users/u/proj", pkgRoot: "/mnt/c/Users/u/AppData/npm/clogem" });
  assert.equal(bad.length, 2);
  assert.match(bad[0], /\/mnt\/c/);
  assert.match(bad[1], /Windows/);
});

// ---------------------------------------------------------------- one table, consent (#48, #62)
const exists = (...present) => (name) => present.includes(name);

test("every manager in the table produces a Python install command", () => {
  for (const [name, mgr] of Object.entries(TABLE.managers)) {
    const plat = name === "brew" ? "darwin" : "linux";
    const present = name === "brew" ? ["brew"] : [name, "sudo"];
    const plan = hosttools.pythonInstallPlan({
      platform: plat, table: TABLE, commandExists: exists(...present), uid: 1000, interactive: true, assumeYes: false,
    });
    assert.equal(plan.kind, "ask", name);
    const expected = [...(mgr.sudo ? ["sudo"] : []), ...mgr.command, ...mgr.packages.python];
    assert.deepEqual(plan.cmd, expected, name);
    assert.equal(plan.display, expected.join(" "));
  }
});

test("root never gets sudo, and a missing sudo is reported instead of failing later", () => {
  const root = hosttools.pythonInstallPlan({
    platform: "linux", table: TABLE, commandExists: exists("apt-get"), uid: 0, interactive: true, assumeYes: false,
  });
  assert.equal(root.cmd[0], "apt-get");
  const nosudo = hosttools.pythonInstallPlan({
    platform: "linux", table: TABLE, commandExists: exists("apt-get"), uid: 1000, interactive: true, assumeYes: false,
  });
  assert.equal(nosudo.kind, "print");
  assert.match(nosudo.note, /sudo is not installed/);
  assert.match(nosudo.display, /^apt-get install/);
});

test("nothing is installed without a yes: ask, print, or run only with --yes", () => {
  const base = { platform: "linux", table: TABLE, commandExists: exists("dnf", "sudo"), uid: 1000 };
  assert.equal(hosttools.pythonInstallPlan({ ...base, interactive: true, assumeYes: false }).kind, "ask");
  assert.equal(hosttools.pythonInstallPlan({ ...base, interactive: false, assumeYes: false }).kind, "print");
  assert.equal(hosttools.pythonInstallPlan({ ...base, interactive: false, assumeYes: true }).kind, "run");
  assert.equal(hosttools.pythonInstallPlan({ ...base, interactive: true, assumeYes: true }).kind, "run");
});

test("no package manager means no plan, and the first match in the table order wins", () => {
  const none = hosttools.pythonInstallPlan({
    platform: "linux", table: TABLE, commandExists: exists("sudo"), uid: 1000, interactive: true, assumeYes: false,
  });
  assert.equal(none.kind, "none");
  const both = hosttools.pythonInstallPlan({
    platform: "linux", table: TABLE, commandExists: exists("pacman", "apt-get", "sudo"), uid: 1000, interactive: true, assumeYes: false,
  });
  assert.equal(both.cmd[1], "apt-get");
  const mac = hosttools.pythonInstallPlan({
    platform: "darwin", table: TABLE, commandExists: exists("/opt/homebrew/bin/brew"), uid: 501, interactive: true, assumeYes: false,
  });
  assert.deepEqual(mac.cmd, ["/opt/homebrew/bin/brew", "install", "python@3.12"]);
});

test("the help and version flags never trigger a package install", () => {
  for (const args of [["--help"], ["-h"], ["--version"], ["-V"], ["doctor"]]) {
    assert.equal(hosttools.needsApp(args), false, args.join(" "));
  }
  for (const args of [[], ["setup"], ["run", "x"], ["/build"], ["key", "gemini"]]) {
    assert.equal(hosttools.needsApp(args), true, args.join(" "));
  }
});

// ---------------------------------------------------------------- lock, versions, sessions (#47)
test("a second installer waits for the lock, then gets it once the first lets go", async () => {
  const dir = tmp("clogem-lock-");
  const lock = path.join(dir, "install.lock");
  const first = installLib.acquireLock(lock, { isAlive: () => true });
  assert.ok(first);
  assert.equal(installLib.acquireLock(lock, { isAlive: () => true }), null);
  setTimeout(() => first.release(), 120);
  const second = await installLib.waitForLock(lock, { isAlive: () => true, pollMs: 30, timeoutMs: 5000 });
  assert.ok(second);
  second.release();
  assert.equal(fs.existsSync(lock), false);
});

test("a lock left by a dead process or an old one is taken over", () => {
  const dir = tmp("clogem-lock-");
  const lock = path.join(dir, "install.lock");
  fs.writeFileSync(lock, JSON.stringify({ pid: 999999, at: Date.now() }));
  const got = installLib.acquireLock(lock, { isAlive: () => false });
  assert.ok(got);
  got.release();
  fs.writeFileSync(lock, JSON.stringify({ pid: 1, at: Date.now() - 2 * 3600 * 1000 }));
  const stale = installLib.acquireLock(lock, { isAlive: () => true, staleMs: 60 * 60 * 1000 });
  assert.ok(stale);
  stale.release();
});

test("the active install switches by one atomic pointer write", () => {
  const dir = tmp("clogem-cur-");
  assert.equal(installLib.readCurrent(dir), null);
  installLib.writeCurrentAtomic(dir, "0.1.9-aaa");
  assert.equal(installLib.readCurrent(dir), "0.1.9-aaa");
  installLib.writeCurrentAtomic(dir, "0.2.0-bbb");
  assert.equal(installLib.readCurrent(dir), "0.2.0-bbb");
  assert.deepEqual(fs.readdirSync(dir).sort(), ["current"], "no temp file is left behind");
});

test("a pointer to a folder with no working venv is not 'ready'", () => {
  const dir = tmp("clogem-ready-");
  fs.mkdirSync(path.join(dir, "versions", "0.1.9-a", "venv", "bin"), { recursive: true });
  installLib.writeCurrentAtomic(dir, "0.1.9-a");
  assert.equal(installLib.readyVersion(dir, "0.1.9"), null);
  fs.writeFileSync(path.join(dir, "versions", "0.1.9-a", "venv", "bin", "clogem"), "#!/bin/sh\n");
  assert.equal(installLib.readyVersion(dir, "0.1.9"), "0.1.9-a");
  assert.equal(installLib.readyVersion(dir, "0.2.0"), null, "a different package version is not ready");
});

test("pruning keeps the active version and any version a live session uses", () => {
  const dir = tmp("clogem-prune-");
  const versions = path.join(dir, "versions");
  for (const v of ["0.1.8-a", "0.1.9-b", "0.2.0-c", "partial-d"]) {
    fs.mkdirSync(path.join(versions, v), { recursive: true });
  }
  installLib.registerSession(dir, "0.1.9-b", 4242);
  installLib.registerSession(dir, "0.1.8-a", 9999); // dead process
  installLib.writeCurrentAtomic(dir, "0.2.0-c");
  const removed = installLib.pruneVersions(dir, { isAlive: (pid) => pid === 4242 });
  assert.deepEqual(removed.sort(), ["0.1.8-a", "partial-d"]);
  assert.deepEqual(fs.readdirSync(versions).sort(), ["0.1.9-b", "0.2.0-c"]);
  assert.deepEqual(fs.readdirSync(path.join(dir, "sessions")), ["4242"], "dead sessions are forgotten");
});

test("pip failures are explained: network, proxy and private index", () => {
  assert.match(installLib.pipFailureHint("Could not find a version that satisfies the requirement x"), /index|network|proxy/i);
  assert.match(installLib.pipFailureHint("ProxyError('Cannot connect to proxy.'"), /proxy/i);
  assert.match(installLib.pipFailureHint("Connection timed out"), /network/i);
  assert.match(installLib.pipFailureHint("No space left on device"), /disk space/i);
  assert.equal(installLib.pipFailureHint("some other error"), "");
});

test("the install log never contains a key-shaped secret", () => {
  const redacted = installLib.redactLog("pip config: index-url=https://user:hunter2@pypi.example/simple token=sk-abcdefghijklmnopqrstuvwxyz123456");
  assert.doesNotMatch(redacted, /hunter2/);
  assert.doesNotMatch(redacted, /sk-abcdefghijklmnop/);
});

test("phase lines say which step of how many, with a size and time estimate on the first", () => {
  assert.match(installLib.phaseLine(1, 3, "Creating the environment"), /\[1\/3\] Creating the environment/);
  assert.match(installLib.firstRunNotice(), /First start/);
  assert.match(installLib.firstRunNotice(), /about a minute/);
  assert.match(installLib.firstRunNotice(), /200 MB/);
});

// ---------------------------------------------------------------- update (#46, #76)
test("the install method is read from the real path of the package", () => {
  const cases = [
    ["/usr/lib/node_modules/@shywolf/clogem", "npm"],
    ["/home/u/.nvm/versions/node/v22/lib/node_modules/@shywolf/clogem", "npm"],
    ["/home/u/.local/share/pnpm/global/5/node_modules/@shywolf/clogem", "pnpm"],
    ["/home/u/.local/share/pnpm/global/5/.pnpm/@shywolf+clogem@0.1.9/node_modules/@shywolf/clogem", "pnpm"],
    ["/home/u/.config/yarn/global/node_modules/@shywolf/clogem", "yarn"],
    ["/home/u/.bun/install/global/node_modules/@shywolf/clogem", "bun"],
    ["/home/u/.volta/tools/image/packages/@shywolf/clogem/lib/node_modules/@shywolf/clogem", "volta"],
    ["/home/u/.npm/_npx/abc123/node_modules/@shywolf/clogem", "npx"],
    ["/home/u/code/CloGem/npm-cli", "source"],
  ];
  for (const [p, expected] of cases) {
    assert.equal(update.detectInstallMethod(p), expected, p);
  }
});

test("each install method gets its own update command, and npx and source get guidance only", () => {
  assert.deepEqual(update.updateCommand("npm").cmd, ["npm", "install", "-g", "@shywolf/clogem@latest"]);
  assert.deepEqual(update.updateCommand("pnpm").cmd, ["pnpm", "add", "-g", "@shywolf/clogem@latest"]);
  assert.deepEqual(update.updateCommand("yarn").cmd, ["yarn", "global", "add", "@shywolf/clogem@latest"]);
  assert.deepEqual(update.updateCommand("bun").cmd, ["bun", "add", "-g", "@shywolf/clogem@latest"]);
  assert.deepEqual(update.updateCommand("volta").cmd, ["volta", "install", "@shywolf/clogem@latest"]);
  assert.equal(update.updateCommand("npx").cmd, null);
  assert.match(update.updateCommand("npx").guidance, /npx @shywolf\/clogem@latest/);
  assert.equal(update.updateCommand("source").cmd, null);
  assert.match(update.updateCommand("source").guidance, /git pull/);
});

test("versions compare numerically, not as text", () => {
  assert.equal(update.compareVersions("0.1.9", "0.1.9"), 0);
  assert.equal(update.compareVersions("0.1.9", "0.1.10"), -1);
  assert.equal(update.compareVersions("0.2.0", "0.1.10"), 1);
  assert.equal(update.compareVersions("1.0.0", "0.9.9"), 1);
  assert.equal(update.compareVersions("0.1.9", "0.1.9-beta.1"), 1);
});

test("the plan says already-latest without touching anything", () => {
  const plan = update.updatePlan({ installed: "0.1.9", latest: "0.1.9", method: "npm", prefixWritable: true });
  assert.equal(plan.action, "none");
  assert.match(plan.message, /Already on 0\.1\.9\./);
  const newer = update.updatePlan({ installed: "0.2.0", latest: "0.1.9", method: "npm", prefixWritable: true });
  assert.equal(newer.action, "none");
  assert.match(newer.message, /newer than the published/);
});

test("an available update shows old to new and the release notes", () => {
  const plan = update.updatePlan({ installed: "0.1.9", latest: "0.2.0", method: "npm", prefixWritable: true });
  assert.equal(plan.action, "run");
  assert.match(plan.message, /0\.1\.9 -> 0\.2\.0/);
  assert.match(plan.notesUrl, /releases/);
  assert.deepEqual(plan.cmd, ["npm", "install", "-g", "@shywolf/clogem@latest"]);
});

test("a non-writable npm prefix never produces the command that would fail again", () => {
  const plan = update.updatePlan({
    installed: "0.1.9", latest: "0.2.0", method: "npm", prefixWritable: false, prefix: "/usr", home: "/home/u",
  });
  assert.equal(plan.action, "needs-prefix");
  assert.match(plan.message, /not writable/);
  assert.deepEqual(plan.userPrefixCmd, ["npm", "install", "-g", "--prefix", "/home/u/.local", "@shywolf/clogem@latest"]);
  assert.match(plan.sudoCommand, /^sudo npm install -g/);
  assert.match(plan.message, /nvm/);
});

test("guidance-only methods and unknown versions are explained, not guessed", () => {
  const npx = update.updatePlan({ installed: "0.1.9", latest: "0.2.0", method: "npx", prefixWritable: true });
  assert.equal(npx.action, "guidance");
  const unknown = update.updatePlan({ installed: "0.1.9", latest: null, method: "npm", prefixWritable: true });
  assert.equal(unknown.action, "error");
  assert.match(unknown.message, /could not check/i);
});

test("prefix writability looks at the nearest existing folder", () => {
  const dir = tmp("clogem-prefix-");
  assert.equal(update.prefixWritable(path.join(dir, "not", "yet"), fs.accessSync), true);
  const ro = path.join(dir, "ro");
  fs.mkdirSync(ro);
  fs.chmodSync(ro, 0o555);
  try {
    assert.equal(update.prefixWritable(ro, fs.accessSync), process.getuid && process.getuid() === 0 ? true : false);
  } finally {
    fs.chmodSync(ro, 0o755);
  }
  assert.equal(update.prefixWritable(null, fs.accessSync), true, "unknown prefix: let npm report the problem");
});

// ---------------------------------------------------------------- upgrade from 0.1.9 (state safety net)
const legacy = require("../npm/lib/legacy.js");
const { spawnSync } = require("node:child_process");
const POSTINSTALL = path.join(__dirname, "..", "npm", "scripts", "postinstall.js");

function legacyHome() {
  const home = tmp("clogem-legacy-home-");
  const app = path.join(home, "app");
  fs.mkdirSync(path.join(app, ".clogem"), { recursive: true });
  return { home, app, state: path.join(home, "state") };
}

function runPostinstall(env) {
  return spawnSync(process.execPath, [POSTINSTALL], { env: { ...process.env, ...env }, encoding: "utf8" });
}

test("preserveLegacyState reports what it copied", () => {
  const { app, state } = legacyHome();
  fs.writeFileSync(path.join(app, "memory.json"), '{"a":1}');
  assert.deepEqual(legacy.preserveLegacyState(app, state), ["memory.json"]);
  assert.deepEqual(legacy.preserveLegacyState(app, state), [], "nothing new the second time");
});

test("the install script saves legacy memory and history, privately, and says so", () => {
  const { home, app, state } = legacyHome();
  fs.writeFileSync(path.join(app, "memory.json"), '{"stack":["Py"]}');
  fs.writeFileSync(path.join(app, ".clogem", "session-history.jsonl"), "line\n");
  const res = runPostinstall({ CLOGEM_HOME: home });
  assert.equal(res.status, 0);
  assert.equal(fs.readFileSync(path.join(state, "memory.json"), "utf8"), '{"stack":["Py"]}');
  assert.equal(fs.readFileSync(path.join(state, "session-history.jsonl"), "utf8"), "line\n");
  assert.equal(fs.statSync(path.join(state, "memory.json")).mode & 0o077, 0, "copies are owner-only");
  assert.match(res.stdout, /saved memory\.json and session-history\.jsonl/);
});

test("the install script never overwrites newer state and never touches the old files", () => {
  const { home, app, state } = legacyHome();
  fs.mkdirSync(state, { recursive: true });
  fs.writeFileSync(path.join(state, "memory.json"), "newer");
  fs.writeFileSync(path.join(app, "memory.json"), "older");
  runPostinstall({ CLOGEM_HOME: home });
  assert.equal(fs.readFileSync(path.join(state, "memory.json"), "utf8"), "newer");
  assert.equal(fs.readFileSync(path.join(app, "memory.json"), "utf8"), "older", "copy only: nothing is moved or deleted");
});

test("the install script is silent and succeeds on a fresh machine, and can never fail an install", () => {
  const fresh = runPostinstall({ CLOGEM_HOME: tmp("clogem-fresh-") });
  assert.equal(fresh.status, 0);
  assert.equal(fresh.stdout, "");
  // an unusable data folder (a file where a folder is expected) must still exit 0
  const file = path.join(tmp("clogem-bad-"), "afile");
  fs.writeFileSync(file, "x");
  const bad = runPostinstall({ CLOGEM_HOME: path.join(file, "nested") });
  assert.equal(bad.status, 0);
});

test("the install script only copies: it contains no delete or network calls", () => {
  const src = fs.readFileSync(POSTINSTALL, "utf8") + fs.readFileSync(path.join(__dirname, "..", "npm", "lib", "legacy.js"), "utf8");
  assert.doesNotMatch(src, /rmSync|unlinkSync|rmdirSync|renameSync|https?\.|fetch\(|child_process/);
  const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "package.json"), "utf8"));
  assert.equal(pkg.scripts.postinstall, "node npm/scripts/postinstall.js");
  assert.ok(pkg.files.includes("npm/scripts/postinstall.js"));
});

// ---------------------------------------------------------------- uninstall (#65)
const uninstall = require("../npm/lib/uninstall.js");

function fakeInstall() {
  const root = tmp("clogem-un-");
  const home = path.join(root, "home");
  const data = path.join(home, ".local", "share", "clogem");
  const cfg = path.join(home, ".config", "clogem");
  for (const d of ["versions/0.1.9-a/venv", "state/repos/x", "logs", "sessions", "app", "venv"]) {
    fs.mkdirSync(path.join(data, d), { recursive: true });
  }
  for (const f of ["current", "installed-version", "setup-done", "state/memory.json", "state/session-history.jsonl", "logs/install.log"]) {
    fs.writeFileSync(path.join(data, f), "x");
  }
  fs.mkdirSync(cfg, { recursive: true });
  fs.writeFileSync(path.join(cfg, "env"), "OPENAI_API_KEY=sk-test\n");
  fs.writeFileSync(path.join(cfg, "config.toml"), 'auto_permissions = "yes"\n');
  return { root, home, data, cfg };
}

function rel(base, list) {
  return list.map((p) => path.relative(base, p)).sort();
}

test("a plain uninstall removes the app and keeps memory, history, settings and keys", () => {
  const { home, data, cfg } = fakeInstall();
  const plan = uninstall.planUninstall({ dataDir: data, configDir: cfg, home, purge: false });
  assert.equal(plan.refused, undefined);
  const removed = rel(data, plan.remove.filter((p) => p.startsWith(data)));
  for (const keep of ["state", "state/memory.json"]) {
    assert.ok(!removed.includes(keep), keep);
  }
  for (const gone of ["versions", "current", "installed-version", "setup-done", "app", "venv", "sessions", "logs"]) {
    assert.ok(removed.includes(gone), gone);
  }
  assert.ok(!plan.remove.some((p) => p.startsWith(cfg)), "keys and settings stay");
  assert.ok(plan.keep.some((k) => /memory and history/i.test(k.what)));
  assert.ok(plan.keep.some((k) => /keys/i.test(k.what)));
});

test("--purge also removes state, settings and keys, and lists them first", () => {
  const { home, data, cfg } = fakeInstall();
  const plan = uninstall.planUninstall({ dataDir: data, configDir: cfg, home, purge: true });
  assert.ok(plan.remove.includes(path.join(data, "state")));
  assert.ok(plan.remove.includes(path.join(cfg, "env")));
  assert.ok(plan.remove.includes(path.join(cfg, "config.toml")));
  assert.equal(plan.keep.length, 0 + plan.keep.filter((k) => /project/i.test(k.what)).length);
});

test("nothing outside Clogem's own folders is ever in the plan", () => {
  const { home, data, cfg } = fakeInstall();
  for (const purge of [false, true]) {
    const plan = uninstall.planUninstall({ dataDir: data, configDir: cfg, home, purge });
    for (const p of plan.remove) {
      assert.ok(uninstall.isInside(data, p) || uninstall.isInside(cfg, p), `outside: ${p}`);
      assert.notEqual(path.resolve(p), path.resolve(data));
      assert.notEqual(path.resolve(p), path.resolve(home));
    }
  }
});

test("a dangerous data folder is refused outright", () => {
  const { home, cfg } = fakeInstall();
  for (const bad of [home, path.dirname(home), "/", path.join(home, ".."), ""]) {
    const plan = uninstall.planUninstall({ dataDir: bad, configDir: cfg, home, purge: true });
    assert.ok(plan.refused, `should refuse ${JSON.stringify(bad)}`);
    assert.deepEqual(plan.remove, []);
  }
  const empty = tmp("clogem-empty-");
  const nothing = uninstall.planUninstall({ dataDir: empty, configDir: path.join(empty, "cfg"), home, purge: true });
  assert.ok(nothing.refused && /nothing/i.test(nothing.refused), "a folder with no Clogem files is not touched");
});

test("a symlink inside the data folder is removed as a link, never followed", () => {
  const { home, data, cfg } = fakeInstall();
  const outside = tmp("clogem-outside-");
  fs.writeFileSync(path.join(outside, "precious.txt"), "keep");
  fs.rmSync(path.join(data, "app"), { recursive: true, force: true });
  fs.symlinkSync(outside, path.join(data, "app"));
  const plan = uninstall.planUninstall({ dataDir: data, configDir: cfg, home, purge: false });
  uninstall.execute(plan, { fsImpl: fs });
  assert.equal(fs.existsSync(path.join(data, "app")), false);
  assert.equal(fs.readFileSync(path.join(outside, "precious.txt"), "utf8"), "keep");
});

test("execute removes exactly the plan and then the empty folders", () => {
  const { home, data, cfg } = fakeInstall();
  const plan = uninstall.planUninstall({ dataDir: data, configDir: cfg, home, purge: true });
  uninstall.execute(plan, { fsImpl: fs });
  assert.equal(fs.existsSync(data), false);
  assert.equal(fs.existsSync(cfg), false);
  assert.equal(fs.existsSync(home), true);
  const again = fakeInstall();
  const keepPlan = uninstall.planUninstall({ dataDir: again.data, configDir: again.cfg, home: again.home, purge: false });
  uninstall.execute(keepPlan, { fsImpl: fs });
  assert.equal(fs.existsSync(path.join(again.data, "state", "memory.json")), true);
  assert.equal(fs.existsSync(path.join(again.cfg, "env")), true);
});

test("a running session blocks the uninstall", () => {
  const { data } = fakeInstall();
  installLib.registerSession(data, "0.1.9-a", 4242);
  installLib.registerSession(data, "0.1.9-a", 9999);
  assert.deepEqual(uninstall.liveSessionPids(data, (pid) => pid === 4242), [4242]);
  assert.deepEqual(uninstall.liveSessionPids(data, () => false), []);
});

test("an old shell block is removed with a backup, but only when no key would be lost", () => {
  const { home } = fakeInstall();
  const rc = path.join(home, ".zshrc");
  const block = "# >>> clogem setup >>>\nexport CLOGEM_GEMINI_BACKEND=sdk\nexport CLOGEM_AUTO_PERMISSIONS=no\n# <<< clogem setup >>>\n";
  fs.writeFileSync(rc, `export A=1\n${block}export B=2\n`);
  const safe = uninstall.planRcBlocks({ home, savedKeys: {}, purge: false });
  assert.equal(safe.length, 1);
  assert.equal(safe[0].remove, true, "no secrets in the block, so it can go");
  const withKey = "# >>> clogem setup >>>\nexport GEMINI_API_KEY=AIzaSecret\n# <<< clogem setup >>>\n";
  fs.writeFileSync(rc, `export A=1\n${withKey}export B=2\n`);
  const keep = uninstall.planRcBlocks({ home, savedKeys: {}, purge: false });
  assert.equal(keep[0].remove, false);
  assert.match(keep[0].why, /key/i);
  const saved = uninstall.planRcBlocks({ home, savedKeys: { GEMINI_API_KEY: "AIzaSecret" }, purge: false });
  assert.equal(saved[0].remove, true, "the key is already in the key file");
  const purged = uninstall.planRcBlocks({ home, savedKeys: {}, purge: true });
  assert.equal(purged[0].remove, true);
  const backup = uninstall.removeRcBlock(rc, { now: new Date("2026-01-02T03:04:05Z") });
  assert.match(backup, /\.zshrc\.clogem-backup-/);
  assert.equal(fs.readFileSync(rc, "utf8"), "export A=1\nexport B=2\n");
  assert.match(fs.readFileSync(backup, "utf8"), /AIzaSecret/);
  fs.writeFileSync(rc, "export A=1\n# >>> clogem setup >>>\nexport X=1\n# <<< clogem setup >>>\n");
  assert.ok(uninstall.planRcBlocks({ home, savedKeys: {}, purge: false })[0].remove, "the older >>> end marker is recognised too");
});

test("the next step names the right command for how Clogem was installed", () => {
  assert.equal(uninstall.removePackageCommand("npm"), "npm uninstall -g @shywolf/clogem");
  assert.equal(uninstall.removePackageCommand("pnpm"), "pnpm remove -g @shywolf/clogem");
  assert.equal(uninstall.removePackageCommand("yarn"), "yarn global remove @shywolf/clogem");
  assert.equal(uninstall.removePackageCommand("bun"), "bun remove -g @shywolf/clogem");
  assert.equal(uninstall.removePackageCommand("volta"), "volta uninstall @shywolf/clogem");
  assert.match(uninstall.removePackageCommand("npx"), /nothing to uninstall/i);
});

// ---------------------------------------------------------------- update --check, version, help parity (#64, #71)
test("update --check reports and never changes anything", () => {
  assert.equal(update.checkExitCode({ installed: "0.1.9", latest: "0.1.9" }), 0);
  assert.equal(update.checkExitCode({ installed: "0.1.9", latest: "0.2.0" }), 1);
  assert.equal(update.checkExitCode({ installed: "0.2.0", latest: "0.1.9" }), 0);
  assert.equal(update.checkExitCode({ installed: "0.1.9", latest: null }), 2);
  assert.match(update.checkLines({ installed: "0.1.9", latest: "0.2.0" }).join("\n"), /0\.1\.9[\s\S]*0\.2\.0[\s\S]*clogem update/);
});

test("the launcher help is built from the shared table and lists every command and flag", () => {
  const table = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "clogem", "data", "launcher_commands.json"), "utf8"));
  const { launcherHelp } = require("../npm/bin/clogem.js");
  const text = launcherHelp();
  for (const c of table.commands) {
    assert.ok(text.includes(c.usage), c.name);
  }
  for (const f of table.flags) {
    assert.ok(text.includes(f.name), f.name);
  }
});

test("the version report works without the app and says so", () => {
  const { launcherVersionLines } = require("../npm/bin/clogem.js");
  const lines = launcherVersionLines();
  assert.match(lines[0], /^clogem \d+\.\d+\.\d+/);
  assert.ok(lines.some((l) => /^node /.test(l)));
  assert.ok(lines.some((l) => /^(app|state|data):/.test(l)));
});

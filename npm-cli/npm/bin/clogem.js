#!/usr/bin/env node
"use strict";

const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const readline = require("readline");

const platformLib = require("../lib/platform.js");
const hosttools = require("../lib/hosttools.js");
const installLib = require("../lib/install.js");
const updateLib = require("../lib/update.js");
const uninstallLib = require("../lib/uninstall.js");
const { clogemDataDir, clogemConfigDir, preserveLegacyState } = require("../lib/legacy.js");

const pkgRoot = path.resolve(__dirname, "..", "..");

const dataDir = clogemDataDir();
const stateDir = path.join(dataDir, "state");
const versionsDir = path.join(dataDir, "versions");
const logFile = path.join(dataDir, "logs", "install.log");
// Layout used before versioned installs: kept readable so state can be carried over, then removed.
const legacyAppDir = path.join(dataDir, "app");
const legacyVenvDir = path.join(dataDir, "venv");
const versionFile = path.join(dataDir, "installed-version");

const tty = Boolean(process.stdout.isTTY);
const rose = tty ? "\x1b[38;2;190;85;85m" : "";
const reset = tty ? "\x1b[0m" : "";

function packageVersion() {
  return JSON.parse(fs.readFileSync(path.join(pkgRoot, "package.json"), "utf8")).version;
}

function fail(message) {
  console.error(`clogem: ${message}`);
  process.exit(1);
}

function assumeYes(argv = process.argv, env = process.env) {
  return argv.includes("--yes") || /^(1|true|yes)$/i.test(env.CLOGEM_ASSUME_YES || "");
}

function run(cmd, args, options = {}) {
  const result = spawnSync(cmd, args, { stdio: "inherit", ...options });
  if (result.error) {
    fail(result.error.message);
  }
  return result.status == null ? 1 : result.status;
}

function confirm(question, defaultYes = true) {
  if (!process.stdin.isTTY) {
    return Promise.resolve(false);
  }
  const rl = readline.createInterface({ input: process.stdin, output: process.stderr });
  return new Promise((resolve) => {
    let answered = false;
    rl.question(`${question} ${defaultYes ? "[Y/n]" : "[y/N]"} `, (answer) => {
      answered = true;
      rl.close();
      const a = answer.trim().toLowerCase();
      resolve(a === "" ? defaultYes : a === "y" || a === "yes");
    });
    rl.on("close", () => {
      if (!answered) {
        resolve(false); // end of input or Ctrl-C is a no
      }
    });
  });
}

function appendLog(text) {
  try {
    fs.mkdirSync(path.dirname(logFile), { recursive: true, mode: 0o700 });
    fs.appendFileSync(logFile, installLib.redactLog(text));
    fs.chmodSync(logFile, 0o600);
  } catch (_err) {
    // the log is a convenience; never fail an install over it
  }
}

// One install step: output goes to the log file, the screen gets one line per step with its time.
function runPhase(cmd, args, label, { env } = {}) {
  const frames = ["·  ", "·· ", "···", " ··", "  ·"];
  const started = Date.now();
  return new Promise((resolve) => {
    let frame = 0;
    const timer = tty
      ? setInterval(() => {
          process.stdout.write(`\r${rose}  ${label} ${frames[frame % frames.length]}${reset}`);
          frame += 1;
        }, 180)
      : null;
    appendLog(`\n[${new Date().toISOString()}] ${label}\n$ ${[cmd, ...args].join(" ")}\n`);
    const child = spawn(cmd, args, {
      env: {
        ...process.env,
        PIP_DISABLE_PIP_VERSION_CHECK: "1",
        PIP_PROGRESS_BAR: "off",
        PIP_NO_COLOR: "1",
        ...(env || {}),
      },
      stdio: ["ignore", "pipe", "pipe"],
    });
    let log = "";
    const take = (chunk) => {
      log += chunk;
      appendLog(String(chunk));
    };
    child.stdout.on("data", take);
    child.stderr.on("data", take);
    const done = (code, extra) => {
      if (timer) {
        clearInterval(timer);
        process.stdout.write("\r\x1b[2K");
      }
      const seconds = Math.max(1, Math.round((Date.now() - started) / 1000));
      resolve({ code, log: log + (extra || ""), seconds });
    };
    child.on("error", (err) => done(1, err.message));
    child.on("close", (code) => done(code == null ? 1 : code));
  });
}

// ------------------------------------------------------------------ Python
const PYTHON_READY =
  "import ensurepip, sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)";

function pythonCandidates(platform, env = {}) {
  if (env.CLOGEM_PYTHON) {
    return [env.CLOGEM_PYTHON];
  }
  const names = ["python3", "python3.13", "python3.12", "python3.11", "python3.10"];
  if (platform === "darwin") {
    names.push(
      "/opt/homebrew/bin/python3.13",
      "/opt/homebrew/bin/python3.12",
      "/opt/homebrew/opt/python@3.13/bin/python3.13",
      "/opt/homebrew/opt/python@3.12/bin/python3.12",
      "/usr/local/bin/python3.13",
      "/usr/local/bin/python3.12",
      "/usr/local/opt/python@3.13/bin/python3.13",
      "/usr/local/opt/python@3.12/bin/python3.12",
    );
  }
  return names;
}

function findReadyPython(candidates, spawnImpl = spawnSync) {
  for (const candidate of candidates) {
    const check = spawnImpl(candidate, ["-c", PYTHON_READY], { stdio: "ignore" });
    if (check && check.status === 0) {
      return candidate;
    }
  }
  return null;
}

function commandOnPath(name) {
  if (name.startsWith("/")) {
    return fs.existsSync(name);
  }
  return spawnSync("which", [name], { stdio: "ignore" }).status === 0;
}

function pythonSetupMessage(platform, hasBrew) {
  if (platform === "darwin") {
    const lines = [
      "Python 3.10 or newer, with the venv module, is required.",
      "A Mac does not use apt. Install Python with Homebrew:",
    ];
    if (!hasBrew) {
      lines.push(
        '  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"',
      );
    }
    lines.push("  brew install python@3.12", "Or download the macOS installer: https://www.python.org/downloads/macos/", "Then run clogem again.");
    return lines.join("\n");
  }
  return [
    "Python 3.10 or newer, with the venv module, is required.",
    "Debian or Ubuntu: sudo apt-get install -y python3 python3-venv python3-pip",
    "Fedora: sudo dnf install -y python3",
    "openSUSE: sudo zypper install python3 python3-pip",
    "Alpine: sudo apk add python3 py3-pip",
    "Arch: sudo pacman -S python",
    "Then run clogem again.",
  ].join("\n");
}

function scrubInstallLog(platform, log) {
  const text = String(log || "").trim();
  if (!text) {
    return "";
  }
  if (platform !== "linux" && /debian|ubuntu|apt install|apt-get/i.test(text)) {
    return "";
  }
  return text;
}

function venvFailureNeedsPython(log) {
  return /ensurepip|python3-venv|no module named ['"]venv['"]|debian\/ubuntu/i.test(String(log || ""));
}

// True when some running process was started from the old-layout venv.
function legacyInUse(psOutput, venvDirPath) {
  return String(psOutput || "").split("\n").some((line) => line.includes(venvDirPath));
}

function removeLegacyInstall() {
  const ps = spawnSync("ps", ["-axo", "command="], { encoding: "utf8" });
  if (!ps.error && legacyInUse(ps.stdout, legacyVenvDir)) {
    return false;
  }
  preserveLegacyState(legacyAppDir, stateDir);
  fs.rmSync(legacyAppDir, { recursive: true, force: true });
  fs.rmSync(legacyVenvDir, { recursive: true, force: true });
  return true;
}

let triedHostPythonInstall = false;

async function tryHostPythonInstall() {
  if (triedHostPythonInstall || process.env.CLOGEM_PYTHON) {
    return false;
  }
  triedHostPythonInstall = true;
  const table = hosttools.loadTable(pkgRoot);
  const plan = hosttools.pythonInstallPlan({
    platform: process.platform,
    table,
    commandExists: commandOnPath,
    uid: typeof process.getuid === "function" ? process.getuid() : 1000,
    interactive: Boolean(process.stdin.isTTY),
    assumeYes: assumeYes(),
  });
  if (plan.kind === "none") {
    return false;
  }
  if (plan.kind === "print") {
    console.error("Python 3.10+ with venv is needed. Run this command, then run clogem again:");
    if (plan.note) {
      console.error(plan.note);
    }
    console.error(`  ${plan.display}`);
    return false;
  }
  if (plan.kind === "ask") {
    console.error("Python 3.10+ with venv is needed. This will run:");
    console.error(`  ${plan.display}`);
    if (!(await confirm(`${plan.label}?`, true))) {
      return false;
    }
  } else {
    console.error(`${plan.label}: ${plan.display}`);
  }
  const result = spawnSync(plan.cmd[0], plan.cmd.slice(1), { stdio: "inherit" });
  return !result.error && result.status === 0;
}

async function ensurePython() {
  const platform = process.platform;
  const ready = () => findReadyPython(pythonCandidates(platform, process.env));
  let python = ready();
  if (python) {
    return python;
  }
  if (process.env.CLOGEM_PYTHON) {
    fail(`CLOGEM_PYTHON is not usable (need Python 3.10+ with venv): ${process.env.CLOGEM_PYTHON}`);
  }
  await tryHostPythonInstall();
  python = ready();
  if (python) {
    return python;
  }
  const hasBrew = platform === "darwin" && ["/opt/homebrew/bin/brew", "/usr/local/bin/brew"].some((p) => commandOnPath(p));
  fail(pythonSetupMessage(platform, hasBrew));
  return null;
}

// ------------------------------------------------------------------ install
function copyTree(from, to) {
  fs.cpSync(from, to, {
    recursive: true,
    filter(src) {
      return !src.split(path.sep).includes("__pycache__") && !src.endsWith(".pyc");
    },
  });
}

function stepDone(step, total, label, seconds) {
  console.error(`  ${installLib.phaseLine(step, total, label)} ... ${seconds}s`);
}

async function buildVersion(version, python) {
  const id = `${version}-${Date.now().toString(36)}`;
  const dir = path.join(versionsDir, id);
  const appDir = path.join(dir, "app");
  const venvDir = path.join(dir, "venv");
  const venvPython = path.join(venvDir, "bin", "python");
  const firstRun = installLib.readCurrent(dataDir) == null && !fs.existsSync(legacyVenvDir);
  console.error(firstRun ? installLib.firstRunNotice() : `Updating the app to ${version}. This takes about a minute.`);
  appendLog(`\n=== install ${id} (python: ${python}) ===\n`);

  const abandon = (message, log) => {
    fs.rmSync(dir, { recursive: true, force: true });
    const tail = installLib.redactLog(String(log || "").trim().split("\n").slice(-12).join("\n"));
    if (tail) {
      console.error(tail);
    }
    const hint = installLib.pipFailureHint(log);
    if (hint) {
      console.error(hint);
    }
    console.error(`Full log: ${logFile}`);
    console.error("Your previous install, if any, was left as it was. Run clogem again to retry.");
    fail(message);
  };

  preserveLegacyState(legacyAppDir, stateDir);
  fs.mkdirSync(appDir, { recursive: true });
  for (const name of ["clogem", "pyproject.toml", "setup.py", "README.md", "constraints.txt"]) {
    const from = path.join(pkgRoot, name);
    if (fs.existsSync(from)) {
      copyTree(from, path.join(appDir, name));
    }
  }

  let created = await runPhase(python, ["-m", "venv", venvDir], installLib.phaseLine(1, 3, "Creating the environment"));
  if (created.code !== 0 && venvFailureNeedsPython(created.log)) {
    fs.rmSync(venvDir, { recursive: true, force: true });
    if (await tryHostPythonInstall()) {
      const repaired = findReadyPython(pythonCandidates(process.platform, process.env));
      if (repaired) {
        created = await runPhase(repaired, ["-m", "venv", venvDir], installLib.phaseLine(1, 3, "Creating the environment"));
      }
    }
  }
  if (created.code !== 0) {
    if (venvFailureNeedsPython(created.log)) {
      const hasBrew = process.platform === "darwin" && commandOnPath("brew");
      console.error(pythonSetupMessage(process.platform, hasBrew));
    }
    abandon("Could not create a virtualenv.", scrubInstallLog(process.platform, created.log));
  }
  stepDone(1, 3, "Creating the environment", created.seconds);

  const pipArgs = ["-m", "pip", "install", "-q", "--progress-bar", "off", "--disable-pip-version-check"];
  if (fs.existsSync(path.join(appDir, "constraints.txt"))) {
    pipArgs.push("-c", path.join(appDir, "constraints.txt"));
  }
  pipArgs.push(appDir);
  const installed = await runPhase(venvPython, pipArgs, installLib.phaseLine(2, 3, "Installing dependencies (about 200 MB)"));
  if (installed.code !== 0) {
    abandon("Could not install the Clogem Python package.", installed.log);
  }
  stepDone(2, 3, "Installing dependencies", installed.seconds);

  const verified = await runPhase(installLib.venvClogemPath(dataDir, id), ["--version"], installLib.phaseLine(3, 3, "Checking the install"));
  if (verified.code !== 0) {
    abandon("The new install did not start. It was not activated.", verified.log);
  }
  stepDone(3, 3, "Checking the install", verified.seconds);

  // The source copy was only needed to build; the package now lives inside the venv.
  fs.rmSync(appDir, { recursive: true, force: true });
  installLib.writeCurrentAtomic(dataDir, id);
  fs.writeFileSync(versionFile, `${version}\n`);
  installLib.pruneVersions(dataDir);
  if (fs.existsSync(legacyVenvDir) || fs.existsSync(legacyAppDir)) {
    removeLegacyInstall();
  }
  console.error(`${rose}  ready${reset}`);
  return id;
}

async function ensureApp() {
  const version = packageVersion();
  let name = installLib.readyVersion(dataDir, version);
  if (name) {
    return name;
  }
  const python = await ensurePython();
  fs.mkdirSync(dataDir, { recursive: true });
  const lock = await installLib.waitForLock(path.join(dataDir, "install.lock"), {
    onWait: () => console.error("Another clogem is installing the app. Waiting for it to finish..."),
  });
  if (!lock) {
    fail(`Gave up waiting for another install. If none is running, delete ${path.join(dataDir, "install.lock")} and try again.`);
  }
  try {
    name = installLib.readyVersion(dataDir, version); // the other install may have just finished
    return name || (await buildVersion(version, python));
  } finally {
    lock.release();
  }
}

// ------------------------------------------------------------------ before the app exists
function commandTable() {
  return JSON.parse(fs.readFileSync(path.join(pkgRoot, "clogem", "data", "launcher_commands.json"), "utf8"));
}

function launcherHelp() {
  const table = commandTable();
  const lines = ["clogem: Codex drafts, Gemini reviews, with validation and repo awareness.", "", "Commands:"];
  for (const item of table.commands) {
    lines.push(`  ${item.usage}`, `      ${item.summary}`);
  }
  lines.push("", "Flags:");
  for (const item of table.flags) {
    lines.push(`  ${item.name}`, `      ${item.summary}`);
  }
  lines.push(
    "",
    "Run clogem with no arguments to start a session. The first start installs the app (about a minute, once).",
    "The full session help is available once the app is installed: run clogem --help again after the first start.",
  );
  return lines.join("\n");
}

// What `clogem --version` prints when the app is not installed yet (the installed app prints its own, fuller report).
function launcherVersionLines() {
  return [
    `clogem ${packageVersion()}`,
    `node ${process.versions.node} (${process.execPath})`,
    `installed at ${pkgRoot}`,
    `data: ${dataDir}`,
    "app: not installed yet (the first run installs it)",
  ];
}

function launcherDoctor() {
  const lines = ["clogem (launcher check: the app is not installed yet)", ""];
  const node = platformLib.checkNode(process.versions.node);
  lines.push(`  [${node.ok ? "ok  " : "FAIL"}] Node.js ${process.versions.node}`);
  const python = findReadyPython(pythonCandidates(process.platform, process.env));
  lines.push(`  [${python ? "ok  " : "FAIL"}] Python 3.10+ with venv: ${python || "not found"}`);
  lines.push(`  [    ] Package version: ${packageVersion()}`);
  lines.push(`  [    ] Data folder: ${dataDir}`);
  lines.push("  [    ] App: not installed yet. Running clogem installs it (about a minute, once).");
  if (!node.ok) {
    lines.push("", node.message);
  }
  if (!python) {
    lines.push("", pythonSetupMessage(process.platform, process.platform === "darwin"));
  }
  return { text: lines.join("\n"), ok: node.ok && Boolean(python) };
}

// ------------------------------------------------------------------ update
function npmPrefix() {
  const out = spawnSync("npm", ["config", "get", "prefix"], { encoding: "utf8" });
  const text = (out.stdout || "").trim();
  return out.status === 0 && text ? text : null;
}

function latestPublished() {
  const out = spawnSync("npm", ["view", updateLib.PKG, "version"], { encoding: "utf8", timeout: 30000 });
  const text = (out.stdout || "").trim();
  return out.status === 0 && /^\d+\.\d+\.\d+/.test(text) ? text : null;
}

async function updateClogem(args = []) {
  const installed = packageVersion();
  if (args.includes("--check")) {
    const latest = latestPublished();
    console.log(updateLib.checkLines({ installed, latest }).join("\n"));
    return updateLib.checkExitCode({ installed, latest });
  }
  const method = updateLib.detectInstallMethod(fs.realpathSync(pkgRoot));
  const how = updateLib.updateCommand(method);
  if (!how.cmd) {
    console.log(how.guidance);
    return 0;
  }
  const latest = latestPublished();
  const prefix = method === "npm" ? npmPrefix() : null;
  const plan = updateLib.updatePlan({
    installed,
    latest,
    method,
    prefix,
    prefixWritable: method !== "npm" || updateLib.prefixWritable(prefix),
    home: os.homedir(),
  });
  if (plan.action === "none" || plan.action === "guidance") {
    console.log(plan.message);
    return 0;
  }
  if (plan.action === "error") {
    console.error(plan.message);
    return 1;
  }
  console.log(plan.message);
  let cmd = plan.cmd;
  let newPkgRoot = pkgRoot;
  if (plan.action === "needs-prefix") {
    if (!(await confirm("Install the update into your user folder instead?", true))) {
      console.log("Nothing was changed. Run one of the commands above when you are ready.");
      return 1;
    }
    cmd = plan.userPrefixCmd;
    newPkgRoot = path.join(os.homedir(), ".local", "lib", "node_modules", "@shywolf", "clogem");
  }
  console.log(`Running: ${cmd.join(" ")}`);
  const result = await runPhase(cmd[0], cmd.slice(1), "Updating");
  if (result.code !== 0) {
    const tail = installLib.redactLog(result.log.trim().split("\n").slice(-6).join("\n"));
    if (tail) {
      console.error(tail);
    }
    console.error(`The update did not finish, and your current install was not touched. Full output: ${logFile}`);
    return 1;
  }
  // Rebuild the app now, with progress, instead of leaving a slow first start for next time.
  const newLauncher = path.join(newPkgRoot, "npm", "bin", "clogem.js");
  if (fs.existsSync(newLauncher)) {
    const status = run(process.execPath, [newLauncher, "__bootstrap"]);
    if (status !== 0) {
      console.error("The new version is installed, but its app could not be built. Your previous app still works. Run clogem to retry.");
      return 1;
    }
  }
  console.log(`Updated ${installed} -> ${latest}.`);
  console.log(`Release notes: ${plan.notesUrl}`);
  if (plan.action === "needs-prefix") {
    console.log(`Installed under ${path.join(os.homedir(), ".local")}. Make sure ${path.join(os.homedir(), ".local", "bin")} comes first on your PATH.`);
  }
  return 0;
}

// ------------------------------------------------------------------ uninstall
async function uninstallClogem(args) {
  const purge = args.includes("--purge");
  const configDir = clogemConfigDir();
  const home = os.homedir();
  const plan = uninstallLib.planUninstall({ dataDir, configDir, home, purge });
  if (plan.refused) {
    console.error(plan.refused);
    return /^Nothing/.test(plan.refused) ? 0 : 1;
  }
  const live = uninstallLib.liveSessionPids(dataDir, installLib.pidAlive);
  if (live.length) {
    console.error(`Clogem is running (process ${live.join(", ")}). Close those sessions, then run clogem uninstall again.`);
    return 1;
  }
  const savedKeys = uninstallLib.readKeyFile(path.join(configDir, "env"));
  const rcPlans = uninstallLib.planRcBlocks({ home, savedKeys, purge });
  console.log(purge ? "clogem uninstall --purge will delete:" : "clogem uninstall will remove the app:");
  for (const p of plan.remove) {
    console.log(`  ${p}`);
  }
  for (const r of rcPlans.filter((x) => x.remove)) {
    console.log(`  the old Clogem block in ${r.file} (a backup is kept)`);
  }
  console.log("It will keep:");
  for (const k of plan.keep) {
    console.log(`  ${k.what} (${k.where})`);
  }
  for (const r of rcPlans.filter((x) => !x.remove)) {
    console.log(`  the old Clogem block in ${r.file}: ${r.why}`);
  }
  if (!purge && plan.keep.length > 1) {
    console.log("Add --purge to delete your memory, history, settings and keys as well.");
  }
  if (!assumeYes()) {
    if (!process.stdin.isTTY) {
      console.error("There is no terminal to confirm on. Run it again with --yes to go ahead.");
      return 1;
    }
    if (!(await confirm(purge ? "Delete all of this permanently?" : "Remove the app now?", !purge))) {
      console.log("Nothing was changed.");
      return 1;
    }
  }
  uninstallLib.execute(plan);
  for (const r of rcPlans.filter((x) => x.remove)) {
    const backup = uninstallLib.removeRcBlock(r.file);
    if (backup) console.log(`Removed the old block from ${r.file}. Backup: ${backup}`);
  }
  console.log("Done. The Clogem app and its environment are removed.");
  const method = updateLib.detectInstallMethod(fs.realpathSync(pkgRoot));
  console.log(`Last step, remove the command itself:\n  ${uninstallLib.removePackageCommand(method)}`);
  return 0;
}

// ------------------------------------------------------------------ main
async function main() {
  const args = process.argv.slice(2).filter((arg) => arg !== "--skip-setup");
  if (platformLib.isNativeWindows(process.platform)) {
    console.error(platformLib.nativeWindowsMessage());
    process.exit(1);
  }
  const node = platformLib.checkNode(process.versions.node);
  if (!node.ok) {
    console.error(node.message);
    process.exit(1);
  }
  let procVersion = "";
  try {
    procVersion = fs.readFileSync("/proc/version", "utf8");
  } catch (_err) {
    procVersion = "";
  }
  for (const warning of platformLib.wslWarnings({
    isWsl: platformLib.isWsl(process.env, procVersion),
    cwd: process.cwd(),
    pkgRoot,
  })) {
    console.error(`clogem: ${warning}`);
  }

  if (args[0] === "--version" || args[0] === "-V" || args[0] === "version") {
    const name = installLib.readyVersion(dataDir, packageVersion());
    if (name) {
      process.exit(run(installLib.venvClogemPath(dataDir, name), ["--version"]));
    }
    console.log(launcherVersionLines().join("\n"));
    return;
  }
  if (args[0] === "update") {
    process.exit(await updateClogem(args.slice(1)));
  }
  if (args[0] === "uninstall") {
    process.exit(await uninstallClogem(args.slice(1)));
  }
  if (args[0] === "__bootstrap") {
    await ensureApp();
    process.exit(0);
  }

  const ready = installLib.readyVersion(dataDir, packageVersion());
  if (!hosttools.needsApp(args) && !ready) {
    if (args[0] === "doctor") {
      const report = launcherDoctor();
      console.log(report.text);
      process.exit(report.ok ? 0 : 1);
    }
    console.log(launcherHelp());
    return;
  }

  const name = await ensureApp();
  const marker = path.join(dataDir, "setup-done");
  const wantsSetup = ["setup", "key", "doctor", "cache"].includes(args[0]);
  const firstRun = process.stdin.isTTY && !fs.existsSync(marker) && !wantsSetup && !process.argv.includes("--skip-setup");
  const clogemBin = installLib.venvClogemPath(dataDir, name);
  installLib.registerSession(dataDir, name);
  process.on("exit", () => installLib.unregisterSession(dataDir));
  if (firstRun) {
    const status = run(clogemBin, ["setup"]);
    if (status !== 0) {
      process.exit(status);
    }
  }
  process.exit(run(clogemBin, args));
}

if (require.main === module) {
  main();
}

module.exports = {
  clogemDataDir,
  preserveLegacyState,
  PYTHON_READY,
  findReadyPython,
  pythonCandidates,
  pythonSetupMessage,
  scrubInstallLog,
  venvFailureNeedsPython,
  legacyInUse,
  assumeYes,
  launcherHelp,
  launcherVersionLines,
};

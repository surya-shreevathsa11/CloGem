"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const {
  clogemDataDir,
  preserveLegacyState,
  findReadyPython,
  pythonCandidates,
  pythonSetupMessage,
  scrubInstallLog,
  venvFailureNeedsPython,
  legacyInUse,
  launcherHelp,
} = require("../npm/bin/clogem.js");

const DEBIAN_VENV_LOG = `
The virtual environment was not created successfully because ensurepip is not
available.  On Debian/Ubuntu systems, you need to install the python3-venv
package using the following command.

    apt install python3.12-venv
`;

test("macOS python search includes Homebrew before falling through", () => {
  const names = pythonCandidates("darwin", {});
  assert.equal(names[0], "python3");
  assert.ok(names.includes("/opt/homebrew/opt/python@3.12/bin/python3.12"));
  assert.ok(names.includes("/usr/local/opt/python@3.12/bin/python3.12"));
  assert.deepEqual(pythonCandidates("linux", {}), [
    "python3",
    "python3.13",
    "python3.12",
    "python3.11",
    "python3.10",
  ]);
});

test("CLOGEM_PYTHON stays the only candidate", () => {
  assert.deepEqual(pythonCandidates("darwin", { CLOGEM_PYTHON: "/custom/python" }), ["/custom/python"]);
});

test("the first interpreter that can import ensurepip wins", () => {
  const seen = [];
  const chosen = findReadyPython(["python3", "python3.12"], (cmd) => {
    seen.push(cmd);
    return { status: cmd === "python3.12" ? 0 : 1 };
  });
  assert.equal(chosen, "python3.12");
  assert.deepEqual(seen, ["python3", "python3.12"]);
});

test("macOS instructions never tell the user to run apt", () => {
  for (const hasBrew of [true, false]) {
    const text = pythonSetupMessage("darwin", hasBrew);
    assert.match(text, /brew install python@3\.12/);
    assert.doesNotMatch(text, /apt install|apt-get/);
    assert.match(text, /Mac does not use apt/);
  }
  assert.match(pythonSetupMessage("linux", false), /apt-get install/);
  assert.match(scrubInstallLog("darwin", DEBIAN_VENV_LOG), /^$/);
  assert.match(scrubInstallLog("linux", DEBIAN_VENV_LOG), /apt install python3\.12-venv/);
  assert.equal(venvFailureNeedsPython(DEBIAN_VENV_LOG), true);
  assert.equal(venvFailureNeedsPython("No space left on device"), false);
});

test("CLOGEM_HOME overrides the OS data dir", () => {
  assert.equal(clogemDataDir({ CLOGEM_HOME: "/custom/home" }, "linux"), "/custom/home");
  assert.equal(clogemDataDir({ CLOGEM_HOME: "/custom/home" }, "darwin"), "/custom/home");
  assert.equal(clogemDataDir({ CLOGEM_HOME: "  " }, "linux", "/h"), path.join("/h", ".local", "share", "clogem"));
  assert.equal(
    clogemDataDir({}, "darwin", "/h"),
    path.join("/h", "Library", "Application Support", "clogem"),
  );
});

function tmpDirs() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "clogem-state-"));
  const appDir = path.join(root, "app");
  const stateDir = path.join(root, "state");
  fs.mkdirSync(path.join(appDir, ".clogem"), { recursive: true });
  return { root, appDir, stateDir };
}

test("preserveLegacyState copies memory and journal", () => {
  const { appDir, stateDir } = tmpDirs();
  fs.writeFileSync(path.join(appDir, "memory.json"), '{"a":1}');
  fs.writeFileSync(path.join(appDir, ".clogem", "session-history.jsonl"), "line\n");
  preserveLegacyState(appDir, stateDir);
  assert.equal(fs.readFileSync(path.join(stateDir, "memory.json"), "utf8"), '{"a":1}');
  assert.equal(fs.readFileSync(path.join(stateDir, "session-history.jsonl"), "utf8"), "line\n");
});

test("preserveLegacyState never overwrites existing state", () => {
  const { appDir, stateDir } = tmpDirs();
  fs.mkdirSync(stateDir, { recursive: true });
  fs.writeFileSync(path.join(stateDir, "memory.json"), "new");
  fs.writeFileSync(path.join(appDir, "memory.json"), "old");
  preserveLegacyState(appDir, stateDir);
  assert.equal(fs.readFileSync(path.join(stateDir, "memory.json"), "utf8"), "new");
});

test("preserveLegacyState tolerates missing files and dirs", () => {
  const { root, stateDir } = tmpDirs();
  assert.doesNotThrow(() => preserveLegacyState(path.join(root, "nope"), stateDir));
  assert.doesNotThrow(() => preserveLegacyState(path.join(root, "app"), stateDir));
  assert.equal(fs.existsSync(path.join(stateDir, "memory.json")), false);
});

test("preserveLegacyState never throws on fs errors", () => {
  const boom = {
    existsSync: () => true,
    mkdirSync: () => {
      throw new Error("nope");
    },
    copyFileSync: () => {
      throw new Error("nope");
    },
  };
  assert.doesNotThrow(() => preserveLegacyState("/a", "/s", boom));
});

test("the launcher never deletes state, and only removes the old layout after saving legacy state", () => {
  const src = fs.readFileSync(path.join(__dirname, "..", "npm", "bin", "clogem.js"), "utf8");
  const calls = src.match(/fs\.rmSync\([^)]*\)/g) || [];
  assert.ok(calls.length > 0);
  for (const call of calls) {
    assert.ok(!/stateDir|dataDir\b(?!,)/.test(call.replace(/legacy\w+/g, "")), `rmSync must not target state: ${call}`);
  }
  const lines = src.split("\n");
  lines.forEach((line, i) => {
    if (line.includes("fs.rmSync(legacyAppDir")) {
      assert.ok(lines[i - 1].includes("preserveLegacyState(legacyAppDir, stateDir)"), "preserve before removing the old app");
    }
  });
});

test("an old-layout venv that a process is still running from is not removed", () => {
  const venv = "/home/u/.local/share/clogem/venv";
  assert.equal(legacyInUse(`node x\n${venv}/bin/python ${venv}/bin/clogem\nvim`, venv), true);
  assert.equal(legacyInUse("node x\nvim a.txt", venv), false);
  assert.equal(legacyInUse("", venv), false);
});

test("the help text works without the app and names every command", () => {
  const text = launcherHelp();
  for (const word of ["setup", "key", "doctor", "update", "--version"]) {
    assert.match(text, new RegExp(word));
  }
});

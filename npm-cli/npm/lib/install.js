"use strict";

// Atomic installs. Each install builds in its own versions/<id> folder (so a venv's absolute paths stay
// valid) and becomes active by one rename of the small "current" pointer. A running session keeps the
// folder it started with, and a killed installer leaves the previous install untouched.

const fs = require("fs");
const path = require("path");

function pidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) {
    return false;
  }
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err.code === "EPERM";
  }
}

// ---------------------------------------------------------------- lock
function readLock(lockPath) {
  try {
    return JSON.parse(fs.readFileSync(lockPath, "utf8"));
  } catch (_err) {
    return null;
  }
}

function acquireLock(lockPath, { isAlive = pidAlive, staleMs = 30 * 60 * 1000 } = {}) {
  fs.mkdirSync(path.dirname(lockPath), { recursive: true });
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      const fd = fs.openSync(lockPath, "wx");
      fs.writeSync(fd, JSON.stringify({ pid: process.pid, at: Date.now() }));
      fs.closeSync(fd);
      return {
        release() {
          try {
            fs.unlinkSync(lockPath);
          } catch (_err) {
            // already gone
          }
        },
      };
    } catch (err) {
      if (err.code !== "EEXIST") {
        throw err;
      }
      const info = readLock(lockPath);
      const stale = !info || !isAlive(info.pid) || Date.now() - (info.at || 0) > staleMs;
      if (!stale) {
        return null;
      }
      try {
        fs.unlinkSync(lockPath);
      } catch (_err) {
        // somebody else took it over first
      }
    }
  }
  return null;
}

async function waitForLock(lockPath, { isAlive = pidAlive, staleMs, pollMs = 500, timeoutMs = 10 * 60 * 1000, onWait } = {}) {
  const started = Date.now();
  let told = false;
  for (;;) {
    const lock = acquireLock(lockPath, { isAlive, staleMs });
    if (lock) {
      return lock;
    }
    if (!told && onWait) {
      told = true;
      onWait();
    }
    if (Date.now() - started > timeoutMs) {
      return null;
    }
    await new Promise((resolve) => setTimeout(resolve, pollMs));
  }
}

// ---------------------------------------------------------------- active version pointer
function readCurrent(dataDir) {
  try {
    return fs.readFileSync(path.join(dataDir, "current"), "utf8").trim() || null;
  } catch (_err) {
    return null;
  }
}

function writeCurrentAtomic(dataDir, name) {
  fs.mkdirSync(dataDir, { recursive: true });
  const tmp = path.join(dataDir, `.current-${process.pid}-${Date.now()}`);
  fs.writeFileSync(tmp, `${name}\n`);
  fs.renameSync(tmp, path.join(dataDir, "current"));
}

function venvClogemPath(dataDir, name) {
  return path.join(dataDir, "versions", name, "venv", "bin", "clogem");
}

function readyVersion(dataDir, packageVersion) {
  const name = readCurrent(dataDir);
  if (!name || !name.startsWith(`${packageVersion}-`)) {
    return null;
  }
  return fs.existsSync(venvClogemPath(dataDir, name)) ? name : null;
}

// ---------------------------------------------------------------- live sessions and pruning
function registerSession(dataDir, versionName, pid = process.pid) {
  const dir = path.join(dataDir, "sessions");
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, String(pid)), `${versionName}\n`);
}

function unregisterSession(dataDir, pid = process.pid) {
  try {
    fs.unlinkSync(path.join(dataDir, "sessions", String(pid)));
  } catch (_err) {
    // already gone
  }
}

function pruneVersions(dataDir, { isAlive = pidAlive } = {}) {
  const versionsDir = path.join(dataDir, "versions");
  const sessionsDir = path.join(dataDir, "sessions");
  const keep = new Set();
  const current = readCurrent(dataDir);
  if (current) {
    keep.add(current);
  }
  let sessions = [];
  try {
    sessions = fs.readdirSync(sessionsDir);
  } catch (_err) {
    sessions = [];
  }
  for (const entry of sessions) {
    const pid = Number(entry);
    if (isAlive(pid)) {
      try {
        keep.add(fs.readFileSync(path.join(sessionsDir, entry), "utf8").trim());
      } catch (_err) {
        // unreadable: treat the session as gone
      }
    } else {
      try {
        fs.unlinkSync(path.join(sessionsDir, entry));
      } catch (_err) {
        // ignore
      }
    }
  }
  const removed = [];
  let existing = [];
  try {
    existing = fs.readdirSync(versionsDir);
  } catch (_err) {
    existing = [];
  }
  for (const name of existing) {
    if (!keep.has(name)) {
      fs.rmSync(path.join(versionsDir, name), { recursive: true, force: true });
      removed.push(name);
    }
  }
  return removed;
}

// ---------------------------------------------------------------- messages
function pipFailureHint(log) {
  const text = String(log || "");
  if (/proxyerror|cannot connect to proxy|407 proxy/i.test(text)) {
    return "pip could not reach the package index through your proxy. Check HTTPS_PROXY / HTTP_PROXY, or set PIP_INDEX_URL to a mirror you can reach.";
  }
  if (/no space left on device/i.test(text)) {
    return "There is not enough disk space. The first install needs about 250 MB free in the Clogem data folder.";
  }
  if (/could not find a version|no matching distribution|connection (?:timed out|refused|reset)|name or service not known|temporary failure in name resolution|max retries exceeded|ssl/i.test(text)) {
    return "pip could not download the dependencies. Check your network connection, proxy (HTTPS_PROXY), or private package index (PIP_INDEX_URL), then run clogem again.";
  }
  return "";
}

function redactLog(text) {
  return String(text || "")
    .replace(/(:\/\/)[^\s/@:]+:[^\s/@]+@/g, "$1[REDACTED]@")
    .replace(/\b(sk-ant-[\w-]{16,}|sk-(?:proj-)?[\w-]{20,}|AIza[\w-]{30,}|gh[pos]_[A-Za-z0-9]{20,}|github_pat_[\w]{20,}|xai-[\w-]{20,})/g, "[REDACTED]")
    .replace(/\b((?:api[_-]?key|token|secret|password)\s*[=:]\s*)\S+/gi, "$1[REDACTED]");
}

function phaseLine(step, total, label) {
  return `[${step}/${total}] ${label}`;
}

function firstRunNotice() {
  return "First start: installing the app. It takes about a minute, downloads about 200 MB, and happens once.";
}

module.exports = {
  pidAlive,
  acquireLock,
  waitForLock,
  readCurrent,
  writeCurrentAtomic,
  readyVersion,
  venvClogemPath,
  registerSession,
  unregisterSession,
  pruneVersions,
  pipFailureHint,
  redactLog,
  phaseLine,
  firstRunNotice,
};

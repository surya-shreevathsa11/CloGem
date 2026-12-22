"use strict";

// Where Clogem keeps its data, and copying the state that versions before 0.1.10 kept inside the app
// folder. Copy only: nothing in this file deletes, moves or downloads anything.

const fs = require("fs");
const os = require("os");
const path = require("path");

function clogemDataDir(env = process.env, platform = process.platform, home = os.homedir()) {
  const override = (env.CLOGEM_HOME || "").trim();
  if (override) {
    return override;
  }
  if (platform === "darwin") {
    return path.join(home, "Library", "Application Support", "clogem");
  }
  return path.join(home, ".local", "share", "clogem");
}

function clogemConfigDir(env = process.env, home = os.homedir()) {
  const override = (env.CLOGEM_CONFIG_DIR || "").trim();
  if (override) {
    return override;
  }
  const xdg = (env.XDG_CONFIG_HOME || "").trim();
  return xdg ? path.join(xdg, "clogem") : path.join(home, ".config", "clogem");
}

// Copies memory and session history from an old app folder into the state folder. Never overwrites
// a file that already exists there. Returns the names it copied.
function preserveLegacyState(appDir, stateDir, fsImpl = fs) {
  const pairs = [
    ["memory.json", path.join(appDir, "memory.json"), path.join(stateDir, "memory.json")],
    ["session-history.jsonl", path.join(appDir, ".clogem", "session-history.jsonl"), path.join(stateDir, "session-history.jsonl")],
  ];
  const copied = [];
  for (const [name, from, to] of pairs) {
    try {
      if (fsImpl.existsSync(from) && !fsImpl.existsSync(to)) {
        fsImpl.mkdirSync(stateDir, { recursive: true, mode: 0o700 });
        fsImpl.copyFileSync(from, to);
        try {
          fsImpl.chmodSync(to, 0o600);
        } catch (_err) {
          // best effort
        }
        copied.push(name);
      }
    } catch (_err) {
      // Best effort: never block an install or update on state preservation.
    }
  }
  return copied;
}

module.exports = { clogemDataDir, clogemConfigDir, preserveLegacyState };

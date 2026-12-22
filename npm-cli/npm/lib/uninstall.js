"use strict";

// `clogem uninstall`: remove what Clogem created, and nothing else. The plan lists exact paths, every
// path is checked to be inside Clogem's own data or config folder, and a symlink is removed as a link
// (never followed).

const fs = require("fs");
const path = require("path");

const PKG = "@shywolf/clogem";
const DATA_ENTRIES = [
  "versions", "current", "sessions", "logs", "install.lock", "app", "venv",
  "installed-version", "setup-done", "privacy-notice-shown",
];
const CONFIG_FILES = ["env", "config.toml"];
const KEY_NAMES = ["OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY"];
const BEGIN = "# >>> clogem setup >>>";
const END_LINE = /^[ \t]*# <<< clogem setup (?:<<<|>>>)[ \t]*$/m;
const RC_FILES = [".zshrc", ".zprofile", ".bashrc", ".bash_profile", ".profile", ".config/fish/conf.d/clogem.fish", ".config/fish/config.fish"];

function isInside(base, target) {
  const rel = path.relative(path.resolve(base), path.resolve(target));
  return rel !== "" && !rel.startsWith("..") && !path.isAbsolute(rel);
}

function dangerous(dir, home) {
  if (!dir || !String(dir).trim()) return true;
  const d = path.resolve(dir);
  const h = path.resolve(home);
  return d === path.parse(d).root || d === h || h.startsWith(d + path.sep);
}

function exists(p) {
  try {
    fs.lstatSync(p);
    return true;
  } catch (_err) {
    return false;
  }
}

function planUninstall({ dataDir, configDir, home, purge }) {
  const empty = { remove: [], keep: [], rmdirs: [], purge };
  if (dangerous(dataDir, home)) {
    return { ...empty, refused: `Refusing to remove files from ${JSON.stringify(dataDir || "")}: it is not a Clogem folder.` };
  }
  const present = DATA_ENTRIES.filter((name) => exists(path.join(dataDir, name)));
  const hasState = exists(path.join(dataDir, "state"));
  if (!present.length && !hasState) {
    return { ...empty, refused: `Nothing to remove: no Clogem files were found in ${dataDir}.` };
  }
  const remove = present.map((name) => path.join(dataDir, name));
  try {
    for (const name of fs.readdirSync(dataDir)) {
      if (/^\.current-/.test(name)) remove.push(path.join(dataDir, name));
    }
  } catch (_err) {
    // unreadable folder: only the known entries
  }
  const keep = [];
  const cfgFiles = CONFIG_FILES.filter((n) => configDir && exists(path.join(configDir, n)));
  if (purge) {
    if (hasState) remove.push(path.join(dataDir, "state"));
    for (const n of cfgFiles) remove.push(path.join(configDir, n));
  } else {
    if (hasState) keep.push({ what: "memory and history, indexes and caches", where: path.join(dataDir, "state") });
    if (cfgFiles.length) keep.push({ what: "API keys and settings", where: path.join(configDir, cfgFiles.join(", ")) });
  }
  keep.push({ what: "project files: the .clogem folders inside your projects", where: "your projects" });
  const safe = remove.filter((p) => isInside(dataDir, p) || (configDir && isInside(configDir, p)));
  return { remove: safe, keep, rmdirs: [dataDir, configDir].filter(Boolean), purge, dataDir, configDir };
}

function execute(plan, { fsImpl = fs } = {}) {
  for (const p of plan.remove) {
    const inData = plan.dataDir && isInside(plan.dataDir, p);
    const inConfig = plan.configDir && isInside(plan.configDir, p);
    if (!inData && !inConfig) continue; // defence in depth: never delete outside Clogem's folders
    let st;
    try {
      st = fsImpl.lstatSync(p);
    } catch (_err) {
      continue;
    }
    if (st.isSymbolicLink()) {
      fsImpl.unlinkSync(p);
    } else {
      fsImpl.rmSync(p, { recursive: true, force: true });
    }
  }
  for (const dir of plan.rmdirs) {
    try {
      fsImpl.rmdirSync(dir); // only succeeds when it is empty
    } catch (_err) {
      // not empty: something of the user's stays
    }
  }
}

function liveSessionPids(dataDir, isAlive) {
  try {
    return fs.readdirSync(path.join(dataDir, "sessions")).map(Number).filter((pid) => Number.isInteger(pid) && isAlive(pid));
  } catch (_err) {
    return [];
  }
}

function readKeyFile(file) {
  const out = {};
  try {
    for (const line of fs.readFileSync(file, "utf8").split("\n")) {
      const m = /^([A-Z_]+)=(.*)$/.exec(line.trim());
      if (m && KEY_NAMES.includes(m[1])) out[m[1]] = m[2].replace(/^(['"])(.*)\1$/, "$2");
    }
  } catch (_err) {
    // no key file
  }
  return out;
}

function splitBlock(text) {
  const start = text.indexOf(BEGIN);
  if (start < 0) return null;
  const tail = text.slice(start + BEGIN.length);
  const m = END_LINE.exec(tail);
  if (!m) return null;
  return { before: text.slice(0, start), body: tail.slice(0, m.index), after: tail.slice(m.index + m[0].length) };
}

function blockValues(body) {
  const values = {};
  for (const raw of body.split("\n")) {
    const line = raw.trim();
    let m = /^export ([A-Z_]+)=(.*)$/.exec(line);
    if (!m) m = /^set -gx ([A-Z_]+) (.*)$/.exec(line);
    if (m) values[m[1]] = m[2].replace(/^(['"])(.*)\1$/, "$2");
  }
  return values;
}

function planRcBlocks({ home, savedKeys, purge }) {
  const plans = [];
  for (const rel of RC_FILES) {
    const file = path.join(home, rel);
    let text;
    try {
      text = fs.readFileSync(file, "utf8");
    } catch (_err) {
      continue;
    }
    const parts = splitBlock(text);
    if (!parts) continue;
    const values = blockValues(parts.body);
    const lost = KEY_NAMES.filter((k) => values[k] && savedKeys[k] !== values[k]);
    const remove = purge || lost.length === 0;
    plans.push({
      file,
      remove,
      why: remove ? "" : `it holds ${lost.join(", ")}, which is not saved in the Clogem key file (run clogem setup to move it, or use --purge)`,
    });
  }
  return plans;
}

function removeRcBlock(file, { now = new Date() } = {}) {
  const text = fs.readFileSync(file, "utf8");
  const parts = splitBlock(text);
  if (!parts) return null;
  const stamp = now.toISOString().replace(/[-:]/g, "").replace(/\..*$/, "").replace("T", "-");
  const backup = `${file}.clogem-backup-${stamp}`;
  fs.copyFileSync(file, backup);
  try {
    fs.chmodSync(backup, 0o600);
  } catch (_err) {
    // best effort
  }
  const after = parts.after.startsWith("\n") ? parts.after.slice(1) : parts.after;
  fs.writeFileSync(file, parts.before + after);
  return backup;
}

function removePackageCommand(method) {
  switch (method) {
    case "pnpm": return `pnpm remove -g ${PKG}`;
    case "yarn": return `yarn global remove ${PKG}`;
    case "bun": return `bun remove -g ${PKG}`;
    case "volta": return `volta uninstall ${PKG}`;
    case "npx": return "There is nothing to uninstall: npx does not keep a global copy.";
    case "source": return "Delete the folder you cloned, and run: pip uninstall clogem";
    default: return `npm uninstall -g ${PKG}`;
  }
}

module.exports = {
  DATA_ENTRIES, isInside, planUninstall, execute, liveSessionPids, readKeyFile,
  planRcBlocks, removeRcBlock, removePackageCommand,
};

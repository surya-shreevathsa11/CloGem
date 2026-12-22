"use strict";

// `clogem update`: find out how clogem was installed and what the newest version is, then decide
// what to do without touching anything until the update command has succeeded.

const fs = require("fs");
const path = require("path");

const PKG = "@shywolf/clogem";
const RELEASES = "https://github.com/surya-shreevathsa11/CloGem/releases";

function detectInstallMethod(realPkgRoot) {
  const p = String(realPkgRoot || "").split(path.sep).join("/");
  if (/\/_npx\//.test(p)) return "npx";
  if (/\/\.volta\//.test(p)) return "volta";
  if (/\/\.bun\//.test(p)) return "bun";
  if (/\/\.?pnpm\//.test(p) || /\/\.pnpm\//.test(p)) return "pnpm";
  if (/\/yarn\//.test(p) || /\/\.yarn\//.test(p)) return "yarn";
  if (/\/node_modules\//.test(p)) return "npm";
  return "source";
}

function updateCommand(method) {
  const spec = `${PKG}@latest`;
  switch (method) {
    case "npm":
      return { cmd: ["npm", "install", "-g", spec] };
    case "pnpm":
      return { cmd: ["pnpm", "add", "-g", spec] };
    case "yarn":
      return { cmd: ["yarn", "global", "add", spec] };
    case "bun":
      return { cmd: ["bun", "add", "-g", spec] };
    case "volta":
      return { cmd: ["volta", "install", spec] };
    case "npx":
      return { cmd: null, guidance: `This copy runs through npx, which always fetches what you ask for. Run: npx ${spec}` };
    default:
      return { cmd: null, guidance: "This is a source checkout. Update it with: git pull, then pip install -e ." };
  }
}

function parseVersion(text) {
  const [core, pre] = String(text || "").trim().replace(/^v/, "").split("-", 2);
  return { nums: core.split(".").map((n) => Number(n) || 0), pre: pre || "" };
}

function compareVersions(a, b) {
  const x = parseVersion(a);
  const y = parseVersion(b);
  for (let i = 0; i < Math.max(x.nums.length, y.nums.length); i += 1) {
    const d = (x.nums[i] || 0) - (y.nums[i] || 0);
    if (d !== 0) {
      return d < 0 ? -1 : 1;
    }
  }
  if (x.pre === y.pre) return 0;
  if (!x.pre) return 1;
  if (!y.pre) return -1;
  return x.pre < y.pre ? -1 : 1;
}

function prefixWritable(prefix, accessSync = fs.accessSync) {
  if (!prefix) {
    return true; // unknown: let npm report the problem
  }
  let probe = prefix;
  while (!fs.existsSync(probe) && path.dirname(probe) !== probe) {
    probe = path.dirname(probe);
  }
  try {
    accessSync(probe, fs.constants.W_OK);
    return true;
  } catch (_err) {
    return false;
  }
}

function updatePlan({ installed, latest, method, prefixWritable: writable, prefix, home }) {
  if (!latest) {
    return {
      action: "error",
      message: "Could not check the newest version (are you offline?). Nothing was changed. Try again later, or run: npm view @shywolf/clogem version",
    };
  }
  const order = compareVersions(installed, latest);
  if (order === 0) {
    return { action: "none", message: `Already on ${installed}.` };
  }
  if (order > 0) {
    return { action: "none", message: `You are on ${installed}, which is newer than the published ${latest}. Nothing to do.` };
  }
  const notesUrl = `${RELEASES}/tag/v${latest}`;
  const header = `${installed} -> ${latest}`;
  const how = updateCommand(method);
  if (!how.cmd) {
    return { action: "guidance", message: `${header}\n${how.guidance}`, notesUrl };
  }
  if (method === "npm" && !writable) {
    const userPrefix = path.join(home || "~", ".local");
    return {
      action: "needs-prefix",
      notesUrl,
      userPrefixCmd: ["npm", "install", "-g", "--prefix", userPrefix, `${PKG}@latest`],
      sudoCommand: `sudo npm install -g ${PKG}@latest`,
      message: [
        header,
        `npm's global folder (${prefix || "unknown"}) is not writable, so a plain update would fail.`,
        "Choose one:",
        `  - install into your user folder (no sudo): npm install -g --prefix ${userPrefix} ${PKG}@latest`,
        `  - use sudo: sudo npm install -g ${PKG}@latest`,
        "  - or use a Node version manager such as nvm (https://github.com/nvm-sh/nvm), which needs no sudo",
      ].join("\n"),
    };
  }
  return { action: "run", cmd: how.cmd, notesUrl, message: header };
}

// `clogem update --check`: report only. Exit 0 current, 1 an update is available, 2 could not check.
function checkExitCode({ installed, latest }) {
  if (!latest) return 2;
  return compareVersions(installed, latest) < 0 ? 1 : 0;
}

function checkLines({ installed, latest }) {
  const lines = [`Installed: ${installed}`, `Latest:    ${latest || "unknown (could not check)"}`];
  if (latest && compareVersions(installed, latest) < 0) {
    lines.push("An update is available. Run: clogem update");
  } else if (latest) {
    lines.push("You are up to date.");
  }
  return lines;
}

module.exports = {
  checkExitCode,
  checkLines,
  PKG,
  RELEASES,
  detectInstallMethod,
  updateCommand,
  compareVersions,
  prefixWritable,
  updatePlan,
};

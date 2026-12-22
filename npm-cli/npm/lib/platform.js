"use strict";

// Platform checks that run before anything else: Node version, native Windows, WSL.

const MIN_NODE = 20;

function checkNode(versionText, min = MIN_NODE) {
  const major = Number(String(versionText || "").replace(/^v/, "").split(".")[0]);
  if (Number.isFinite(major) && major >= min) {
    return { ok: true, message: "" };
  }
  const shown = String(versionText || "unknown").replace(/^v/, "");
  return {
    ok: false,
    message: [
      `Clogem needs Node.js ${min} or newer, and this is Node ${shown}.`,
      "The Gemini CLI that Clogem works with requires it, and system packages (for example apt on Ubuntu 24.04) often install an older one.",
      "Install a current Node with one of these, then run clogem again:",
      "  nvm:        https://github.com/nvm-sh/nvm   (nvm install 22)",
      "  fnm:        https://github.com/Schniz/fnm",
      "  NodeSource: https://github.com/nodesource/distributions",
    ].join("\n"),
  };
}

function isNativeWindows(platform) {
  return platform === "win32";
}

function nativeWindowsMessage() {
  return [
    "Clogem does not run on native Windows. It runs on Linux, macOS and WSL (Windows Subsystem for Linux).",
    "To use it on Windows:",
    "  1. In PowerShell:   wsl --install",
    "  2. Open the WSL (Ubuntu) terminal, then:   npm install -g @shywolf/clogem",
    "  3. Run:   clogem",
    "Docs: https://github.com/surya-shreevathsa11/CloGem#install",
  ].join("\n");
}

function isWsl(env, procVersionText) {
  if (env && env.WSL_DISTRO_NAME) {
    return true;
  }
  return /microsoft/i.test(String(procVersionText || ""));
}

function wslWarnings({ isWsl: inWsl, cwd, pkgRoot }) {
  if (!inWsl) {
    return [];
  }
  const out = [];
  if (/^\/mnt\/[a-z](\/|$)/i.test(cwd || "")) {
    out.push(
      "This project is on the Windows drive (/mnt/c). It is slow there and file permissions behave oddly. Keep projects in your Linux home, for example ~/projects.",
    );
  }
  if (/^\/mnt\/[a-z](\/|$)/i.test(pkgRoot || "")) {
    out.push(
      "Clogem was installed by the Windows copy of npm (Windows side). Install Node inside WSL (for example with nvm) and run: npm install -g @shywolf/clogem",
    );
  }
  return out;
}

module.exports = { MIN_NODE, checkNode, isNativeWindows, nativeWindowsMessage, isWsl, wslWarnings };

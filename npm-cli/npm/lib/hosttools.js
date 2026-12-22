"use strict";

// What to do when Python is missing. The package names come from clogem/data/host_tools.json, the
// same table the Python setup wizard reads, so the two can never disagree.

const fs = require("fs");
const path = require("path");

function loadTable(pkgRoot) {
  return JSON.parse(fs.readFileSync(path.join(pkgRoot, "clogem", "data", "host_tools.json"), "utf8"));
}

function findManager(platform, table, commandExists) {
  const order = (table.order && table.order[platform === "darwin" ? "darwin" : "linux"]) || [];
  for (const name of order) {
    if (name === "brew") {
      const brew =
        ["/opt/homebrew/bin/brew", "/usr/local/bin/brew"].find((p) => commandExists(p)) ||
        (commandExists("brew") ? "brew" : null);
      if (brew) {
        return { name, exe: brew };
      }
    } else if (commandExists(name)) {
      return { name, exe: name };
    }
  }
  return null;
}

/**
 * Decide how to install Python. Nothing is ever installed without a yes:
 * - "ask":   a terminal is attached, so ask first (the exact command is shown)
 * - "run":   --yes was passed
 * - "print": no terminal (or no sudo): print the command for the user to run
 * - "none":  no known package manager
 */
function pythonInstallPlan({ platform, table, commandExists, uid, interactive, assumeYes }) {
  if (platform === "win32") {
    return { kind: "none" };
  }
  const found = findManager(platform, table, commandExists);
  if (!found) {
    return { kind: "none" };
  }
  const mgr = table.managers[found.name];
  const base = [...mgr.command];
  base[0] = found.exe;
  const packages = mgr.packages.python;
  let cmd = [...base, ...packages];
  let note = "";
  let blocked = false;
  if (mgr.sudo && uid !== 0) {
    if (commandExists("sudo")) {
      cmd = ["sudo", ...cmd];
    } else {
      blocked = true;
      note = "sudo is not installed. Run this as root (or install sudo first):";
    }
  }
  const plan = { manager: found.name, label: `Installing Python with ${mgr.label}`, cmd, display: cmd.join(" "), note };
  if (blocked || (!interactive && !assumeYes)) {
    return { ...plan, kind: "print" };
  }
  return { ...plan, kind: assumeYes ? "run" : "ask" };
}

// Commands that only report (no app needed): they must work before the first install.
function needsApp(args) {
  const first = args[0];
  return !["--help", "-h", "--version", "-V", "version", "doctor", "update", "uninstall"].includes(first);
}

module.exports = { loadTable, findManager, pythonInstallPlan, needsApp };

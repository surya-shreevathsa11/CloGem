"use strict";

// Safety net for upgrades from 0.1.9. That version's `clogem update` runs `npm update` and then deletes
// the app folder, which is where it kept memory.json and the session history. npm runs this script
// during the update, before that delete, so the two files are copied to the state folder first.
//
// It only copies files, never fails the install, and prints a line only when it saved something.

const path = require("path");

try {
  const { clogemDataDir, preserveLegacyState } = require("../lib/legacy.js");
  const dataDir = clogemDataDir();
  const stateDir = path.join(dataDir, "state");
  const saved = preserveLegacyState(path.join(dataDir, "app"), stateDir);
  if (saved.length) {
    console.log(`clogem: saved ${saved.join(" and ")} to ${stateDir} before updating.`);
  }
} catch (_err) {
  // Nothing here may stop an install.
}
process.exit(0);

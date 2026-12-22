# Changelog

## Unreleased (the release after 0.1.9)

### Upgrading from 0.1.9

`clogem update` from 0.1.9 is safe: the new package runs a copy-only install script during `npm update` that saves `memory.json` and the session history into the state folder (`~/.local/share/clogem/state/`) before 0.1.9's launcher deletes the app folder. If you run npm with scripts disabled (`ignore-scripts=true`), copy those two files yourself first (see the README, "Upgrading from 0.1.9").

### Highlights

- Keys are stored in a private file (`~/.config/clogem/env`), not in your shell startup file. `clogem setup` moves keys from an old block and offers to remove it.
- `clogem setup` ends by checking that each provider works. New: `clogem doctor`, `/permissions`, `/memory`, `/mcp/trust`.
- Atomic, versioned install with a lock; running sessions survive an update. `clogem update` says `Already on x.y.z.` when current, picks the right command for how you installed Clogem and rebuilds with progress.
- Node.js 20 or newer. Native Windows is not supported: use WSL.
- Security: child processes no longer inherit your API keys, prompts go over stdin, the validation sandbox has no network by default, generated code only runs after you agree, MCP plugins and folders need trust, secrets are redacted before they are sent, and memory is per project.

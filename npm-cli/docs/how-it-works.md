# How Clogem works

What Clogem is, how the roles and providers fit together, and why use it instead of the plain CLIs.

---

## Features

- Iterative improvement loop
- Independent review (no bias from generation)
- Code diff (before vs after)
- Improvement summary
- Multi-file project generation
- CLI-based workflow (fast and repeatable)

Detailed capability reference: [`features.md`](features.md)  
Command reference: [`commands.md`](commands.md)

## How Codex, Gemini, and Claude work in Clogem

Clogem is an **orchestrator**: it calls external models through **named roles**. You can change which **provider** (Codex / Gemini / Claude) handles each role; defaults favor **Codex for authoring** and **Gemini for independent review**, so the reviewer is never the same “voice” as the drafter.

### Default role → provider map

| Role | Default provider | Role in the app |
|------|------------------|-----------------|
| **orchestrator** | Codex | Conversation, `/ask`, `/research` compile, and memory |
| **planner** | Grok (Codex if Grok is missing) | Planning step before implementation. Grok is used when the `grok` CLI or `XAI_API_KEY` is available; otherwise this role stays on Codex. |
| **coder** | Codex | Draft code, apply diffs, improvement passes after review |
| **reviewer** | Gemini | **Independent** review of generated code (security, design, consistency) |
| **summariser** | Gemini | Short summaries of outcomes and diffs |

**Claude** is **optional**. It is used only when you assign one or more roles to `claude` (for example `coder=claude`) via `--role-provider` or `CLOGEM_ROLE_PROVIDER_MAP`. Claude runs through the **Anthropic SDK** only (`ANTHROPIC_API_KEY`); there is no separate `claude` CLI inside Clogem.

**Grok** plans by default. It is a coding agent (Grok Build): strong at turning a task into a concrete plan, tool use, and a second opinion that is neither the Codex drafter nor the Gemini reviewer. When `grok` is on `PATH`, Clogem calls `grok -p …` after `grok` browser login. If the CLI is missing and `XAI_API_KEY` is unset, the planner falls back to Codex and Clogem still starts. The xAI API (`https://api.x.ai/v1`) is pay-per-token and is not the free grok.com chat quota. Set `CLOGEM_GROK_BACKEND=sdk` to force the API. Map other roles with `--role-provider coder=grok` if you want Grok to draft as well.

### How a turn flows

A normal message is a conversation. The **orchestrator** (Codex by default) answers it. `/ask`, `/debug`, and `/agent` stay on that path and do not write project files. `/plan` writes a plan. `/research` asks each available model at the same time, then the orchestrator compiles one answer.

`/build` is the command that writes files. It does not spend a call deciding whether to build:

1. **Planner** (**Grok** when installed, otherwise **Codex**) outlines the change. **Coder** (**Codex**) produces or edits code.
2. **Reviewer** (**Gemini**) audits the result without having authored it.
3. **Coder** (**Codex**) applies improvements informed by review.
4. **Summariser** (**Gemini**) condenses what changed.

Live weather or news questions can call **Gemini + Google Search grounding** on the SDK path only. See `CLOGEM_GEMINI_REALTIME` below.

### Backends: CLI vs SDK

| Provider | How Clogem talks to it |
|----------|-------------------------|
| **Codex** | `codex exec …` (**CLI**) and/or **OpenAI SDK** (`CLOGEM_CODEX_BACKEND=auto\|sdk\|cli`) |
| **Gemini** | `gemini …` (**CLI**) and/or **Google GenAI SDK** (`CLOGEM_GEMINI_BACKEND=auto\|sdk\|cli`) — review, summary, optional grounded “today” answers |
| **Claude** | **Anthropic SDK only** (`CLOGEM_CLAUDE_BACKEND=sdk`) |
| **Grok** | `grok -p …` (**CLI**, browser login) and/or **xAI API** via the OpenAI SDK (`CLOGEM_GROK_BACKEND=auto\|sdk\|cli`, `XAI_API_KEY`) |

In **`auto`**, Clogem prefers the **CLI** when it is available and falls back to the SDK only if the CLI is not found. For Gemini, this means `auto` uses the `gemini` CLI path even when `GEMINI_API_KEY` is set — which fails for personal accounts whose CLI Google login is deprecated. **Individuals must set `CLOGEM_GEMINI_BACKEND=sdk`** and provide `GEMINI_API_KEY` or `GOOGLE_API_KEY`.

---

## Why Use Clogem Over Standalone CLIs?

Standalone CLIs like `codex` or `gemini` are great for quick, direct edits.  
Clogem is optimized for engineering quality on larger tasks by adding review and validation around model calls. You start that loop with `/build`.

### 1) Workflow Rigor (Dual-Agent Loop)

- **Standalone:** usually single-author flow (model writes, human reviews).
- **Clogem:** `Codex draft -> Gemini independent review -> Codex improve`, which mirrors a PR author/reviewer pattern and reduces shallow or hallucinated output.

### 2) Explicit `/build`

- **Standalone:** mixed prompts can jump into implementation too early.
- **Clogem:** a normal message is a conversation. `/build` is the command that writes project files.

### 3) Frontend Rules for UI-heavy Builds

- **Standalone:** strong general-purpose UI generation, but no consistent quality bar for markup, accessibility or responsiveness.
- **Clogem:** when a `/build` names a frontend toolchain (Tailwind, React, Vue, ...), strict rules from `clogem/ai/FRONTEND.md` (semantic HTML, accessibility, responsive CSS, restrained visual style) are added to the prompts, and the visual review checks the result.

### 4) Persistent Context + Managed Memory

- **Standalone:** strong session context, but long-term project decisions are easy to lose across runs.
- **Clogem:** remembers stack, constraints and decisions **per project** in the Clogem state folder (see [Where Clogem keeps your data](safety-and-data.md#where-clogem-keeps-your-data)), with pruning to keep context focused. Model suggestions are saved only after you agree, and `/memory` shows, forgets or clears them.

### 5) Self-Correcting Validation Loop

- **Standalone:** you usually run tests/lint manually and paste failures back.
- **Clogem:** can run detected checks in sandbox/Docker and feed failures back into an automatic correction pass.

### Quick Comparison


| Dimension          | Standalone CLIs (`gemini`, `codex`) | Clogem                                         |
| ------------------ | ----------------------------------- | --------------------------------------------- |
| Model usage        | Single-provider, direct             | Multi-provider orchestration                  |
| Review process     | Human-only review                   | Cross-model peer review (`Codex <-> Gemini`)  |
| Context continuity | Mostly session-scoped               | Persistent summarized project memory          |
| Validation         | Manual test/lint loop               | Auto-sandboxed validation + retry             |
| Primary strength   | Speed, one-off tasks                | Quality, correctness, multi-file project work |


### Practical Guidance

- Use **standalone CLIs** for quick scripts, short Q&A, and small one-file changes.
- Use **Clogem** for feature builds, refactors, architecture work, and tasks where you want independent review plus automated verification.

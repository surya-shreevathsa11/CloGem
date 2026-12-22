# Provider CLIs: Codex, Gemini and Grok

Installing and signing in to each provider's own command-line tool.

---

## Part C — Codex CLI (npm)

Official package: `**@openai/codex**`. See [openai/codex](https://github.com/openai/codex) and [Codex documentation](https://developers.openai.com/codex).

### Install globally

```bash
sudo npm install -g @openai/codex
```

### Verify

```bash
codex --version
```

Run `codex` once and complete sign-in (e.g. ChatGPT or API key) per upstream docs.

---

## Part D — Gemini CLI (npm)

Official package: `**@google/gemini-cli**`. See [google-gemini/gemini-cli](https://github.com/google-gemini/gemini-cli) and [Gemini CLI docs](https://geminicli.com/docs/).

### Install globally

```bash
npm install -g @google/gemini-cli
```

Optional tags (from upstream):

```bash
npm install -g @google/gemini-cli@latest
```

### Run without a global install (npx)

```bash
npx @google/gemini-cli --help
```

`clogem` expects the `gemini` command on `PATH`, so prefer a global install for daily use.

### Verify

```bash
gemini --help
```

`gemini -p "hello"` can be used to confirm the CLI itself works (CLI-backend verification only). **Individuals using `CLOGEM_GEMINI_BACKEND=sdk` do not need the CLI to accept Google login** — Clogem will use the API key directly and the CLI sign-in step is not required.

**Authentication:**

- **Individuals (recommended):** Personal Google login on Gemini CLI is deprecated as of June 2026. Set `GEMINI_API_KEY` (get one at <https://aistudio.google.com/apikey>) and set `CLOGEM_GEMINI_BACKEND=sdk`. Do not rely on the Gemini CLI Google-login flow for personal accounts, and do not use `CLOGEM_GEMINI_BACKEND=auto` — with the CLI on `PATH`, `auto` routes through the CLI, not the SDK.
- **Enterprise / paid CLI setups:** Gemini CLI may still work for Code Assist or API-key-authenticated CLI configurations. Clogem can use `CLOGEM_GEMINI_BACKEND=cli` when the `gemini` CLI is functional.

See also the upstream [authentication guide](https://github.com/google-gemini/gemini-cli/blob/main/README.md#-authentication-options).

---

## Grok CLI (planner role)

Grok is the default **planner** when the CLI (or `XAI_API_KEY`) is available. Codex still drafts and Gemini still reviews.

### Install

macOS and Linux:

```bash
curl -fsSL https://x.ai/cli/install.sh | bash
```

The binary lands in `~/.grok/bin`. The installer adds that directory to your shell config. Open a new terminal, or run:

```bash
export PATH="$HOME/.grok/bin:$PATH"
grok --version
```

### Sign in

```bash
grok
```

Finish the browser login. Headless checks:

```bash
grok -p "Reply with exactly: ok"
```

Without `grok` and without `XAI_API_KEY`, Clogem starts normally and the planner stays on Codex.

To force the paid API instead of the CLI:

```bash
export XAI_API_KEY="xai-..."
export CLOGEM_GROK_BACKEND=sdk
```

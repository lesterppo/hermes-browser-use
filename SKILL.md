---
name: browser-use-tool
description: Use when integrating browser-use autonomous browser agent with Hermes.
version: 1.0.0
author: Peter (lesterppo)
license: MIT
---

# browser-use-tool

Native Hermes tool wrapping [browser-use](https://github.com/browser-use/browser-use)
(106k+ GitHub stars) as an autonomous browser agent.

## Install

```bash
git clone https://github.com/lesterppo/hermes-browser-use.git
cd hermes-browser-use
bash install.sh
```

Then restart Hermes. The tool auto-discovers via AST scanner.

## Usage

```
browser_use(action='run', task='Go to example.com and get the page title')
browser_use(action='run', task='Find the top HN post', provider='deepseek')
```

## Provider Config

| Provider | Env Var | Notes |
|----------|---------|-------|
| DeepSeek | `DEEPSEEK_API_KEY` | `dont_force_structured_output=True`, schema in system prompt |
| OpenAI | `OPENAI_API_KEY` | Full `json_schema` structured output |
| Anthropic | `ANTHROPIC_API_KEY` | Full structured output |
| Google | `GOOGLE_API_KEY` | Full structured output |
| BrowserUse | `BROWSER_USE_API_KEY` | Optimized bu-2-0 model |

## Debugging

If the tool fails:

1. **Browser launch hangs** — browser-use's `LocalBrowserWatchdog` hangs on native Linux.
   This tool bypasses it by pre-launching Chrome with CDP. Ensure Chrome is installed.

2. **DeepSeek returns empty results** — the model fabricates extraction without
   actually reading the DOM. Use OpenAI/Anthropic for reliable extraction.

3. **"browser-use not installed"** — run `uv pip install browser-use playwright`
   in the Hermes venv.

4. **Orphaned Chrome processes** — `pkill -f "chrome.*chrome_bu_profile"`

## Token Efficiency

- Schema: 1,272 chars (~318 tokens)
- Output keys: ≤ 2 chars (`ok`, `s`, `st`, `u`, `p`, `m`, `f`, `e`)
- Full result on disk: `~/.hermes/browser_use_output/`

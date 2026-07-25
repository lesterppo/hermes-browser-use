# AGENTS.md — Hermes Browser Use Tool

Instructions for AI coding assistants and Hermes agents integrating this tool.

## What This Repo Is

A single-file native Hermes tool that wraps [browser-use](https://github.com/browser-use/browser-use)
(106k+ stars) as an autonomous browser agent for Hermes Agent. One `browser_use`
tool with `action='run'` delegates complex multi-step web tasks to browser-use's
own LLM-powered agent loop.

## Quick Install (for AI Agents)

When a user asks you to install this tool, run:

```bash
bash install.sh
```

That's it. The script is idempotent — safe to run multiple times.
It copies the tool file, wires it into `_HERMES_CORE_TOOLS`, and installs dependencies.

If you need to pass a custom Hermes agent directory:

```bash
bash install.sh /path/to/hermes-agent
```

## How the Tool Works

```
Hermes → browser_use(action='run', task='...', provider='deepseek')
  → browser_use_tool.py
    → _launch_chrome(headless=True)         # launches Chrome with CDP
    → _resolve_llm(provider)                # picks LLM from env vars
    → browser_use.Agent(task, llm, cdp_url) # runs autonomous agent
    → returns pointer JSON {ok, s, st, u, p, m, f}
```

Key design decisions:
- **Pre-launched Chrome with CDP** — NOT browser-use's internal `LocalBrowserWatchdog`
  which hangs on native Linux (30s event timeout in bubus).
- **DeepSeek bypass** — `dont_force_structured_output=True` + `add_schema_to_system_prompt=True`
  because DeepSeek doesn't support `response_format: json_schema`.
- **Auto-detect provider** from env vars in order: DEEPSEEK → OPENAI → ANTHROPIC → GOOGLE → BROWSERUSE.

## Token Efficiency

- Schema: 1272 chars (~318 tokens)
- All output keys ≤ 2 chars: `ok`, `s`, `st`, `u`, `p`, `m`, `f`, `e`
- Inline preview capped at 800 chars
- Full result saved to `~/.hermes/browser_use_output/bu_<hash>_<ts>.json`
- `check_fn` gates on browser-use importability (tool hidden when not installed)

## Files

| File | Purpose |
|------|---------|
| `browser_use_tool.py` | The tool (copy to `tools/` in Hermes agent checkout) |
| `install.sh` | Idempotent installer (copy + wire + deps + verify) |
| `AGENTS.md` | This file — AI agent discoverability |
| `SKILL.md` | Hermes skill file for skill import |

## Provider Support

| Provider | Env Var | Model | Notes |
|----------|---------|-------|-------|
| DeepSeek | `DEEPSEEK_API_KEY` | deepseek-v4-pro | `dont_force_structured_output=True` |
| OpenAI | `OPENAI_API_KEY` | gpt-4o | Full structured output |
| Anthropic | `ANTHROPIC_API_KEY` | claude-sonnet-4-6 | Full structured output |
| Google | `GOOGLE_API_KEY` | gemini-2.5-flash | Full structured output |
| BrowserUse | `BROWSER_USE_API_KEY` | bu-2-0 | Optimized for browser tasks |

## Pitfalls for AI Agents

1. **DeepSeek v4-pro hallucinates extraction results** — the model fabricates task
   completion without actually extracting DOM data. browser-use's built-in judge
   catches this but it wastes tokens. For reliable extraction, prefer
   OpenAI/Anthropic models.

2. **Chrome must be installed** — the tool searches `/usr/bin/google-chrome*`
   then Playwright's bundled Chromium. On headless servers, install with:
   ```bash
   playwright install chromium
   ```

3. **Headless mode uses `--headless=new`** — needs Chrome 112+.

4. **First run downloads uBlock/cookie extensions** — expect ~10s delay.

5. **Orphaned Chrome processes** — if the tool crashes, Chrome may stay running.
   Clean up with:
   ```bash
   pkill -f "chrome.*chrome_bu_profile"
   ```

## Verification

After installing, verify with:

```python
cd ~/.hermes/hermes-agent
python3 -c "
import sys; sys.path.insert(0, '.')
from tools.browser_use_tool import check_requirements
print('OK' if check_requirements() else 'FAIL: browser-use not installed')
"
```

## License

MIT — see `browser_use_tool.py` header.

# Hermes Browser Use Tool

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Native [Hermes Agent](https://github.com/NousResearch/hermes-agent) tool wrapping
[browser-use](https://github.com/browser-use/browser-use) (106k+ GitHub stars) as
an autonomous browser agent. Delegate complex multi-step web tasks to browser-use's
own LLM-powered agent loop.

## Quick Install

```bash
git clone https://github.com/lesterppo/hermes-browser-use.git
cd hermes-browser-use
bash install.sh
```

The installer is idempotent — safe to run multiple times.

## Usage

From within a Hermes session:

```
browser_use(action='run', task='Go to example.com and get the page title')
```

More complex tasks:

```
browser_use(action='run', task='Search for the top 3 Python web scraping libraries on GitHub and compare their stars', provider='deepseek')
```

## Provider Auto-Detection

The tool auto-detects the LLM provider from available environment variables:

| Priority | Env Var | Model |
|----------|---------|-------|
| 1 | `DEEPSEEK_API_KEY` | deepseek-v4-pro |
| 2 | `OPENAI_API_KEY` | gpt-4o |
| 3 | `ANTHROPIC_API_KEY` | claude-sonnet-4-6 |
| 4 | `GOOGLE_API_KEY` | gemini-2.5-flash |
| 5 | `BROWSER_USE_API_KEY` | bu-2-0 |

Or force a specific provider:

```
browser_use(action='run', task='...', provider='openai', model='gpt-4o')
```

## Architecture

```
Hermes → browser_use(action='run', task='...')
  → Launch Chrome with CDP
  → browser_use Agent + LLM
  → Navigate, click, type, extract
  → Return pointer JSON
```

Key design: pre-launches Chrome with CDP (bypasses browser-use's flaky
`LocalBrowserWatchdog` which hangs on native Linux).

## Output

Token-efficient pointer JSON:

```json
{
  "ok": true,
  "s": "Example Domain",
  "st": 3,
  "u": "https://example.com/",
  "p": "deepseek",
  "m": "deepseek-v4-pro",
  "f": "~/.hermes/browser_use_output/bu_<hash>_<ts>.json"
}
```

Full agent history saved to disk at the `f` path.

## Token Footprint

- Schema: 1,272 chars (~318 tokens)
- Output keys: all ≤ 2 characters
- Inline preview: capped at 800 chars
- `check_fn` gates on browser-use importability — hidden when not installed

## Requirements

- Python ≥ 3.11
- [Hermes Agent](https://github.com/NousResearch/hermes-agent) checkout
- Chrome or Chromium (auto-detected, or install via `playwright install chromium`)
- At least one LLM API key (see Provider Auto-Detection above)

## Manual Installation

If `install.sh` doesn't work for your setup:

1. Copy `browser_use_tool.py` to `tools/` in your Hermes agent checkout
2. Add `"browser_use"` to `_HERMES_CORE_TOOLS` in `toolsets.py`
3. Install deps: `uv pip install browser-use playwright`
4. Restart Hermes

## Known Limitations

- **DeepSeek v4-pro hallucinates extraction results** — for reliable data extraction,
  use OpenAI/Anthropic models. browser-use's built-in judge catches fabrication but
  wastes tokens.
- **Needs Chrome** — the tool launches Chrome as a subprocess. On headless servers,
  install Chromium via Playwright.
- **Not for simple single-page ops** — use Hermes' built-in `browser_navigate`/`browser_click`
  for atomic actions. This tool is for complex multi-step autonomous tasks.

## License

MIT — see [browser_use_tool.py](browser_use_tool.py) header.

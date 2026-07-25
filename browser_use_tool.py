#!/usr/bin/env python3
"""
browser_use_tool — AI-agent-native autonomous browser agent via browser-use.

Wraps browser-use (github.com/browser-use/browser-use, 106k+ stars) as a native
Hermes tool. Delegate complex multi-step browser tasks to browser-use's own Agent
loop powered by any LLM (OpenAI, Anthropic, Google, DeepSeek, or browser-use's own
optimized bu-* models). Not a replacement for Hermes' atomic browser actions —
this is the autonomous "go do this web task" delegation path.

License: MIT
Copyright 2026 Peter (lesterppo)

Actions:
  run — autonomous agent: describe a task, it completes it in a browser

Architecture:
  Hermes → browser_use_tool → launch Chrome CDP → browser_use Agent → result

Output: compact pointer JSON (short keys) for token efficiency.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ── Hermes integration helpers ─────────────────────────────────────────────────

def _get_hermes_home() -> Path:
    env = os.environ.get("HERMES_HOME", "")
    if env:
        return Path(env)
    return Path.home() / ".hermes"


_OUTPUT_DIR = _get_hermes_home() / "browser_use_output"
_CHROME_PROFILE_DIR = _get_hermes_home() / "chrome_bu_profile"

# ── Lazy import (thread-safe, one-shot) ────────────────────────────────────────

_browser_use = None
_bu_lock = threading.Lock()
_bu_import_error: str | None = None

def _get_browser_use():
    global _browser_use, _bu_import_error
    if _browser_use is not None:
        return _browser_use
    if _bu_import_error is not None:
        return None
    with _bu_lock:
        if _browser_use is not None:
            return _browser_use
        if _bu_import_error is not None:
            return None
        try:
            import browser_use  # noqa: F811
            _browser_use = browser_use
            return _browser_use
        except ImportError as e:
            _bu_import_error = str(e)
            return None


def check_requirements() -> bool:
    return _get_browser_use() is not None


# ── Chrome management ──────────────────────────────────────────────────────────

def _find_chrome() -> str | None:
    """Find a Chrome/Chromium executable."""
    paths = [
        "/usr/bin/google-chrome-stable",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/snap/bin/chromium",
    ]
    # Also check Playwright's bundled Chromium
    pw_base = os.path.expanduser("~/.cache/ms-playwright")
    if os.path.isdir(pw_base):
        import glob
        matches = sorted(glob.glob(f"{pw_base}/chromium-*/chrome-linux*/chrome"))
        if matches:
            paths.insert(0, matches[-1])  # newest first

    for p in paths:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def _find_free_port() -> int:
    """Find a free TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _launch_chrome(headless: bool = True, port: int | None = None) -> tuple[subprocess.Popen, int, str]:
    """Launch Chrome with CDP. Returns (process, port, cdp_url)."""
    chrome = _find_chrome()
    if not chrome:
        raise RuntimeError("No Chrome/Chromium found. Install: sudo apt install google-chrome-stable")

    if port is None:
        port = _find_free_port()

    # Prepare user data dir
    _CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    args = [
        chrome,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={_CHROME_PROFILE_DIR}",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-sandbox",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-sync",
        "--disable-translate",
        "--disable-default-apps",
        "--mute-audio",
        "--hide-scrollbars",
        "--metrics-recording-only",
        "--disable-features=TranslateUI,BlinkGenPropertyTrees",
    ]
    if headless:
        args.insert(1, "--headless=new")

    logger.debug(f"Launching Chrome: {chrome} --remote-debugging-port={port}")
    proc = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        preexec_fn=os.setsid,  # process group for cleanup
    )

    # Wait for CDP
    cdp_url = _wait_for_cdp(port, timeout=20)
    return proc, port, cdp_url


def _wait_for_cdp(port: int, timeout: float = 20) -> str:
    """Wait for Chrome CDP to become available."""
    import urllib.request
    import urllib.error

    deadline = time.time() + timeout
    last_err = ""
    while time.time() < deadline:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/json/version")
            with urllib.request.urlopen(req, timeout=2) as resp:
                if resp.status == 200:
                    return f"http://127.0.0.1:{port}"
        except (urllib.error.URLError, OSError) as e:
            last_err = str(e)
        time.sleep(0.2)
    raise TimeoutError(f"Chrome CDP not reachable within {timeout}s: {last_err}")


def _kill_chrome(proc: subprocess.Popen) -> None:
    """Kill Chrome process group."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, OSError):
        pass


# ── LLM resolution ─────────────────────────────────────────────────────────────

def _resolve_llm(model: str = "", api_key: str = "", provider: str = ""):
    """Resolve LLM. Returns (llm_instance, provider_name, model_id) or (None, ...)."""
    # Auto-detect provider
    if not provider:
        if model.startswith("openai/") or (not model and os.environ.get("OPENAI_API_KEY")):
            provider = "openai"
        elif model.startswith("deepseek/") or (not model and os.environ.get("DEEPSEEK_API_KEY")):
            provider = "deepseek"
        elif model.startswith("anthropic/") or (not model and os.environ.get("ANTHROPIC_API_KEY")):
            provider = "anthropic"
        elif model.startswith("google/") or (not model and os.environ.get("GOOGLE_API_KEY")):
            provider = "google"
        elif os.environ.get("BROWSER_USE_API_KEY"):
            provider = "browseruse"
        else:
            provider = "browseruse"

    for prefix in ["openai/", "deepseek/", "anthropic/", "google/"]:
        if model.startswith(prefix):
            model = model[len(prefix):]
            break

    if provider == "deepseek":
        from browser_use import ChatOpenAI
        key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
        if not key:
            return None, "deepseek", model
        llm = ChatOpenAI(
            model=model or "deepseek-v4-pro",
            base_url="https://api.deepseek.com/v1",
            api_key=key,
            dont_force_structured_output=True,
            add_schema_to_system_prompt=True,
        )
        return llm, "deepseek", model or "deepseek-v4-pro"

    elif provider == "openai":
        from browser_use import ChatOpenAI
        key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not key:
            return None, "openai", model
        return ChatOpenAI(model=model or "gpt-4o", api_key=key), "openai", model or "gpt-4o"

    elif provider == "anthropic":
        from browser_use import ChatAnthropic
        key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            return None, "anthropic", model
        return ChatAnthropic(model=model or "claude-sonnet-4-6", api_key=key), "anthropic", model or "claude-sonnet-4-6"

    elif provider == "google":
        from browser_use import ChatGoogle
        key = api_key or os.environ.get("GOOGLE_API_KEY", "")
        if not key:
            return None, "google", model
        return ChatGoogle(model=model or "gemini-2.5-flash", api_key=key), "google", model or "gemini-2.5-flash"

    elif provider == "browseruse":
        from browser_use import ChatBrowserUse
        key = api_key or os.environ.get("BROWSER_USE_API_KEY", "")
        if key:
            os.environ["BROWSER_USE_API_KEY"] = key
        try:
            return ChatBrowserUse(model=model or "bu-2-0"), "browseruse", model or "bu-2-0"
        except Exception as e:
            return None, "browseruse", str(e)

    return None, provider, f"Unknown provider: {provider}"


# ── Async helpers ──────────────────────────────────────────────────────────────

def _run_async(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                return pool.submit(asyncio.run, coro).result(timeout=300)
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


# ── Core action handler ────────────────────────────────────────────────────────

async def _action_run_async(
    task: str,
    model: str = "",
    api_key: str = "",
    provider: str = "",
    max_steps: int = 25,
    headless: bool = True,
    use_vision: bool = False,
) -> dict:
    """Run an autonomous browser agent task."""
    bu = _get_browser_use()
    if bu is None:
        return {"ok": False, "e": "browser-use not installed. Run: uv pip install browser-use"}

    # Resolve LLM
    llm, resolved_provider, resolved_model = _resolve_llm(model=model, api_key=api_key, provider=provider)
    if llm is None:
        return {
            "ok": False,
            "e": f"Could not create LLM for provider '{resolved_provider}'. "
                 f"Set {resolved_provider.upper()}_API_KEY env var.",
        }

    logger.info(f"Browser-use: provider={resolved_provider}, model={resolved_model}, task={task[:100]}")

    # Launch Chrome with CDP
    chrome_proc = None
    try:
        chrome_proc, port, cdp_url = _launch_chrome(headless=headless)
        logger.debug(f"Chrome CDP ready: {cdp_url}")

        # Create browser profile with CDP URL
        from browser_use import BrowserProfile, BrowserSession
        profile = BrowserProfile(
            cdp_url=cdp_url,
            headless=headless,
            disable_security=True,
        )

        # We create a browser session directly (NOT via Agent which triggers watchdog)
        # Instead, use agent with browser_profile
        Agent = bu.Agent
        agent = Agent(
            task=task,
            llm=llm,
            browser_profile=profile,
            use_vision=use_vision and resolved_provider not in ("deepseek",),
        )

        history = await agent.run(max_steps=max_steps)

        # Extract results — prefer last meaningful content
        final_url = ""
        steps_count = 0
        summary = ""
        all_results = []

        if history and hasattr(history, "history"):
            hlist = history.history
            steps_count = len(hlist)
            for h in hlist:
                if hasattr(h, "state") and h.state:
                    s = h.state
                    if hasattr(s, "url") and s.url:
                        final_url = str(s.url)
                    # Use the LAST state title as fallback (not first — that's "Initial Actions")
                    t = getattr(s, "title", "")
                    if t and t != "Initial Actions":
                        summary = str(t)
                if hasattr(h, "result") and h.result:
                    rlist = h.result if isinstance(h.result, list) else [h.result]
                    for r in rlist:
                        content = getattr(r, "extracted_content", "")
                        if content:
                            all_results.append(str(content))
                        s_text = getattr(r, "summary", "")
                        if s_text:
                            summary = str(s_text)  # result summary takes priority

        if not summary and all_results:
            summary = " | ".join(all_results[-3:])
        if not summary:
            summary = f"Completed {steps_count} steps"

        # Save full history
        _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        import hashlib
        slug = hashlib.md5(task.encode()).hexdigest()[:10]
        ts = int(time.time())
        out_path = _OUTPUT_DIR / f"bu_{slug}_{ts}.json"
        try:
            serializable = []
            if history and hasattr(history, "history"):
                for h in history.history:
                    d = {}
                    if hasattr(h, "state") and h.state:
                        s = h.state
                        d["url"] = str(getattr(s, "url", ""))
                        d["title"] = str(getattr(s, "title", ""))
                    if hasattr(h, "result") and h.result:
                        rlist = h.result if isinstance(h.result, list) else [h.result]
                        d["results"] = [
                            {"c": str(getattr(r, "extracted_content", ""))[:500]}
                            for r in rlist
                        ]
                    serializable.append(d)
            out_path.write_text(json.dumps(serializable, ensure_ascii=False, indent=2))
        except Exception:
            out_path.write_text(json.dumps({
                "task": task, "steps": steps_count, "summary": summary, "url": final_url,
            }))

        preview = summary[:800]
        if len(summary) > 800:
            preview += "..."

        return {
            "ok": True,
            "s": preview,
            "st": steps_count,
            "u": final_url,
            "p": resolved_provider,
            "m": resolved_model,
            "f": str(out_path),
        }

    except Exception as e:
        import traceback
        logger.error(f"Agent error: {traceback.format_exc()}")
        return {"ok": False, "e": f"{type(e).__name__}: {e}"}
    finally:
        if chrome_proc:
            _kill_chrome(chrome_proc)


# ── Main entry point ───────────────────────────────────────────────────────────

def browser_use_tool(
    action: str = "run",
    task: str = "",
    model: str = "",
    api_key: str = "",
    provider: str = "",
    max_steps: int = 25,
    headless: bool = True,
    use_vision: bool = False,
    **kw,
) -> str:
    """Autonomous browser agent via browser-use. Give it a natural-language web task.

    Args:
        action: 'run' (autonomous agent).
        task: Natural-language task description.
        model: Model id with optional prefix: 'deepseek-chat', 'openai/gpt-4o',
               'anthropic/claude-sonnet-4-6', 'google/gemini-2.5-flash'.
               Default: auto-detect from available API keys.
        api_key: Optional API key override.
        provider: Force provider: deepseek/openai/anthropic/google/browseruse.
        max_steps: Max agent steps (default 25, max 100).
        headless: Run browser headless (default True).
        use_vision: Enable vision for capable models (default False).
    """
    if not check_requirements():
        return json.dumps({"ok": False, "e": "browser-use not installed. Run: uv pip install browser-use"})

    action = action.lower().strip()

    if action == "run":
        if not task or not task.strip():
            return json.dumps({"ok": False, "e": "task is required for 'run' action"})
        max_steps = min(max(max_steps, 1), 100)
        result = _run_async(_action_run_async(
            task=task.strip(),
            model=model.strip(),
            api_key=api_key.strip(),
            provider=provider.strip(),
            max_steps=max_steps,
            headless=headless,
            use_vision=use_vision,
        ))
        return json.dumps(result, ensure_ascii=False)

    return json.dumps({"ok": False, "e": f"Unknown action '{action}'. Valid: run"})


# ── Hermes Agent registration ──────────────────────────────────────────────────

from tools.registry import registry

_BROWSER_USE_SCHEMA: dict[str, Any] = {
    "name": "browser_use",
    "description": (
        "Autonomous browser agent via browser-use. Give it a natural-language web "
        "task and its LLM-powered agent completes it — navigates, clicks, types, "
        "fills forms, extracts data. Uses DeepSeek/OpenAI/Anthropic/Google/BrowserUse "
        "LLMs. For complex multi-step tasks. Not for simple single-page ops (use "
        "browser_navigate/click). Output: pointer JSON (ok,s,st,u,f). Full result on disk."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["run"],
                "description": "Run autonomous browser agent.",
            },
            "task": {
                "type": "string",
                "description": "Natural-language task. E.g.: 'Find the top 3 Python web scraping libraries on GitHub and compare their stars'.",
            },
            "model": {
                "type": "string",
                "description": "Model: 'deepseek-chat', 'openai/gpt-4o', 'anthropic/claude-sonnet-4-6', 'google/gemini-2.5-flash'. Default: auto-detect from API keys.",
            },
            "provider": {
                "type": "string",
                "description": "Force provider: deepseek/openai/anthropic/google/browseruse. Default: auto-detect.",
            },
            "max_steps": {
                "type": "integer",
                "default": 25,
                "description": "Max agent steps (1-100, default 25).",
            },
            "headless": {
                "type": "boolean",
                "default": True,
                "description": "Run headless (default true).",
            },
        },
        "required": ["action", "task"],
    },
}

registry.register(
    name="browser_use",
    toolset="web",
    schema=_BROWSER_USE_SCHEMA,
    handler=lambda args, **kw: browser_use_tool(
        action=args.get("action", "run"),
        task=args.get("task", ""),
        model=args.get("model", ""),
        api_key=args.get("api_key", ""),
        provider=args.get("provider", ""),
        max_steps=int(args.get("max_steps", 25)),
        headless=bool(args.get("headless", True)),
        use_vision=bool(args.get("use_vision", False)),
        task_id=kw.get("task_id"),
    ),
    check_fn=check_requirements,
    max_result_size_chars=2000,
)


# ── Standalone CLI ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python3 browser_use_tool.py '<task>' [--model MODEL] [--no-headless] [--provider deepseek|openai]")
        print()
        print("Examples:")
        print("  browser_use_tool.py 'Go to example.com and get the page title'")
        print("  browser_use_tool.py 'Find the top HN post today' --provider deepseek")
        print("  browser_use_tool.py 'Search for Python jobs on indeed.com' --no-headless")
        sys.exit(1)

    task = sys.argv[1]
    headless = "--no-headless" not in sys.argv
    model = ""
    provider = ""
    if "--model" in sys.argv:
        idx = sys.argv.index("--model")
        if idx + 1 < len(sys.argv):
            model = sys.argv[idx + 1]
    if "--provider" in sys.argv:
        idx = sys.argv.index("--provider")
        if idx + 1 < len(sys.argv):
            provider = sys.argv[idx + 1]

    t0 = time.time()
    result = browser_use_tool(action="run", task=task, model=model, provider=provider, headless=headless)
    elapsed = time.time() - t0
    print(result)
    print(f"\nElapsed: {elapsed:.1f}s", file=sys.stderr)

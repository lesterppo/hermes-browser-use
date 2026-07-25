#!/usr/bin/env bash
# install.sh — Install browser-use native Hermes tool
# Idempotent: safe to run multiple times.
# Usage: bash install.sh [HERMES_AGENT_DIR]
#   HERMES_AGENT_DIR defaults to ~/.hermes/hermes-agent

set -euo pipefail

HERMES_DIR="${1:-$HOME/.hermes/hermes-agent}"
TOOLS_DIR="$HERMES_DIR/tools"
TOOL_FILE="browser_use_tool.py"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Hermes browser-use tool installer ==="
echo "Hermes agent dir: $HERMES_DIR"
echo ""

# ── 1. Verify Hermes agent directory ──────────────────────────────────────────

if [[ ! -d "$HERMES_DIR" ]]; then
    echo "ERROR: Hermes agent directory not found: $HERMES_DIR"
    echo "Clone it first: git clone https://github.com/NousResearch/hermes-agent.git $HERMES_DIR"
    exit 1
fi

if [[ ! -f "$HERMES_DIR/run_agent.py" ]]; then
    echo "ERROR: $HERMES_DIR doesn't look like a Hermes agent checkout (no run_agent.py)"
    exit 1
fi

# ── 2. Install dependencies ───────────────────────────────────────────────────

echo "[1/4] Installing Python dependencies..."
cd "$HERMES_DIR"

# Detect package manager
if command -v uv &>/dev/null; then
    echo "  Using uv..."
    uv pip install browser-use playwright 2>&1 | tail -3
elif command -v pip3 &>/dev/null; then
    echo "  Using pip3..."
    pip3 install browser-use playwright 2>&1 | tail -3
else
    echo "ERROR: Neither uv nor pip3 found. Install one first."
    exit 1
fi

# ── 3. Install the tool ───────────────────────────────────────────────────────

echo "[2/4] Installing tool file..."
cp "$REPO_DIR/$TOOL_FILE" "$TOOLS_DIR/$TOOL_FILE"
echo "  Copied to $TOOLS_DIR/$TOOL_FILE"

# ── 4. Wire into _HERMES_CORE_TOOLS ───────────────────────────────────────────

echo "[3/4] Wiring into Hermes toolset..."

TOOLSETS_FILE="$HERMES_DIR/toolsets.py"

if ! grep -q '"browser_use"' "$TOOLSETS_FILE"; then
    # Add after the maxun entry in the web line
    if grep -q '"web_search", "web_extract", "crawl", "maxun"' "$TOOLSETS_FILE"; then
        sed -i 's/"web_search", "web_extract", "crawl", "maxun"/"web_search", "web_extract", "crawl", "maxun", "browser_use"/' "$TOOLSETS_FILE"
        echo "  Added browser_use to _HERMES_CORE_TOOLS"
    elif grep -q '"browser_use"' "$TOOLSETS_FILE"; then
        echo "  Already in _HERMES_CORE_TOOLS (no change)"
    else
        echo "  WARNING: Could not auto-add to _HERMES_CORE_TOOLS."
        echo "  Add 'browser_use' to the web tools line in $TOOLSETS_FILE manually."
    fi
else
    echo "  Already wired (no change)"
fi

# ── 5. Verify ─────────────────────────────────────────────────────────────────

echo "[4/4] Verifying installation..."
cd "$HERMES_DIR"

VERIFY=$("${HERMES_DIR}/.venv/bin/python3" -c "
import sys; sys.path.insert(0, '.')
from tools.registry import registry, discover_builtin_tools
registry._tools.clear()
discover_builtin_tools()
if 'browser_use' in registry.get_all_tool_names():
    print('OK')
else:
    print('FAIL')
" 2>&1 || echo "FAIL")

if [[ "$VERIFY" == *"OK"* ]]; then
    echo "  Tool registered successfully!"
else
    echo "  WARNING: Tool registration check failed."
    echo "  Run 'python3 -c \"from tools.browser_use_tool import check_requirements; print(check_requirements())\"'"
    echo "  to diagnose. The tool should still work after Hermes restart."
fi

echo ""
echo "=== Installation complete ==="
echo ""
echo "Usage from Hermes:"
echo "  browser_use(action='run', task='Go to example.com and get the page title')"
echo ""
echo "Provider auto-detection from env vars:"
echo "  DEEPSEEK_API_KEY  → DeepSeek v4-pro"
echo "  OPENAI_API_KEY    → GPT-4o"
echo "  ANTHROPIC_API_KEY → Claude"
echo "  GOOGLE_API_KEY    → Gemini"
echo "  BROWSER_USE_API_KEY → BrowserUse optimized model"
echo ""
echo "Restart Hermes for the tool to appear in the agent's schema."

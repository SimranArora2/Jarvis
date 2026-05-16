#!/bin/bash
# ═══════════════════════════════════════════════════════════════
#  JARVIS Setup Script — MacBook Air M4 / macOS Tahoe
# ═══════════════════════════════════════════════════════════════
set -e

echo ""
echo "╔══════════════════════════════════════════════════════╗"
echo "║        JARVIS — macOS Voice Assistant Setup          ║"
echo "║        MacBook Air M4 · macOS Tahoe                  ║"
echo "╚══════════════════════════════════════════════════════╝"
echo ""

# ── 1. Homebrew ────────────────────────────────────────────────
if ! command -v brew &>/dev/null; then
    echo "▶ Installing Homebrew…"
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
else
    echo "✔ Homebrew already installed"
fi

# ── 2. Optional system tools ───────────────────────────────────
echo "▶ Installing optional system tools…"
brew install brightness 2>/dev/null || echo "  (brightness — optional, skip if brew fails)"

# ── 3. Python virtual environment ─────────────────────────────
VENV_DIR="$HOME/.jarvis_venv"
echo "▶ Creating virtual environment at $VENV_DIR…"
python3 -m venv "$VENV_DIR"
source "$VENV_DIR/bin/activate"

# ── 4. Python packages ────────────────────────────────────────
echo "▶ Installing Python packages…"
pip install --upgrade pip
pip install -r requirements.txt

# ── 5. Empty memory file ──────────────────────────────────────
[ -f memory.json ] || echo "{}" > memory.json

# ── 6. Microphone permission reminder ─────────────────────────
echo ""
echo "╔══════════════════════════════════════════════════════╗"
echo "║  ⚠  IMPORTANT: Permissions needed                   ║"
echo "╠══════════════════════════════════════════════════════╣"
echo "║  System Settings → Privacy & Security:               ║"
echo "║    • Microphone  → enable Terminal / iTerm           ║"
echo "║    • Accessibility → enable Terminal (for lock/sleep)║"
echo "╚══════════════════════════════════════════════════════╝"
echo ""

# ── 7. Desktop launcher ───────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LAUNCHER="$HOME/Desktop/start_jarvis.sh"
cat > "$LAUNCHER" << EOF
#!/bin/bash
source "$VENV_DIR/bin/activate"
cd "$SCRIPT_DIR"
python assistant.py
EOF
chmod +x "$LAUNCHER"

echo "╔══════════════════════════════════════════════════════╗"
echo "║  ✔ Setup complete!                                   ║"
echo "╠══════════════════════════════════════════════════════╣"
echo "║  To start JARVIS:                                    ║"
echo "║    source ~/.jarvis_venv/bin/activate               ║"
echo "║    python assistant.py                              ║"
echo "║                                                      ║"
echo "║  Or double-click start_jarvis.sh on your Desktop     ║"
echo "╚══════════════════════════════════════════════════════╝"
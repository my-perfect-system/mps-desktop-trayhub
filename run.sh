#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Ensure PyQt6 is installed
if ! python3 -c "import PyQt6" 2>/dev/null; then
    echo "Installing PyQt6..."
    pip install -r requirements.txt
fi

# Run in dev mode (uses local user_plugins/)
exec python3 main.py "$@"

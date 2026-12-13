#!/bin/bash
# TCM V3 launcher — activates venv and starts the app.

cd "$(dirname "$(realpath "$0")")" || exit 1

if [ ! -d ".venv" ]; then
    echo "❌ Virtual environment not found. Run: python3 -m venv .venv"
    read -rp "Press Enter to close..."
    exit 1
fi

source .venv/bin/activate

# Silence Qt Wayland warnings on this machine
export QT_QPA_PLATFORM=xcb

python main.py "$@"

# Keep the terminal open if the app crashed
if [ $? -ne 0 ]; then
    echo ""
    echo "⚠️  App exited with an error. Press Enter to close."
    read -r
fi

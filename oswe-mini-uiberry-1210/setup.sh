#!/usr/bin/env bash
set -euo pipefail

python -m venv .venv
.venv/Scripts/pip install --upgrade pip
.venv/Scripts/pip install -r requirements.txt

echo "Setup complete. Activate with: . .venv/Scripts/activate (PowerShell use: .venv\Scripts\Activate.ps1)"

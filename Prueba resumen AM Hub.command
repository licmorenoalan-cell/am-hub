#!/bin/zsh
cd /Users/alanmoreno/Documents/Codex/2026-11-03/task-2/amhub-tracking-mail || exit 1
PYTHONPYCACHEPREFIX=/tmp/amhub-mail-pycache /Users/alanmoreno/Desktop/am-hub/.venv/bin/python scripts/send_approved_digest_trial.py
printf '\nPresioná Enter para cerrar.\n'
read -r

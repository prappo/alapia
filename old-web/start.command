#!/bin/zsh
cd "$(dirname "$0")"
curl -s -m 2 localhost:11434/api/version >/dev/null || { echo "Starting Ollama…"; open -ga Ollama; for i in {1..20}; do curl -s -m 1 localhost:11434/api/version >/dev/null && break; sleep 1; done; }
exec ../.venv/bin/python -W ignore app.py

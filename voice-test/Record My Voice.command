#!/bin/zsh
cd "$(dirname "$0")/.." && .venv/bin/python -W ignore voice-test/record.py 2>/dev/null

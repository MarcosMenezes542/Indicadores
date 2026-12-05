#!/usr/bin/env bash
# Inicia o Sistema de Frotas no Linux
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
fi
exec .venv/bin/python app.py

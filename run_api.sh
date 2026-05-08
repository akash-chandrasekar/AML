#!/usr/bin/env bash
# ─────────────────────────────────────────────────
# run_api.sh — Start the AML Investigator FastAPI server
# Usage: bash run_api.sh
# ─────────────────────────────────────────────────
set -e

HOST=${API_HOST:-0.0.0.0}
PORT=${API_PORT:-8000}
RELOAD=${API_RELOAD:-true}

echo ""
echo "  ┌──────────────────────────────────────────────┐"
echo "  │  AML Investigator API                        │"
echo "  │  http://${HOST}:${PORT}/docs                 │"
echo "  └──────────────────────────────────────────────┘"
echo ""

if [ "$RELOAD" = "true" ]; then
  uvicorn api.main:app --host "$HOST" --port "$PORT" --reload
else
  uvicorn api.main:app --host "$HOST" --port "$PORT" --workers 2
fi

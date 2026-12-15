#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export PYTHONPATH="${ROOT_DIR}/src${PYTHONPATH:+:${PYTHONPATH}}"

if [ -z "${NO_COLOR:-}" ]; then
  GREEN='\033[1;32m'
  RED='\033[1;31m'
  RESET='\033[0m'
else
  GREEN=''
  RED=''
  RESET=''
fi

if python3 -m py_compile src/reta_palette/*.py; then
  printf "%bPASS%b  Python syntax check\n" "$GREEN" "$RESET"
else
  printf "%bFAIL%b  Python syntax check\n" "$RED" "$RESET"
  exit 1
fi

python3 tests/runner.py
#!/bin/bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT"
if [[ -n "${YUKI_PYTHON:-}" ]]; then PY="$YUKI_PYTHON"
elif [[ -x "$ROOT/.venv/bin/python" ]]; then PY="$ROOT/.venv/bin/python"
elif [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then PY="$VIRTUAL_ENV/bin/python"
else echo "Attiva l'ambiente Python di Yuki prima dell'avvio."; exit 1
fi
# tinyasr is resolved through PATH, even when choosing an interpreter by path.
export PATH="$(dirname "$PY"):$PATH"
exec "$PY" "$ROOT/yuki_voice.py" "$@"

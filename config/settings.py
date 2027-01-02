"""Default pubblici; modifica tramite variabili d'ambiente, mai includere segreti nel codice."""
import os
from pathlib import Path
API_BASE = os.environ.get("YUKI_API_BASE", "http://localhost:1235/v1").rstrip("/")
API_URL = API_BASE + "/chat/completions"
MODELS_URL = API_BASE + "/models"
MODEL = os.environ.get("YUKI_MODEL", "qwen3.5-9b")
KOKORO_PYTHON = Path(os.environ.get("YUKI_KOKORO_PYTHON", str(Path.home() / "KokoroTest/.venv/bin/python"))).expanduser()

def games_review_path():
    """Optional review SQLite path; evaluated when the games tool is created."""
    value = os.environ.get("YUKI_GAMES_REVIEW_DB", "").strip()
    return Path(value).expanduser() if value else None

def tool_calling_enabled():
    """Local native tool mode; opt out to restore the previous streaming/router."""
    return os.environ.get("YUKI_TOOL_CALLING", "1").strip().lower() not in ("0","false","no","off")

from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text(encoding="ascii").strip()
DATA = ROOT / "data"
MEMORY = DATA / "memory"
GAMES = DATA / "games"
INVENTORY = DATA / "inventory"

"""Local smoke test: upload a WAV to running Yukikoe, without creating any chat turn."""
import argparse
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

# Same limit as the endpoint; script can be run directly from the project root.
MAX_BYTES = 1920044


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        if not 1 <= args.port <= 65535 or not args.wav.is_file():
            raise ValueError("Porta o file non valido.")
        with args.wav.open("rb") as f:
            data = f.read(MAX_BYTES+1)
        if not 44 <= len(data) <= MAX_BYTES:
            raise ValueError("Dimensione WAV non valida.")
        with opener.open(base+"/api/bootstrap", timeout=10) as r:
            token = json.load(r)["token"]
        req = urllib.request.Request(base+"/api/transcribe", data=data, method="POST",
            headers={"Content-Type": "audio/wav", "Origin": base, "X-Yuki-Token": token})
        print("Trascrizione offline tramite Yukikoe (nessuna conversazione creata).", flush=True)
        started = time.monotonic()
        with opener.open(req, timeout=110) as r:
            result = json.load(r)
        if not isinstance(result.get("text"), str) or result.get("engine") != "tinyasr":
            raise ValueError("Risposta trascrizione non valida.")
        print("Testo:", result["text"] or "(nessun parlato riconosciuto)")
        print("Durata audio:", result["duration_ms"], "ms")
        print("Tempo server:", result["elapsed_ms"], "ms")
        print("Tempo totale HTTP:", round((time.monotonic()-started)*1000, 3), "ms")
        print("COLLAUDO API OK — verificare manualmente il testo.")
        return 0
    except urllib.error.HTTPError as e:
        print("HTTP", e.code)
        try:
            print(json.loads(e.read(4096)).get("error",""))
        except (ValueError,TypeError,AttributeError):
            pass
    except (OSError,ValueError,KeyError,TypeError) as e:
        print("ERRORE:", e)
    return 1


if __name__ == "__main__":
    sys.exit(main())

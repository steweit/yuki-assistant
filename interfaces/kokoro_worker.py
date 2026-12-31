import os
os.environ['HF_HUB_OFFLINE'] = '1'
import warnings
warnings.filterwarnings("ignore", message=r"dropout option adds dropout after all but last recurrent layer.*", category=UserWarning, module=r"torch\.nn\.modules\.rnn")
warnings.filterwarnings("ignore", message=r"`torch\.nn\.utils\.weight_norm` is deprecated.*", category=FutureWarning, module=r"torch\.nn\.utils\.weight_norm")
import sys
import time
import json
from contextlib import redirect_stdout


def main():
    # Keep stdout exclusively for the JSON protocol. Diagnostics remain visible.
    protocol = sys.stdout

    def send(data):
        print(json.dumps(data, ensure_ascii=False), file=protocol, flush=True)

    try:
        start = time.perf_counter()
        with redirect_stdout(sys.stderr):
            import numpy as np
            import soundfile as sf
            from kokoro import KPipeline
            pipeline = KPipeline(lang_code="i", device="cpu",
                                 repo_id="hexgrad/Kokoro-82M")
            # Warm the voice and inference once; no audio is played.
            for _ in pipeline("Ciao.", voice="if_sara", speed=1.0):
                pass
        send({"ok": True, "event": "ready", "startup_s": time.perf_counter()-start})
    except Exception as exc:
        send({"ok": False, "error": str(exc)})
        return 1

    for line in sys.stdin:
        try:
            request = json.loads(line)
            start = time.perf_counter()
            with redirect_stdout(sys.stderr):
                chunks = [r.audio.detach().cpu().numpy()
                          for r in pipeline(request["text"], voice="if_sara", speed=1.0)
                          if r.audio is not None]
                if not chunks:
                    raise RuntimeError("Kokoro non ha generato audio.")
                audio = np.concatenate(chunks)
                sf.write(request["output"], audio, 24000)
            send({"ok": True, "event": "audio",
                  "generation_s": time.perf_counter()-start,
                  "audio_s": len(audio)/24000})
        except Exception as exc:
            send({"ok": False, "error": str(exc)})
    return 0


if __name__ == "__main__":
    sys.exit(main())

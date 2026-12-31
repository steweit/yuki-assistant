"""Bounded browser WAV input; offline TinyASR, no archive or inference integration."""
import struct
import subprocess
import tempfile
import time
from pathlib import Path

SAMPLE_RATE = 16000
MIN_FRAMES = SAMPLE_RATE * 3 // 10
MAX_FRAMES = SAMPLE_RATE * 60
MAX_WAV_BYTES = 44 + MAX_FRAMES * 2
UPLOAD_TIMEOUT = 15
ASR_TIMEOUT = 90
MAX_TEXT = 12000
# Canonical header emitted by the browser recorder. Reject metadata, extra chunks,
# alternate encodings, mismatched RIFF sizes and trailing data before touching disk.
HEADER = struct.Struct("<4sI4s4sIHHIIHH4sI")


class AudioError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def validate_wav(wav):
    """Return duration in milliseconds; only canonical mono signed PCM16 WAV."""
    if not isinstance(wav, bytes) or len(wav) < 44 or len(wav) > MAX_WAV_BYTES:
        raise AudioError(400, "Audio non valido o troppo grande (massimo 60 secondi).")
    (riff, riff_size, wave, fmt, fmt_size, encoding, channels, rate,
     byte_rate, align, bits, data, data_size) = HEADER.unpack_from(wav)
    if (riff, wave, fmt, fmt_size, encoding, channels, rate, byte_rate, align, bits, data) != (
            b"RIFF", b"WAVE", b"fmt ", 16, 1, 1, SAMPLE_RATE, SAMPLE_RATE*2, 2, 16, b"data"):
        raise AudioError(400, "Serve un WAV PCM mono 16 kHz, 16 bit, senza metadati.")
    if riff_size != len(wav)-8 or data_size != len(wav)-44 or data_size % 2:
        raise AudioError(400, "Dimensioni WAV incoerenti.")
    frames = data_size // 2
    if not MIN_FRAMES <= frames <= MAX_FRAMES:
        raise AudioError(400, "Durata audio non valida: da 0,3 a 60 secondi.")
    return round(frames * 1000 / SAMPLE_RATE, 3)


def transcribe(wav, audio_root):
    """One bounded ASR call. Caller owns the existing shared execution gate."""
    duration_ms = validate_wav(wav)
    root = Path(audio_root)
    if root.is_symlink() or not root.is_dir():
        raise AudioError(503, "Area audio temporanea non disponibile.")
    started = time.monotonic()
    try:
        # Same private area and cleanup convention as the existing terminal.
        # Startup removes abandoned record-* directories after archive ownership.
        with tempfile.TemporaryDirectory(prefix="record-web-", dir=root) as tmp:
            path = Path(tmp) / "input.wav"
            with path.open("xb") as f:
                # The containing directory is private; set file permissions too.
                path.chmod(0o600)
                f.write(wav)
            result = subprocess.run(
                ["tinyasr", "transcribe", "--model", "en-es-it-pt",
                 "--language", "it", "--offline", str(path)],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, timeout=ASR_TIMEOUT, check=True,
                encoding="utf-8", errors="strict",
            )
            text = result.stdout.strip()
            if len(text) > MAX_TEXT or "\x00" in text:
                raise AudioError(502, "Risposta TinyASR non valida o troppo lunga.")
    except FileNotFoundError:
        raise AudioError(503, "TinyASR non disponibile nell'ambiente Yukikoe.") from None
    except subprocess.TimeoutExpired:
        raise AudioError(504, "Tempo massimo di trascrizione superato (90 s).") from None
    except (subprocess.CalledProcessError, UnicodeError):
        raise AudioError(502, "Trascrizione TinyASR non riuscita.") from None
    except OSError:
        raise AudioError(503, "Trascrizione locale non disponibile.") from None
    return {"text": text, "duration_ms": duration_ms,
            "elapsed_ms": round((time.monotonic()-started)*1000, 3),
            "language": "it", "engine": "tinyasr"}

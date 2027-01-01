# Yukikoe installation and requirements

## Current support

The tested environment is Apple Silicon macOS, Python 3.12, an independently
running local Bionic-compatible API, TinyASR and a separate Kokoro Python
environment. The interface is currently mainly Italian. The repository does
not include an inference server, a language model, private inventories or
downloaded speech assets.

The current bootstrap script `scripts/install_macos.sh` is a **restore tool**:
it needs a previously captured private inventory. A zero-to-running fresh
installation has not yet been validated independently. Do not run that script
on a new machine expecting it to discover every dependency automatically.

The public name is Yukikoe; the assistant is called Yuki. The command names,
`YUKI_*` settings, LAN credentials and private data paths remain unchanged
for compatibility with earlier releases. Version 0.7.4 adds optional image
and document dependencies and migrates memory schema 1 → 2 → 3 at first
archive startup. Stop Yukikoe and take a verified private data backup before
upgrading. Do not open the migrated database with the 0.7.3 code.
Version 0.7.5 adds browser dictation using the existing TinyASR dependency;
no new database migration or Python packages are needed from 0.7.4.

## Manual preparation (reference workflow)

1. Install Python 3.12 and espeak-ng on macOS, for example via Homebrew.
2. Start a compatible inference server. The defaults are
   `http://localhost:1235/v1` and model ID `qwen3.5-9b`. Select a model
   separately in your inference application.
3. Create a virtual environment for Yukikoe and install the audio dependencies.
   The reference installation uses TinyASR 0.2.0 and sounddevice 0.5.6:
   ```bash
   python3.12 -m venv .venv
   source .venv/bin/activate
   python -m pip install "tinyasr==0.2.0" "sounddevice==0.5.6"
   python -m pip check
   ```
   Confirm TinyASR can transcribe a recording and macOS has granted microphone
   access to the terminal.
4. Prepare a separate Kokoro environment. The reference environment is
   `~/KokoroTest/.venv`; do not overwrite an existing one. You can instead
   set `YUKI_KOKORO_PYTHON` to your own environment's Python executable.
   The Kokoro worker uses Kokoro, NumPy, SoundFile, Misaki with English and
   Japanese support, and optionally CMUdict. The tested configuration uses
   Misaki 0.9.4 and Torch 2.15.0 (Torch 2.16 removed an API needed by the
   tested dependency stack). Resolve package compatibility before proceeding.
   `python -m unidic download` in the Kokoro environment prepares the Japanese
   dictionary. Run its Python with `interfaces/kokoro_worker.py --prepare`
   from this repository to download and validate available voices. Preparation
   requires network access. Runtime uses the downloaded cache.
5. From the repository, with the Yukikoe environment active:
   ```bash
   python yuki_tools.py verify
   python -m unittest discover -s tests -v
   python yuki_voice.py
   ```
   Open Chat at http://127.0.0.1:8766 and Control Center at
   http://127.0.0.1:8765. The terminal accepts text or voice.

## Attachments and native OCR (0.7.4)

With the Yukikoe virtual environment active, not the Kokoro environment:

```bash
python -m pip install "Pillow>=12,<14" -r docs/requirements_documents.txt
python -m pip check
```

Pillow enables validated images; pypdf, python-docx and openpyxl enable
PDF, DOCX and XLSX. For full document regression tests, install
`docs/requirements_documents_test.txt` as a requirements file (adds reportlab
for synthetic PDFs). Text-only chat does not require these optional packages.
The multimodal inference server must support image_url and run on loopback.

For Apple Vision OCR on a Mac with Swift/Xcode Command Line Tools installed,
compile the optional helper from the repository root:

```bash
swiftc -O scripts/apple_vision_ocr.swift -o scripts/apple_vision_ocr -framework Vision -framework CoreGraphics -framework ImageIO
YUKI_NATIVE_OCR_TEST=1 python -m unittest tests.test_ocr.NativeOCR -v
```

The executable is local, ignored by Git and excluded from source backups.
Rebuild it after restoration or source changes. Without it, normal image
inference and native document text extraction remain available. OCR uses
Apple Vision, not Tesseract or a second model. The native test requires
Pillow and reportlab. See the [Italian release notes](../Leggimi%200.7.4.txt).

After updating and checking dependencies, refresh the private environment
inventory with `python yuki_tools.py inventory` while Yukikoe is stopped.
Never publish the inventory.

## Browser microphone (0.7.5)

Use a recent browser with AudioWorklet and getUserMedia. Open the Chat on
localhost/loopback or via LAN HTTPS with a certificate trusted by the
client. Grant microphone permission to the browser on that device.
No browser extension, Node runtime or extra speech model is required.
TinyASR is called on the Mac with the existing offline Italian setting.
Record, select Trascrivi, review the draft, then send explicitly.
For a permission error, check browser and OS permissions and certificate
trust; do not bypass TLS warnings. Click Annulla to discard a recording.
The OCR shortcut prepares a command; it still needs an attachment and Send.

Optional JS tests, with Node.js 22+ already available:

```bash
node --test tests/test_chat_ui.js tests/test_audio_dsp.mjs tests/test_audio_recorder.mjs
```

See [0.7.5 release notes](../Leggimi%200.7.5.txt).

## Configuration

| Environment variable | Purpose |
| --- | --- |
| `YUKI_API_BASE` | Compatible inference API base URL |
| `YUKI_MODEL` | Model ID |
| `YUKI_KOKORO_PYTHON` | Kokoro environment Python path |
| `TAVILY_API_KEY` | Optional external search credential |

Use the terminal's environment or an external secret store rather than writing
credentials into source files. See `python yuki_voice.py --help` for current
flags. Web automation and online city lookup are explicit opt-in features;
explicit web requests may still use the configured provider.

For LAN setup, first read [SECURITY.md](../SECURITY.md) and the existing Italian
instructions. Open ports only on the trusted local network, never public
Internet.

For backup and migration, see [Ripristino.txt](Ripristino.txt) and the
version-specific `Leggimi` files in the repository root.

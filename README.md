# Yukikoe Personal Assistant

**A local-first personal AI assistant for macOS.** Voice, chat, persistent memory,
deterministic tools and system monitoring — with a replaceable inference backend.

**Status:** experimental, in active development · version **0.7.6**.

Formerly published as Yuki Assistant. Yukikoe is the project name; Yuki remains
the assistant's conversational name and the internal technical prefix. Existing
`yuki_*.py` commands, `YUKI_*` environment variables, API identifiers, credentials
and database paths remain compatible.
The current interface and command language are primarily Italian.

## Overview

Yukikoe connects a local language model with tools that can answer from real data
rather than guessing. The inference server, assistant, interfaces and personal
data are kept separate so that the model can be replaced without migrating the
user's memory or collection.

- **Yukikoe Chat:** streaming text, optional speech, three response profiles,
  configurable reasoning, archived and temporary conversations. Search saved messages
  across the archive or within a chat, jump to matches, and delete closed
  unprotected conversations after explicit confirmation.
- **Chat attachments:** one PNG/JPEG/WebP image or PDF, DOCX, XLSX, CSV,
  TXT, Markdown or JSON document per turn. File chooser, drag and drop,
  pasted screenshots, archived previews and downloads. Local multimodal
  inference for images, bounded local document extraction, optional native
  Apple Vision OCR (including selected scanned PDF pages). Use `/ocr ja`
  for direct Japanese transcription without inference. The OCR shortcut
  prepares the command with Japanese selected by default.
- **Browser dictation:** explicit microphone recording (up to 60 s), local
  TinyASR transcription, editable draft before sending, cancellation and
  microphone release. No always-on listening; requires a secure browser
  context (loopback or trusted LAN HTTPS). Current ASR language: Italian.
- **Voice console:** offline speech recognition with TinyASR; Kokoro speech
  synthesis for Italian, English and Japanese; interruptible responses.
- **Memory:** SQLite plus original text transcripts, personal facts and decisions.
- **Tools:** calculator, time zones, read-only SQLite game catalogue, optional web search.
- **Control Center:** system and inference telemetry, settings, module status,
  roadmap and command reference. Live token rates and timings also work in
  temporary conversations, without capturing their text or adding history.
- **LAN access:** optional HTTPS on a selected private IPv4 interface. Local
  access is the default.

## Architecture

```text
Voice console / Web chat
          |
    Sessions and routing
      /          \
Local tools    Inference API (Bionic / compatible server)
      \          /
    Text and optional Kokoro audio

Control Center  <--  runtime metrics
Private data    <--  SQLite + original TXT transcripts
```

| Directory | Responsibility |
| --- | --- |
| `app/` | Shared sessions, memory, networking, metrics and speech routing |
| `agents/` | Calculator, time, web and games tools |
| `interfaces/` | Console, chat, dashboard, TTS worker and local web assets |
| `config/` | Public configuration defaults |
| `database/` | Versioned SQL schemas |
| `scripts/` | Installation, migration, maintenance and command-line tools |
| `tests/` | Automated regression tests using synthetic data |
| `data/` | Private runtime files; deliberately excluded from Git |

## Getting started

The target platform is Apple Silicon macOS with Python 3.12. The reference
installation uses an independently running Bionic server with a compatible
local chat-completions API. A model, audio dependencies and model caches must be
installed separately. They are **not** bundled with this repository.

Existing 0.7.5 users: stop Yukikoe before updating and keep a verified private
backup. The 0.7.6 release uses the same memory schema and dependencies.
Users upgrading directly from 0.7.3 must first account for the 0.7.4 migration
from schema 1 to 3. See [0.7.6 release notes](Leggimi%200.7.6.txt),
[0.7.4 migration notes](Leggimi%200.7.4.txt) and [installation and requirements](docs/INSTALL.md). The existing installer
recreates a previously captured environment; a fully automated clean install
for new users is still planned.

After preparing the environments and inference server:

```bash
source .venv/bin/activate
python yuki_voice.py
```

- Chat: http://127.0.0.1:8766
- Control Center: http://127.0.0.1:8765
- Terminal: voice or text input
- Games CLI: `python yuki_games.py --help`. Optional read-only review metadata: `YUKI_GAMES_REVIEW_DB`; see [GMA-I01](docs/GMA_I01_Integrazione.md).

LAN access is opt-in via `python yuki_voice.py --lan`. Read the security notes
before enabling it. An empty installation has no personal games or conversations.
See the included Italian documentation for importing your own data.

## Testing

```bash
python -m unittest discover -s tests -v
# Optional, with Node.js 22+ installed:
node --test tests/test_chat_ui.js tests/test_audio_dsp.mjs tests/test_audio_recorder.mjs
```

Automated regression tests use simulated inference/audio; they do not benchmark
real models or certify security. Physical audio and macOS sensor checks require
a separate local test. See the [CI workflow](.github/workflows/tests.yml)
for the automated regression run.

## Privacy and security

Yukikoe is intended for a trusted single-user machine and trusted private LAN,
**not Internet-facing deployment**. Local access is unauthenticated by design.
LAN chat and Control Center have different authentication policies. Do not
forward ports or expose the inference API.

Temporary conversations provide numeric telemetry in process memory only.
The monitor keeps the active and latest numeric results, the last measured
inference and aggregate token counts until restart, not a temporary request
log. Temporary request metrics are excluded from the diagnostic export.
The normal temporary context and optional read-only memory access are unchanged.

Personal archives, games, audio, inventories, credentials and model files stay
outside version control. Optional web search and online geocoding send queries
to external services; a remote inference API can receive conversation context.
Attachment inference is restricted to a loopback endpoint. Archived images
are normalized and documents are retained as original bytes in SQLite;
temporary attachments are not archived by Yukikoe. OCR and extractors may
be inaccurate or incomplete. Browser audio is uploaded only to Yukikoe,
processed in a private temporary file and not archived; review the transcript
before explicitly sending it. Local-first does not imply encryption at rest
or zero network traffic.
See [security policy and limitations](SECURITY.md).

Screenshots captured before the rename may still show the previous Yuki label.

## Roadmap and documentation

- [Roadmap](ROADMAP.md)
- [Italian README](docs/README.it.md)
- [Architecture notes (Italian)](docs/Architettura.txt)
- [Recovery and setup notes (Italian)](docs/Ripristino.txt)
- [Changelog](CHANGELOG.md)

## License

The project's original source code is available under the [MIT License](LICENSE).
External engines, models, voices and dependencies retain their own licenses.
See also the [browser audio module license](docs/LICENSE_browser_audio.txt).
No personal databases, pretrained model weights or third-party recordings are
distributed with this project.


## Screenshots

### Control Center
![Yuki Control Center](docs/screenshots/controlcenter.png)

### Yuki Chat
![Yuki Chat](docs/screenshots/chat.png)

### Multilingual voice settings
![Voice settings](docs/screenshots/voce.png)

Native Tool Calling P0 (read-only): see [local tool architecture and validation](docs/Tool_Calling_P0.md). Set `YUKI_TOOL_CALLING=0` to restore legacy routing.

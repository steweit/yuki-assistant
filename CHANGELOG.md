# Yukikoe changelog

## 0.7.6 — 2027-01-02

- Shared native local tool registry and structured read-only catalogue query.
- Python text/TTS results without a second model call; legacy switch available.
- Explicit catalogue write requests are refused before inference in native mode.
- See docs/Tool_Calling_P0.md for trade-offs and limitations.

- Optional read-only GMA v2 review adapter with verified import identity,
  provenance, approved metadata, conservative filters and explicit fallback.
- Title punctuation, chapter-number equivalence and cautious suggestions;
  stable possession commands and spoken edition/platform summaries.
- Partial publication dates retain their original precision; no DB writes.
- Italian speech no longer switches to English for individual terms; Japanese
  script and explicit language tags remain supported.
- Original general inference prompt restored. Explicit games commands bypass
  inference; other requests are not guaranteed catalogue lookup.
- No database migrations or new dependencies. Japanese engine is next;
  standalone metadata enrichment, browsing and weather remain future work.

## 0.7.5 — 2027-01-01

- Explicit browser microphone recording via AudioWorklet; local mono PCM16
  16 kHz WAV, 0.3–60 seconds, cancellation and automatic microphone release.
- Authenticated, bounded Chat transcription endpoint using existing offline
  TinyASR (Italian). No automatic inference, audio archive or message send.
- Editable transcript appended to the draft; automatic transcription at
  the 60-second limit. Navigation or hidden page cancels active recording.
- Quick OCR command with Japanese default and Auto/IT/EN language choices.
- Automated API, audio DSP, recorder and browser-client regression tests;
  unchanged database schema, Python runtime dependencies and CLI.
- Trusted LAN HTTPS or loopback required for browser microphone access.
  Weather, Japanese study engine and mobile clients remain planned.

## 0.7.4 — 2026-12-31

- Local image attachments (PNG, JPEG, WebP) with normalization, metadata
  removal and multimodal inference on a loopback API.
- Bounded local extraction of PDF, DOCX, XLSX, CSV, TXT, Markdown and JSON.
  Encrypted PDFs are rejected; legacy Office formats are not supported.
- Chat file picker, drag and drop, clipboard screenshots, attachment
  preview and explicit archived retrieval/download.
- Optional Apple Vision OCR on macOS, with direct /ocr, /ocr ja, /ocr it
  and /ocr en; limited scanned PDF recognition, no new resident model.
- Memory schema 1 → 2 → 3; transactional attachment storage and migration,
  original document bytes and normalized image bytes, integrity checks,
  backup and deletion support. Temporary attachments are not archived.
- Optional Pillow and document libraries; native helper built locally.
  Browser microphone, weather and Japanese study tools remain planned.

## 0.7.3 — 2026-12-31

- Search archived message contents globally or within a conversation, with
  pagination and navigation to older matching messages.
- Search temporary messages locally in the browser.
- Rename and delete conversations from the sidebar; delete from the header.
- Require explicit confirmation and protect open, important and memory-linked
  sessions; verify TXT consistency before deletion.
- No database migrations or new dependencies.

## 0.7.2 — 2026-12-31

- Public identity renamed to Yukikoe; Yuki remains the assistant's name and
  existing technical interfaces and data paths remain compatible.
- Control Center tracks numeric token rates, timings and session totals
  in RAM even in temporary mode; no temporary text, history or request
  metrics in diagnostic exports.
- Updated in-app wiki, roadmap and documentation. No database migration or
  new runtime dependencies.

## 0.7.1 — 2026-12-31

- Multilingual Kokoro TTS with selectable Italian, English and Japanese voices.
- Language-aware speech segmentation and spoken summaries of long catalogues.
- Interrupt console responses with Ctrl+C; stop audio independently in Chat.
- Improved Control Center reconnection behavior.
- Deterministic SQLite platform inventory queries and fallback protection.
- Updated speech installation notes; 80 automated regression tests.

## 0.7.0 — 2026-12-31

- Read-only conversational access to the games catalogue: search, counts,
  filters and pagination.
- Chat and console integration, dashboard and command reference.
- 72 automated regression tests.

## 0.6.5 — 2026-12-31

- Reorganized standalone scripts into a modular project.
- Separated private databases, original transcripts, inventory and assets.
- Added migration and restoration tools and an environment inventory workflow.
- Retained chat, local voice, memory, tools and Control Center.

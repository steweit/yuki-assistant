# Yukikoe roadmap

The project evolves around reliability and local ownership of personal data.
Milestones are proposals, not delivery dates.

## Implemented

- [x] Modular Python sources and private data separated from Git
- [x] Voice input, streaming output and multilingual Kokoro speech
- [x] Web chat, temporary and archived sessions, reasoning profiles
- [x] Local SQLite and original TXT conversation archives
- [x] Personal memory and decision records with explicit confirmation
- [x] Read-only conversational games catalogue
- [x] Calculator and time-zone tools
- [x] Control Center, in-app wiki, runtime telemetry
- [x] Yukikoe public identity and temporary-session numeric telemetry (0.7.2)
- [x] Archived message search and guarded conversation deletion in Chat (0.7.3)
- [x] Chat attachments, local document extraction and optional Apple Vision OCR (0.7.4)
- [x] Browser microphone, on-demand TinyASR transcription and OCR shortcut (0.7.5)
- [x] Optional LAN HTTPS and local-only default
- [x] Regression tests, migrations and backup/recovery scripts

- [x] Optional reviewed game metadata and improved title/voice routing (0.7.6)

## Near term

- [ ] **Reliable retrieval:** broader natural-language routing, explicit
  uncertainty, sources and verification; avoid inventing personal data.
- [ ] **Web search:** reliable provider configuration, source attribution and
  failure handling; distinguish online evidence from model knowledge.
- [ ] **Memory UI:** browse, search, correct and remove saved facts, decisions
  and remaining session management; safe exports and imports.
- [ ] **Usage review:** use Yukikoe routinely, record missing capabilities,
  errors, performance and real needs before adding new features.
- [ ] **Next:** integrate existing offline Japanese lexical/morphological engine;
  optional dependencies loaded on demand. Weather deferred.
- [ ] **Games:** independent metadata agent repository, periodic verification,
  and progressive metadata completion; dedicated browser deferred.
- [ ] **0.8.0:** dedicated agents, starting with Japanese study: guided
  reading with word-level reveals, Tobira progress, review and exercises,
  pronunciation and kanji stroke order; separate from general chat.
- [x] Updated public screenshots for the Yukikoe identity.
- [ ] **Public installation:** clean bootstrap without a private inventory;
  reproducible dependency pins and instructions for compatible backends.
- [ ] Improve speech language routing, pronunciations and interruption handling.
- [ ] Document LAN security limitations, strengthen authentication and test
  recovery. Internet access is not supported by the current design.

## Longer term

- [ ] Import and curate previous conversations.
- [ ] Extend the Japanese study module with curated materials and longitudinal progress.
- [ ] Game catalogue editing and verified metadata enrichment.
- [ ] Mobile access: evaluate a PWA reusing the web interface; independent
  Android client prototype using a simulated API before integration. Keep
  inference and private data on the Mac; no public Internet exposure.
- [ ] Additional OS support.
- [ ] Optional backend management and provider abstraction.

## Current priorities — after 0.7.6

- [x] Shared native tool registry and deterministic read-only game answers (P0).
- [ ] Improve tool selection from real usage; no guarantee of perfect routing.
- [ ] P1: confirmed additions, duplicate check, personal play status, completion
  events and dates with precision; no assumption about historical completion.
- [ ] Japanese tutor / Engine, then economic, sports and personal activity modules
  (order after Japanese provisional).
- [ ] P2: shared Web Engine and asynchronous enrichment of new/missing game data;
  duration estimates (main / main+extras / completionist), provenance and IT summaries.
- [ ] Deferred indefinitely: dedicated game collection web UI and P3 advanced
  reviews, recommendations and analytics. SQLite inspection remains sufficient.

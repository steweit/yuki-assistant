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
- [x] Optional LAN HTTPS and local-only default
- [x] Regression tests, migrations and backup/recovery scripts

## Near term

- [ ] **Reliable retrieval:** broader natural-language routing, explicit
  uncertainty, sources and verification; avoid inventing personal data.
- [ ] **Web search:** reliable provider configuration, source attribution and
  failure handling; distinguish online evidence from model knowledge.
- [ ] **Memory UI:** browse, search, correct and remove saved facts, decisions
  and remaining session management; safe exports and imports.
- [ ] Web microphone input (0.7.4, planned).
- [ ] Web attachments (0.7.5, planned).
- [x] Updated public screenshots for the Yukikoe identity.
- [ ] **Public installation:** clean bootstrap without a private inventory;
  reproducible dependency pins and instructions for compatible backends.
- [ ] Improve speech language routing, pronunciations and interruption handling.
- [ ] Document LAN security limitations, strengthen authentication and test
  recovery. Internet access is not supported by the current design.

## Longer term

- [ ] Import and curate previous conversations.
- [ ] Japanese study module: vocabulary, readings, grammar and review progress.
- [ ] Game catalogue editing and verified metadata enrichment.
- [ ] Additional OS support and mobile-friendly clients.
- [ ] Optional backend management and provider abstraction.

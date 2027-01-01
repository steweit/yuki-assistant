# Yukikoe security policy

## Deployment scope

This is experimental single-user software, not a hardened public service.
Run it locally by default. Local loopback access is deliberately unauthenticated.
LAN mode binds an explicitly selected private IPv4 interface, uses TLS and
subnet checks, and can restrict clients with `--client`. Control Center uses a
random per-session password; Chat uses a locally configured password stored
as a salted PBKDF2 hash. The current Chat implementation does not enforce
strong password entropy or rate limiting. Use a unique long password, a trusted
network and certificate verification. Do not expose ports 8765, 8766 or the
model API to the public Internet, or put them behind a public proxy.

No guarantee of encryption at rest: SQLite, TXT, backups and local logs can
contain private information. Use operating-system account permissions, disk
encryption and carefully controlled backups. Temporary chats avoid the
normal transcript archive but do not constitute an anonymity guarantee.
The temporary conversation context is held in RAM; Chat can read existing
confirmed memories without saving new ones. The Control Center exposes numeric
telemetry (active/latest measurement, last inference and aggregate token
counts) in RAM, but no temporary transcript or request history. Temporary
request metrics are excluded from the diagnostic export. Current hardware
samples are still visible. These controls do not erase terminal scrollback,
browser content, operating-system caches or independent inference-server logs.

Authorized Chat clients can search archived contents and delete eligible
closed sessions after confirmation. Only grant access to trusted clients.
Deletion removes the active SQLite records and TXT copy, not external backups,
other clients’ displayed content, traces in caches, or forensic storage remnants.
After an archived deletion, conversation history in the Control Center is cleared
from RAM; aggregate counters remain.

Web search and geocoding are optional network services. Sending personal
information to them or configuring a remote inference URL changes the privacy
boundary. First-time model/voice preparation also involves downloads.

## Attachments and OCR

One attachment per Chat turn: images up to 4 MiB (8 MP, 4096 px per side;
normalized to at most 2048 px per side), documents up to 10 MiB.
Only loopback inference is allowed for attachments, without proxies or
redirects; tools including web search are bypassed. Extracted or recognized
text is untrusted data; model instructions are not a guarantee against
prompt injection. Do not rely on OCR for exact transcription.
Document extraction uses a bounded child process, not Office execution;
no macros, formula execution or external document connections. PDFs that
are encrypted are rejected. Native OCR is optional, local, limited to
four candidate scanned PDF pages per request and a 15-second helper timeout.
No hard macOS RAM cap is guaranteed.

Normalized image bytes and original document bytes in archived sessions
are stored in SQLite alongside attachment metadata and a SHA-256 digest.
TXT stores metadata rather than attachment bytes. Original documents
are not sanitized; downloaded documents must be treated as untrusted.
Images lose embedded metadata but their pixels can reveal personal data.
Retrieval requires the authorized Chat session and integrity verification;
attachments are included in private backups and deleted with eligible
sessions from the active archive. No forensic deletion is guaranteed.
Temporary attachment bytes and extracted text are not persisted by Yukikoe,
but browser, OS and inference-server caches or logs are outside its control.
The compiled OCR helper, databases, backups and private inventories must
never be committed.

## Browser microphone and transcription (0.7.5)

The browser requests permission only after a user action, using a secure
context (loopback or LAN HTTPS with a trusted certificate). AudioWorklet
captures in memory; no always-on listening. Stop/cancel and page visibility
changes release the microphone, including late permission responses.
The 60-second limit triggers transcription, never automatic message sending.

POST /api/transcribe uses the existing Chat Host, Origin, token, LAN
authentication and subnet restrictions. Canonical PCM16 mono WAV at 16 kHz
only, 0.3–60 seconds (maximum 1,920,044 bytes); upload timeout 15 seconds,
TinyASR timeout 90 seconds; shared gate prevents overlapping server work.
The command uses existing TinyASR with --offline, not an OS network sandbox.
A temporary WAV is written in a private directory (0700; file 0600) and
removed after the call, including handled errors; abandoned recording
directories are cleaned at startup. No forensic deletion guarantee.
Audio is not archived, and the transcript is not saved or sent to inference
until a user explicitly sends the edited draft. Cancelling an in-flight
upload/transcription discards the response locally; server ASR may finish
or time out before the gate is free. Browser/OS caches are not controlled.

## Reporting vulnerabilities

Never post exploitable details, secrets, database contents or personal
conversation screenshots in public issues. If private vulnerability reporting
is enabled, use the repository's **Security → Report a vulnerability** option.
Otherwise open a minimal issue requesting a private contact channel without
including technical details until one has been agreed.

## Publishing

Review the complete Git history, tags and branches, not just the working tree.
The publication audit script is a heuristic check, not an assurance of absence
of secrets. Review any findings privately. Rotate exposed credentials rather
than relying on deletion. Review pull requests, issues and Actions logs too.

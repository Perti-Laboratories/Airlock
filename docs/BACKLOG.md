# Roadmap

Implemented prototype: local chat, curated memory, source retrieval, document upload, calendar,
read-only Google ingestion, to-dos, contacts and bounded local agents. Optional connector exchange
publishes approved calendar/task projections and accepts generic availability. Connector 0.6.0 also
accepts automatic calendar/to-do mirrors from the recipient’s bound domain under the same type
ceilings, with source-owned edits, signed permissions and replay-safe replacement. The task board now supports source-confirmed category moves from either side. A separate company
knowledge service demonstrates reviewed contribution and retrieval using local synthetic data.

Calendar includes day/week/month views with stable source colors and local context windows.
Context is soft scheduling guidance, not busy time. Connector 0.7 adds independently opt-in
context projections, with titles optional and private details excluded. Outbound indicators show policy eligibility, not delivery receipts.

Setup-code enrollment now retrieves an encrypted, expiring Google registration and fresh connector
invitation without file transfer, leaving sharing paused. General settings include default-off
AC-only keep-awake without screen-lock changes. Local 0.11 / connector 0.9 harden enrollment
expiry and cancellation, patch dependency advisories, verify package hashes, pin the database image
and require the official HTTPS update origin (issue #21).

Local 0.12 adds evidence-backed local memory proposals and source embeddings, automatic Google
attendee contact routing, explicit task release/delivery status, and red External availability
(issue #23). Proposals need user review; existing explicit chat actions still route calendar, task
and contact changes. Company/connector restrictions and external allowlists are unchanged.

Local 0.13 adds safe basic Markdown, clarifies the company-search toggle, surfaces hidden/connected
task counts and applies local identity/semantic hygiene to every new contact intake (issue #25).

Next work:

- Dedicated contact ambiguity review and reversible merge UI; reconciliation of existing duplicates.

- Validate installation, sleep/offline recovery and sustained use on additional physical Macs.
- Signed/notarized distribution, dependency review and managed deployment guidance.
- Production company-memory deployment with employee identities, access controls and retention.
- Safer credential rotation and multi-device connector administration.
- Optional editing of additional permitted mirror fields. Task column moves are implemented;
  titles, dates and private details remain source-owned.
- Minimal reviewed notifications without message bodies or source credentials.
- Optional bounded remote task dispatch with separate local permission and result-release review.
- Additional providers, recurring to-dos and Windows support.

No planned integration should require either side to expose its full database or raw conversation.

## Desktop updates and Microsoft government sources (#27)

- [x] One-command fresh macOS installation with existing-state/prerequisite guards.
- [x] Settings check/install flow; independent launchd maintenance job, pre-update backup,
  pinned fast-forward, shared operation lock, no arbitrary command/URL input, restart feedback.
- [ ] Acceptance test on the user's work Mac; existing versions need one Terminal upgrade first.
- [x] Microsoft GCC/GCC High read-only calendar adapter, selection, polling, source isolation and reviewed-title shortcut (#29).
- [ ] Live Microsoft tenant acceptance with IT-approved app registration; DoD remains deferred.
- [ ] Later opt-in email ingestion with separately consented read permissions.
- [x] Preserve Google; document Microsoft plan in MICROSOFT_GOVERNMENT.md.

## Microsoft calendar acceptance (#29)

Local 0.15 keeps Google available and adds explicit GCC/GCC High configuration, tenant-bound desktop
PKCE, read-only basic-calendar permissions, separate Keychain storage, atomic calendarView polling,
recurrence/exception/cancellation reconciliation, all-day timezone handling and provider-aware contact
provenance. New sources are private; Set sharing title opens per-event outbound alias review. Event/policy
changes require re-review. No email, writes, proxy/broker integration or automatic account/cloud selection.
Synthetic validation does not replace a live tenant test; use docs/MICROSOFT_GOVERNMENT.md with IT.

## Calendar-link subscriptions (#31)

Local 0.16 adds optional Outlook ICS subscription intake with Keychain-only URLs, restricted HTTPS
fetching, bounded isolated parsing, atomic mirrors, recurring exceptions and private source defaults.
Local display and existing approved-release controls work unchanged; no new connector fields or
Microsoft writes. Tenant publishing and physical work-Mac acceptance remain environment-specific.

- #33: 0.16.1 fixes BOM/calendar-zone compatibility, adds static private import diagnostics and calendar connection removal; direct Graph setup hidden. Live feed retest pending.

- #35: 0.16.2 bounds ICS recurrence expansion to the sync window, retaining parser limits; synthetic Outlook custom-timezone timeout regression covered.

## Optional calendar attendees (#37)

Local 0.17.0 / connector 0.10.0 adds minimal ICS attendee intake and a default-off, explicitly
acknowledged calendar/source tier. Names/emails only, maximum 100 people, with legacy lower-level
wire shape preserved. Capability detection blocks old receivers. Synthetic tests cover both gates,
preview, two-way transport, downgrade, pause, invalid metadata and no echo. Live tenant availability
and owner acceptance remain to be checked; Outlook feeds may omit attendees.

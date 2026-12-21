# Outlook calendar-link subscriptions

Available in Airlock 0.16.0. This optional read-only source uses an Outlook ICS publishing URL;
it does not require an Airlock Microsoft Graph app registration. Tenant policy must permit
publishing. GCC/GCC High availability varies; a missing publishing option is not bypassed.
Google remains available independently. Direct Microsoft Graph setup is hidden in 0.16.1; existing connections retain removal controls.

## In Outlook on the work computer

1. Open Outlook on the web → Settings → Calendar → Shared calendars.
2. Under Publish a calendar, choose the calendar and the least detailed permitted view.
   Prefer availability only when sufficient, or titles and availability when those titles
   are approved for publishing. Attendee intake may require all details if your organization
   permits it; Outlook can omit attendees even then. Airlock cannot recover omitted fields.
3. Publish and copy the **ICS** link. An HTML link or an email sharing invitation will not work.
4. Keep the link on the work computer; paste it only into the local Airlock form.

Publishing makes the selected fields accessible to anyone possessing the URL. Airlock's later
release filtering does not protect Microsoft's original feed. A title that Airlock replaces
with an approved alias may still be visible through that original publishing link. Do not put
the URL in chat, Git, screenshots, logs, cloud notes or an external connector. If leaked, revoke
publishing in Outlook and obtain a new link using the organization's supported procedure.
[Microsoft publishing documentation](https://learn.microsoft.com/en-us/exchange/sharing/publish-subscribe-calendars).

## In Airlock

1. Use Settings & Activity → General → Software updates to install 0.17.0 or newer, then reload.
2. Open Settings & Activity → Connections → **Calendar link**.
3. Enter a local name, paste the ICS URL, and choose **Add calendar link**.
4. Inspect Imported calendars and Calendar. The legend reads **Subscribed · your name**.
   Incoming availability from the connected planner remains the separate red External source.
5. Keep this calendar private during testing. Adding a source never changes release rules.
   After review, use Sharing to enable this source at the intended level. Existing reviewed-title
   controls also apply; local notes remain local. Avoid importing the same feed through Google
   or Graph at the same time unless you intentionally want separate mirrors.

Polls run approximately every five minutes while Airlock is awake and online. Microsoft may cache
its publishing output, so polling is not an instant-update guarantee. Only the date range published
by Microsoft is available; Airlock cannot recover details/titles that the feed omits. Local ingestion
is bounded to 90 days back and 366 days ahead. Select Sync now to request a check. Pausing stops
fetches. Remove deletes the local Keychain URL, source and imported events (including local notes),
then withdraws their outbound projections on the next successful connector exchange. Audit history and
previously curated memories remain. It does not revoke Microsoft's publishing URL. Reconnect by pasting
the link again; a rotated link is a new private source, so remove the old source to avoid duplicate mirrors.

## Data handling and limits

- URL stored only in a dedicated macOS Keychain service, never returned by APIs or included in
  source metadata, audit arguments, reports, source-only packages or external snapshots.
- Fetches only HTTPS `/owa/calendar/.../*.ics` URLs on the fixed supported Outlook host allowlist.
  No redirects, embedded credentials, query strings, cookies, ambient proxies or fallback hosts.
  Unsupported endpoints fail explicitly; do not weaken the allowlist to bypass tenant controls.
- Import title, timing, busy/free status, tentative status and up to 100 available attendee
  names/email addresses. Only mailto attendees are recognized; resources are excluded. Descriptions,
  locations, attachments, alarms, organizer fields and embedded URLs are ignored. No mail or Microsoft write access.
- Stable opaque source/occurrence IDs support updates and moved recurrence exceptions. Local notes
  survive refresh. A complete valid snapshot reconciles missing/cancelled events. Parse/transport
  errors retain the previous mirror, mark it stale, and prevent release as fresh calendar context.
- One-megabyte feed limit, 5,000 component/occurrence limits, restricted recurrence density,
  child-process CPU/wall-clock limits, and an additional Linux parser memory limit. These are
  defensive resource limits, not OS-level data isolation or a security certification.
- Daily/weekly/monthly/yearly recurrence, exclusions, moved/cancelled instances, all-day dates and
  embedded timezones are supported. Unsupported/dense recurrence, unresolved timezones, VFREEBUSY-only
  feeds, malformed files and sign-in pages fail without partially replacing the mirror.

## First live acceptance test

With source sharing private, compare a normal event, an all-day event and a recurring meeting with
Outlook. Create a nonsensitive test event, change its time/title, and cancel it. Check each change
after Sync now or the normal poll; allow for Microsoft's feed cache. Confirm a local note survives
refresh. Pause/resume, restart Airlock, and test a revoked link: stale state should appear and
previous local events should remain. Finally, if authorized, preview a generic busy block or custom
release title and verify only that projection reaches the connected planner. No Microsoft event
should be changed by Airlock.

Synthetic automated tests do not establish that a particular government tenant's live feed works.

## Removing connections and diagnosing imports (0.16.1)

Use **Remove** beside an imported calendar, or **Remove connection** on Google to remove all of its
imported calendars and the saved sign-in. A confirmation explains the local deletion; upstream events
are never edited. Removing an individual Google calendar leaves the account available for other calendars.
Re-adding a removed calendar requires fresh sharing approval.

Calendar errors now contain a static `ICS_*` code. It is safe to report that code and the displayed
message without sharing the private link or feed. `ICS_ENVELOPE` indicates a non-calendar or incomplete
response; `ICS_TIMEZONE` an unresolved zone; `ICS_RUNTIME` a parser installation/startup problem;
`ICS_TIMEOUT` a processing time limit. Other codes identify event identity, recurrence, date or size
constraints. Previous imported data is retained and treated as stale on failure. No raw parser
exception, calendar contents or publishing URL is included in these diagnostics.

The parser accepts UTF-8 byte-order marks and ignores an unused calendar-wide time-zone label when
all events already specify their own time zones. Unknown zones required by floating events still fail
rather than silently shifting event times.

## Recurrence processing (0.16.2)

Calendar expansion queries each series within the existing rolling sync window instead of using
an unbounded chronological search. This avoids repeated custom-timezone evaluation and searching
to year 9999 after the last event of a finite feed. The 10-second CPU limit, 20-second wall-time
limit, 1 MB input cap and 5,000-occurrence cap remain in effect. Errors never commit a partial
snapshot. A synthetic Outlook-style feed of 50 weekly series with a custom timezone beginning in
1601 reproduced the earlier timeout; bounded expansion imports its 3,250 in-window occurrences
within the unchanged limits. An actual tenant feed still requires a local retry after updating.

## Optional attendee sharing (0.17.0)

After syncing, open an event and check **Attendees**. “No attendees supplied” means the imported
event contains no supported participant addresses; selecting a higher Airlock sharing tier cannot
create them. Full-detail publishing may expose more through the original Microsoft URL than
Airlock imports or forwards. Keep that URL private and use only a publishing level permitted by
your organization.

Sharing → Calendar → **Titles + times + attendees** raises the type ceiling. Set the intended
calendar source to the same tier and acknowledge attendee disclosure before saving. Review the
exact preview. Other sources stay at their saved level. Names and email addresses are the only
additional outbound fields; contacts and private notes are not shared. An updated receiver and
recipient adapter are required. The type ceiling also controls attendees on incoming connected-
domain calendar records; generic external availability never includes them.

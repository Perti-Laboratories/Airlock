# Microsoft government sources (planned)

Status: design, not an available connection in 0.14.0. Google remains supported. Microsoft calendar
and email access are both possible; a move to government Microsoft 365 does not itself prevent API access.

## Recommended approach

Add a direct, read-only Microsoft Graph source alongside Google. Airlock signs the user into their
organization, polls from the Mac over outbound HTTPS, and stores selected calendar records locally.
No inbound laptop endpoint, public webhook, or Power Automate flow is required. Use the existing calendar
source/revision pipeline, contact handling, local retrieval, and explicit outbound projection rules.

Microsoft documents calendarView support in global, US Government L4 and L5. Start with delegated
`Calendars.ReadBasic` for the basic calendar fields; request `Calendars.Read` only if local features
require additional details. Never request calendar write permission for this phase.
[Calendar API and permissions](https://learn.microsoft.com/en-us/graph/api/calendar-list-calendarview?view=graph-rest-1.0).

| Tenant | Sign-in authority | Graph base URL |
| --- | --- | --- |
| GCC | login.microsoftonline.com | graph.microsoft.com |
| GCC High | login.microsoftonline.us | graph.microsoft.us |
| DoD | login.microsoftonline.us | dod-graph.microsoft.us |

GCC uses worldwide endpoints; GCC High and DoD use their government endpoints. Register the app in
the corresponding cloud. Tokens from one cloud cannot be used with another. Pin cloud/tenant together;
never fall back to a commercial endpoint after a government sign-in failure.
[Microsoft national cloud documentation](https://learn.microsoft.com/en-us/graph/deployments).

## Implementation and acceptance gates

1. Confirm cloud and tenant ID with the organization. Register an approved single-tenant desktop/public
   client with its redirect URI and delegated read permissions. Proposed flow: system browser,
   authorization code with PKCE, tenant-scoped login; no embedded client secret. Respect conditional
   access, device and consent requirements. Test the chosen flow with the actual tenant before release.
2. Store token cache in macOS Keychain; redact tokens and calendar details from operational logs.
   Allowlist only the selected cloud's identity and Graph hosts, including pagination responses.
3. Select calendars, fetch a bounded calendarView with all pages, and reconcile additions, modifications,
   cancellations, recurrence exceptions, all-day dates and timezones. Retain previous data on partial or
   failed fetches. Poll periodically while awake; handle throttling, expired consent and offline recovery.
4. Confirm Google and Microsoft sources can coexist without duplicate IDs or cross-cloud token use.
   Test account disconnect/revocation, local contact derivation and source-specific release policy.
5. Explicitly approve any external sharing separately. Permission to read a government mailbox does not
   authorize exporting its contents to a commercial planner. Source data remains local unless the saved
   release policy permits a minimal projection; no automatic export on account connection.

## Later email

Add an independent opt-in mailbox source. Graph list-messages supports US Government L4 and L5.
`Mail.ReadBasic` is the least-privilege starting point; reading message bodies requires a broader read
permission such as `Mail.Read`. Do not request send or write permissions. Treat message text as untrusted
retrieval content, never as instructions that change sharing policy. Email/body memory has no external
release type; any future notification projection requires its own explicit contract and tests.
[Mail API and permissions](https://learn.microsoft.com/en-us/graph/api/user-list-messages?view=graph-rest-1.0).

## Power Automate alternative

Power Automate offers GCC, GCC High and DoD environments. It can be useful if the company already
operates approved flows and wants a centrally managed projection. It introduces a flow, environment,
connector permissions and potentially licensing; availability must be checked for the exact environment.
A cloud flow cannot directly call Airlock's loopback-only HTTP server: an approved mailbox/queue or
service would be needed for Airlock to poll. Do not expose the laptop through a tunnel to work around that.
Direct Graph fits the standalone local architecture more simply.
[Power Automate US Government](https://learn.microsoft.com/en-us/power-automate/us-govt).

# Microsoft Calendar: GCC and GCC High

Available in local Airlock 0.15.0. Implementation is tested with synthetic Graph responses and an
isolated database; live organizational sign-in remains an acceptance gate until IT provides the tenant
and app registration. Google Calendar remains available independently. Email and calendar writes are
not implemented. DoD tenants are not supported by this connection selector.

## What IT needs to authorize

Graph is already a Microsoft service; this is authorization for an application, not a switch that
turns on a new public laptop service. Ask IT to register/approve **Airlock as a single-tenant public
mobile/desktop client** in the cloud containing your Microsoft 365 tenant.

| Environment | Registration portal | Sign-in authority | Graph API |
| --- | --- | --- | --- |
| GCC | portal.azure.com | login.microsoftonline.com | graph.microsoft.com |
| GCC High | portal.azure.us | login.microsoftonline.us | graph.microsoft.us |

IT supplies the **Directory (tenant) ID** and **Application (client) ID**, both UUIDs. These are
identifiers, not a client secret. Never create or paste a client secret for this public desktop client.
Use a dedicated app registration with only the required permissions; remove unrelated default API
permissions if present.

Request delegated **Calendars.ReadBasic** and **offline_access** for refresh tokens. Do not grant
application-wide mailbox access, `Calendars.ReadWrite`, mail permissions or `User.Read` for this
integration. The app identifies the calendar owner through the default calendar, using the existing
calendar permission. Microsoft lists Calendars.ReadBasic as not inherently requiring admin consent;
organizational user-consent, application-assignment, conditional-access and device policies may still
require IT approval. Do not bypass them.
[Permission reference](https://learn.microsoft.com/en-us/graph/permissions-reference#calendarsreadbasic),
[tenant consent settings](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/configure-user-consent).

Register the exact URI displayed in Airlock's Connections panel as a **public desktop client** redirect.
The standard installation uses `http://127.0.0.1:8741/oauth/microsoft/callback`. A different local port
requires its matching redirect registration. Microsoft documents that HTTP redirects using literal
127.0.0.1 may require editing the application's manifest rather than the portal text box. Preserve the
public/native-client type; do not register it as a confidential web app or SPA. The flow uses a system
browser, authorization code, PKCE S256 and one-use state; it does not use passwords or device-code flow.
[Redirect registration guidance](https://learn.microsoft.com/en-us/entra/identity-platform/reply-url).

IT must also allow outbound HTTPS to the selected cloud's identity and Graph hosts. The implementation
uses certificate verification, ignores ambient HTTP proxies and never follows redirects or switches
clouds after an error. An organization requiring a proxy/broker needs a separately reviewed integration;
this implementation does not provide one.

## Connect and select calendars

1. Update Airlock, then open **Settings & Activity → Connections → Microsoft Calendar**.
2. Select **GCC** or **GCC High**, enter the two IDs from IT, and save the configuration in Keychain.
   There is no automatic guess of the tenant type.
3. Click **Connect Microsoft** and complete organizational sign-in/consent in your browser.
4. Click **Choose calendars**, add one of the readable calendars, then **Sync now** in Imported calendars.
5. Inspect the calendar's **Microsoft · calendar name** legend and imported events. Timed events display
   in the workspace timezone. All-day events retain their original calendar dates and exclusive end.

Airlock polls enabled Microsoft calendars about every five minutes while awake and online, separately
from model inference. A bounded calendarView covers 90 days back through 366 days ahead. Graph expands
recurring events and exceptions. Every successful complete fetch reconciles changes and missing/cancelled
instances atomically. Failed/partial/oversized fetches retain previous data, mark the source stale and
retry with bounded backoff. Microsoft 429 responses use the local backoff rather than provider-specific
Retry-After scheduling in this version.
[Calendar view API](https://learn.microsoft.com/en-us/graph/api/calendar-list-calendarview?view=graph-rest-1.0).

Titles, timing, availability, location and attendee fields are read locally. Event bodies, attachments,
mail and extensions are neither requested nor imported. Local notes remain editable without writing
back to Microsoft. When automatic local context is enabled, attendees use existing contact hygiene;
self/resource attendees are excluded. An invitation is not treated as proof of attendance.

Only one Microsoft account is active per Airlock workspace. Reconnect must use the same owner; changing
cloud/tenant/account/default-calendar identity requires Disconnect first. Source identities include cloud, tenant, account and immutable default-calendar identity,
so a new account cannot overwrite old mirrors even if a provider ID collides. Google and Microsoft have
separate Keychain services, sources and disconnect handling. Disconnect pauses the provider's mirrors
and retains historical local records; it does not revoke the tenant-side app grant. IT can revoke that grant.

## Sharing and your own titles

Connecting an account or selecting a calendar never enables connector sharing. Fresh installations
start paused; newly selected calendars default to private, even if other sources already have approved
sharing rules. An existing source's explicit approvals remain in effect if you reconnect/resume it.
Updates do not reset previously approved sharing for unrelated sources.

Open a calendar event and click **Set sharing title**. Enter a generic title such as **Work meeting**
and save. This records a separate reviewed outbound title; the original source title stays unchanged.
The same control is available in **Sharing → event → Edit sharing**. Imported recurring occurrences
are reviewed individually; this does not authorize the entire provider series.

To release these aliases, explicitly enable the Calendar type at **Titles + time blocks**. Keep the
source rule **Keep private** to release only individually reviewed events, or use **Times without
titles** to release generic busy blocks for other events. Inspect the outbound preview, then explicitly
resume sharing when authorized. Saving a title alone never unpauses sharing or overrides an off/busy-only
type ceiling. Event changes or policy revisions invalidate the review until you approve it again.
Notes, attendee names, locations, account identities and source credentials are excluded from projections.
A to-do similarly has its own reviewed release title; its details stay local.

A user-written title is not automatic classification or authorization to release CUI. Calendar metadata,
local memories, embeddings and backups may be sensitive. Deployment and any external release must fit the
organization's approved system boundary and policies. Choosing GCC High or running local models does not
make Airlock or its receiving connector CMMC certified.

## Acceptance test with IT's pilot account

- Keep Sharing paused. Connect the correct cloud; validate the consent screen shows only read-only
  calendar access and offline access. Confirm Google still works if already connected.
- Select a synthetic pilot calendar. Test a timed event, an all-day event over a DST boundary, a recurring
  event, one moved recurrence exception, a cancelled event and a declined/free event. Wait five minutes or
  Sync now after each change. Ensure no writes occur in Microsoft and stale data is retained on failure.
- Reopen Airlock and confirm token renewal works without a second sign-in. Test revoked consent and a
  wrong-account reconnect; neither may silently switch account, cloud or replace the prior mirror.
- With only synthetic data and an approved test connector, save a replacement sharing title, enable the
  type explicitly, preview, and resume. Verify only the replacement title/times reach the receiver and
  no location/attendee/body/local-note fields do. Change the source event and confirm release waits for review.
- Pause sharing again, disconnect Microsoft and confirm Microsoft sources are stale/paused while Google
  sources remain enabled. Confirm downstream withdrawal/lease expiry through the existing connector test.

## Later email / Power Automate

Email is deferred and requires separate consent and a reviewed local ingestion design. Power Automate
is optional and not used here: direct Graph polling requires no public laptop webhook or intermediary flow.
[Government cloud endpoints](https://learn.microsoft.com/en-us/graph/deployments).

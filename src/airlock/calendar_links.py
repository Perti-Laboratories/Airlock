"""Local Outlook publishing subscriptions. URLs are credentials, never source metadata."""
import hashlib
import http.client
import json
import subprocess
import sys
from urllib.parse import urlsplit
from .google import Keychain
from .memory import ActionError

MAX_BYTES = 1_000_000
HOSTS = frozenset({'outlook.office365.com', 'outlook.office365.us', 'outlook.office.com', 'outlook.live.com'})
PARSER_ERRORS = {
    'ICS_ENVELOPE': 'The link returned an incomplete calendar or a non-ICS page. Copy the published ICS link again.',
    'ICS_SNAPSHOT': 'This is a cancellation message, not a published calendar snapshot.',
    'ICS_COMPONENTS': 'The feed has invalid calendar components or exceeds the component limit.',
    'ICS_FREEBUSY': 'This feed contains free/busy data instead of events. Publish with titles and availability.',
    'ICS_IDENTITY': 'The feed has missing or duplicate event identifiers.',
    'ICS_RECURRENCE': 'The feed contains an unsupported recurrence rule.',
    'ICS_TIMEZONE': 'An event uses an unresolved time zone.',
    'ICS_DATES': 'An event contains unsupported or inconsistent dates.',
    'ICS_LIMIT': 'The feed exceeds the 5,000-occurrence processing limit.',
    'ICS_TIMEOUT': 'Calendar processing exceeded its time limit.',
    'ICS_RUNTIME': 'The calendar parser could not start. Reinstall the update and restart Airlock.',
    'ICS_FORMAT': 'The feed contains an unsupported calendar format.',
}


class CalendarLinkError(ActionError):
    pass


class CalendarLinkKeys(Keychain):
    service = 'Airlock.CalendarLinks.v1'


def validate_url(value):
    try:
        url = urlsplit(value)
        if (len(value) > 4096 or any(c.isspace() or ord(c) < 32 for c in value)
                or url.scheme != 'https' or url.hostname not in HOSTS or url.port not in (None, 443)
                or url.username or url.password or url.query or url.fragment
                or not url.path.startswith('/owa/calendar/') or not url.path.endswith('.ics')):
            raise ValueError()
    except (ValueError, TypeError):
        raise CalendarLinkError('Paste an HTTPS ICS publishing link from Outlook, not a sign-in, HTML or sharing-invitation link.') from None
    return value


def fetch_calendar(value):
    url = urlsplit(validate_url(value))
    # A fixed Microsoft host allowlist; no redirects, proxies, cookies or ambient auth.
    connection = http.client.HTTPSConnection(url.hostname, timeout=15)
    try:
        connection.request('GET', url.path, headers={'Accept': 'text/calendar', 'Accept-Encoding': 'identity'})
        response = connection.getresponse()
        if response.status != 200:
            raise CalendarLinkError('Calendar link is unavailable. Check publishing permissions or replace the link; previous data is retained.')
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise CalendarLinkError('Published calendar exceeds the local size limit; previous data is retained.')
        return raw
    except CalendarLinkError:
        raise
    except Exception:
        raise CalendarLinkError('Could not fetch the calendar link; previous data is retained.') from None
    finally:
        connection.close()


def parse_calendar(raw, timezone, first, last):
    if len(raw) > MAX_BYTES:
        raise CalendarLinkError('Published calendar exceeds the local size limit.')
    try:
        # Isolated, short-lived parser; raw data is never passed in argv or written to disk.
        result = subprocess.run([sys.executable, '-m', 'airlock.ics_parser', timezone,
            first.isoformat(), last.isoformat()], input=raw, capture_output=True, timeout=20, check=False)
        try:
            payload = json.loads(result.stdout)
        except (ValueError, TypeError):
            payload = None
        if result.returncode == 0 and isinstance(payload, list):
            return payload
        code = payload.get('error') if isinstance(payload, dict) else ('ICS_TIMEOUT' if result.returncode < 0 else 'ICS_RUNTIME')
        if code not in PARSER_ERRORS:
            code = 'ICS_FORMAT'
    except subprocess.TimeoutExpired:
        code = 'ICS_TIMEOUT'
    except OSError:
        code = 'ICS_RUNTIME'
    raise CalendarLinkError(f'{PARSER_ERRORS[code]} [{code}] Previous data retained.') from None


class CalendarLinks:
    def __init__(self, vault=None):
        self.vault = vault or CalendarLinkKeys()

    def connect(self, ident, url):
        self.vault.set(str(ident), {'url': validate_url(url)})

    def disconnect(self, ident):
        self.vault.delete(str(ident))

    def events(self, source, first, last):
        credentials = self.vault.get(str(source.id))
        if not credentials or not credentials.get('url'):
            raise CalendarLinkError('Calendar link was disconnected. Add the publishing link again to reconnect.')
        return parse_calendar(fetch_calendar(credentials['url']), source.timezone, first, last)


def link_identity(url):
    return 'ics:' + hashlib.sha256(validate_url(url).encode()).hexdigest()

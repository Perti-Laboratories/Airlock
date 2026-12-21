"""Bounded ICS decoding in a child process. No network access or secondary URL fetching."""
from datetime import UTC, date, datetime, timedelta
import hashlib
import json
from itertools import chain, islice
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

MAX_EVENTS = 5000

# Only these static codes may cross the parser boundary. Never emit exception text.
ERROR_CODES = {
    'Invalid calendar envelope': 'ICS_ENVELOPE',
    'Not a complete subscription': 'ICS_SNAPSHOT',
    'Invalid or oversized calendar': 'ICS_COMPONENTS',
    'VFREEBUSY is not an event subscription': 'ICS_FREEBUSY',
    'Missing or duplicate identity': 'ICS_IDENTITY',
    'Unsupported recurrence density': 'ICS_RECURRENCE',
    'Unresolved timezone': 'ICS_TIMEZONE',
    'Mixed date types': 'ICS_DATES',
    'Invalid duration': 'ICS_DATES',
    'Too many occurrences': 'ICS_LIMIT',
    'Duplicate occurrence': 'ICS_IDENTITY',
}


def decode(raw, timezone, first, last):
    import icalendar
    import recurring_ical_events
    from airlock_contracts import project_attendees
    # UTF-8 signatures are transport metadata, not part of the VCALENDAR envelope.
    raw = raw.removeprefix(b'\xef\xbb\xbf')
    if len(raw) > 1_000_000 or not raw.lstrip().startswith(b'BEGIN:VCALENDAR') or not raw.rstrip().endswith(b'END:VCALENDAR'):
        raise ValueError('Invalid calendar envelope')
    calendar = icalendar.Calendar.from_ical(raw)
    if calendar.name != 'VCALENDAR' or calendar.get('METHOD', '').upper() == 'CANCEL':
        raise ValueError('Not a complete subscription')
    components = calendar.walk()
    if len(components) > 5000 or any(c.errors for c in components):
        raise ValueError('Invalid or oversized calendar')
    if any(c.name == 'VFREEBUSY' for c in components):
        raise ValueError('VFREEBUSY is not an event subscription')
    recurring = set()
    identities = set()
    for event in calendar.walk('VEVENT'):
        uid = str(event.get('UID', ''))
        identity = (uid, str(event.get('RECURRENCE-ID', '')))
        if not uid or len(uid) > 2048 or identity in identities:
            raise ValueError('Missing or duplicate identity')
        identities.add(identity)
        if any(k in event for k in ('RRULE', 'RDATE', 'RECURRENCE-ID')):
            recurring.add(uid)
        rules = event.get('RRULE')
        if rules and (rules.get('FREQ', [''])[0] not in ('DAILY','WEEKLY','MONTHLY','YEARLY')
                or any(len(v) > 32 for v in rules.values())
                or any(len(rules.get(k, [])) > 1 for k in ('BYHOUR','BYMINUTE','BYSECOND'))):
            raise ValueError('Unsupported recurrence density')
        # An unrecognized TZID must not silently become a floating local time.
        for key in ('DTSTART', 'DTEND', 'RECURRENCE-ID'):
            prop = event.get(key)
            if prop is not None and isinstance(prop.dt, datetime) and prop.params.get('TZID') and prop.dt.tzinfo is None:
                raise ValueError('Unresolved timezone')
    zone = ZoneInfo(timezone)
    # Apply the calendar zone only to floating values. Converting existing UTC series
    # into a wall-clock zone changes recurrence semantics and can corrupt DST folds.
    floating_zone = None
    for event in calendar.walk('VEVENT'):
        for key in ('DTSTART', 'DTEND', 'RECURRENCE-ID', 'RDATE', 'EXDATE'):
            values = event.get(key)
            if values is None:
                continue
            for value in values if isinstance(values, list) else [values]:
                for item in value.dts if hasattr(value, 'dts') else [value]:
                    if not isinstance(item.dt, datetime) or item.dt.tzinfo is not None:
                        continue
                    tzid = item.params.get('TZID') or value.params.get('TZID')
                    if tzid:
                        # Do not treat an unresolved explicit zone as floating time.
                        raise ValueError('Unresolved timezone')
                    if floating_zone is None:
                        floating_name = str(calendar.get('X-WR-TIMEZONE') or timezone)
                        try:
                            floating_zone = ZoneInfo(floating_name)
                        except (ValueError, KeyError):
                            embedded = next((c for c in calendar.walk('VTIMEZONE') if str(c.get('TZID')) == floating_name), None)
                            if embedded is not None:
                                floating_zone = embedded.to_tz()
                            else:
                                windows = json.loads((Path(__file__).parent/'timezone_data/windows_zones.json').read_text())
                                try:
                                    floating_zone = ZoneInfo(windows[floating_name])
                                except KeyError:
                                    raise ValueError('Unresolved timezone') from None
                    item.dt = item.dt.replace(tzinfo=floating_zone)
    result = []
    seen = set()
    query = recurring_ical_events.CalendarQuery(calendar, skip_bad_series=False)
    # after() repeatedly scans short spans and searches to year 9999 when a finite
    # feed is exhausted. Query each series once within the actual sync window.
    # Stream the pinned library's Series/Occurrence API to enforce the global cap
    # before materializing components for the entire calendar.
    occurrences = chain.from_iterable(series.between(first, last) for series in query.series)
    for index, occurrence in enumerate(islice(occurrences, MAX_EVENTS + 1)):
        if index >= MAX_EVENTS:
            raise ValueError('Too many occurrences')
        event = occurrence.as_component(query.keep_recurrence_attributes)
        a, b = event.decoded('DTSTART'), event.decoded('DTEND')
        all_day = isinstance(a, date) and not isinstance(a, datetime)
        if all_day != (isinstance(b, date) and not isinstance(b, datetime)):
            raise ValueError('Mixed date types')
        start = datetime.combine(a, datetime.min.time(), zone) if all_day else a.replace(tzinfo=a.tzinfo or zone)
        end = datetime.combine(b, datetime.min.time(), zone) if all_day else b.replace(tzinfo=b.tzinfo or zone)
        if start >= last:
            continue
        if end < first:
            continue
        duration = end.astimezone(UTC)-start.astimezone(UTC)
        if duration < timedelta(0) or duration > timedelta(days=366):
            raise ValueError('Invalid duration')
        if str(event.get('STATUS', '')).upper() == 'CANCELLED':
            continue
        uid = str(event['UID'])
        occurrence = str(event.decoded('RECURRENCE-ID', a)) if uid in recurring else ''
        key = hashlib.sha256((uid+'\0'+occurrence).encode()).hexdigest()
        if key in seen:
            raise ValueError('Duplicate occurrence')
        seen.add(key)
        guests = event.get('ATTENDEE', [])
        guests = guests if isinstance(guests, list) else [guests]
        attendees = project_attendees([{'email': str(guest)[7:], 'name': str(guest.params.get('CN') or ''),
            'resource': str(guest.params.get('CUTYPE', '')).upper() in ('RESOURCE', 'ROOM')}
            for guest in guests if str(guest).lower().startswith('mailto:')])
        result.append({'id': key, 'title': str(event.get('SUMMARY') or 'Busy')[:240],
            'start': a.isoformat() if all_day else start.astimezone(zone).isoformat(),
            'end': b.isoformat() if all_day else end.astimezone(zone).isoformat(), 'all_day': all_day,
            'timezone': timezone, 'blocks_time': duration > timedelta(0) and str(event.get('TRANSP', '')).upper() != 'TRANSPARENT'
                and str(event.get('X-MICROSOFT-CDO-BUSYSTATUS', '')).upper() not in ('FREE', 'WORKINGELSEWHERE'),
            'status': 'tentative' if str(event.get('STATUS', '')).upper() == 'TENTATIVE' else 'scheduled',
            'attendees': attendees})
        if len(result) > MAX_EVENTS:
            raise ValueError('Too many occurrences')
    result.sort(key=lambda row: (datetime.fromisoformat(row['start']).replace(tzinfo=zone)
        if row['all_day'] else datetime.fromisoformat(row['start'])).astimezone(UTC))
    return result


def main():
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    if sys.platform == 'linux':
        resource.setrlimit(resource.RLIMIT_AS, (1_000_000_000, 1_000_000_000))
    try:
        raw = sys.stdin.buffer.read(1_000_001)
        result = decode(raw, sys.argv[1], datetime.fromisoformat(sys.argv[2]), datetime.fromisoformat(sys.argv[3]))
        print(json.dumps(result))
    except (ImportError, ModuleNotFoundError):
        print(json.dumps({'error': 'ICS_RUNTIME'}))
        sys.exit(1)
    except Exception as exc:
        print(json.dumps({'error': ERROR_CODES.get(str(exc), 'ICS_FORMAT')}))
        sys.exit(1)  # Never emit source text/URLs into stderr or application logs.


if __name__ == '__main__':
    main()

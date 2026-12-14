"""Synthetic Outlook-style feeds: no private calendar URLs or event data."""
from datetime import UTC, datetime
from airlock.calendar_links import parse_calendar

FIRST = datetime(2026,9,1,tzinfo=UTC)
LAST = datetime(2027,12,1,tzinfo=UTC)
ZONE = '''BEGIN:VTIMEZONE
TZID:Customized Time Zone
BEGIN:STANDARD
DTSTART:16010101T020000
TZOFFSETFROM:-0400
TZOFFSETTO:-0500
RRULE:FREQ=YEARLY;BYDAY=1SU;BYMONTH=11
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:16010101T020000
TZOFFSETFROM:-0500
TZOFFSETTO:-0400
RRULE:FREQ=YEARLY;BYDAY=2SU;BYMONTH=3
END:DAYLIGHT
END:VTIMEZONE
'''.replace('\n','\r\n')


def outlook_feed(count=50, rule='FREQ=WEEKLY'):
    return ('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'+ZONE+''.join(
        f'BEGIN:VEVENT\r\nUID:synthetic-{i}\r\nDTSTART;TZID=Customized Time Zone:20250106T{9+i%8:02d}0000\r\n'
        f'DTEND;TZID=Customized Time Zone:20250106T{10+i%8:02d}0000\r\nRRULE:{rule}\r\nEND:VEVENT\r\n'
        for i in range(count))+'END:VCALENDAR\r\n').encode()


def test_outlook_custom_timezone_busy_feed_completes_with_existing_limits():
    rows=parse_calendar(outlook_feed(),'America/New_York',FIRST,LAST)
    assert len(rows)==3250
    starts=[datetime.fromisoformat(r['start']).astimezone(UTC) for r in rows]
    assert starts==sorted(starts) and all(FIRST<=t<LAST for t in starts)
    assert all(r['blocks_time'] for r in rows)
    assert {'-04:00','-05:00'} <= {r['start'][-6:] for r in rows}


def test_expired_custom_timezone_series_completes_without_future_search():
    assert parse_calendar(outlook_feed(rule='FREQ=WEEKLY;UNTIL=20260101T000000Z'),'America/New_York',FIRST,LAST)==[]

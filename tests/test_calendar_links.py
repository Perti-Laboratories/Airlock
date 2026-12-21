import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
import uuid
import pytest
from sqlalchemy import select
from fastapi.testclient import TestClient
from airlock.api import create_app
from airlock.calendar_links import CalendarLinks, CalendarLinkError, validate_url, fetch_calendar, parse_calendar
from airlock.calendar_sync import run_sync
from airlock.ics_parser import decode
from airlock.memory import DOMAIN
from airlock.models import CalendarEvent, CalendarSource, ToolCall, ReleasePolicy
from airlock.releases import preview, save_policy, save_override, PolicyBody, TypeRules, OverrideBody, policy_payload

URL = 'https://outlook.office365.us/owa/calendar/SYNTHETIC-PRIVATE-LINK/calendar.ics'
FIRST = datetime(2026, 3, 1, tzinfo=UTC)
LAST = datetime(2026, 4, 1, tzinfo=UTC)


class Vault:
    def __init__(self): self.data = {}
    def get(self, key): return self.data.get(key)
    def set(self, key, value): self.data[key] = value
    def delete(self, key): self.data.pop(key, None)


def calendar(*events):
    return ('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'+''.join('BEGIN:VEVENT\r\n'+e+'\r\nEND:VEVENT\r\n' for e in events)+'END:VCALENDAR\r\n').encode()


BASE = 'UID:one\r\nDTSTART:20260305T140000Z\r\nDTEND:20260305T150000Z\r\nSUMMARY:Work meeting'


@pytest.mark.parametrize('url', ['http://outlook.office365.us/owa/calendar/a.ics',
    'https://127.0.0.1/owa/calendar/a.ics', 'https://outlook.office365.us.evil.test/owa/calendar/a.ics',
    'https://x:secret@outlook.office365.us/owa/calendar/a.ics',
    'https://outlook.office365.us:8443/owa/calendar/a.ics',
    'https://outlook.office365.us/owa/calendar/a.html', URL+'?redirect=secret', URL+'#secret', URL+'\n'])
def test_only_supported_https_publishing_origins(url):
    with pytest.raises(CalendarLinkError) as exc: validate_url(url)
    assert url not in str(exc.value)


def test_transport_no_redirect_or_proxy_and_bounded_body(monkeypatch):
    calls = []
    class Connection:
        status = 302
        def __init__(self, host, timeout): calls.append((host, timeout))
        def request(self, method, path, headers): calls.append((method, headers))
        def getresponse(self): return self
        def read(self, limit): return b'x'*limit
        def close(self): pass
    monkeypatch.setattr('airlock.calendar_links.http.client.HTTPSConnection', Connection)
    with pytest.raises(CalendarLinkError) as exc: fetch_calendar(URL)
    assert 'PRIVATE' not in str(exc.value) and len(calls)==2
    assert calls[0][0]=='outlook.office365.us' and 'Authorization' not in calls[1][1]
    Connection.status=200
    with pytest.raises(CalendarLinkError): fetch_calendar(URL)


def test_parser_minimizes_fields_and_preserves_nonrecurring_identity():
    extra='\r\nDESCRIPTION:PRIVATE BODY\r\nLOCATION:PRIVATE ROOM\r\nATTENDEE:mailto:private@example.test\r\nURL:https://private.invalid'
    rows=decode(calendar(BASE+extra),'America/New_York',FIRST,LAST)
    assert len(rows)==1 and rows[0]['start']=='2026-03-05T09:00:00-05:00'
    assert 'PRIVATE' not in json.dumps(rows) and 'private.invalid' not in json.dumps(rows)
    moved=decode(calendar(BASE.replace('T140000Z','T160000Z').replace('T150000Z','T170000Z')),'America/New_York',FIRST,LAST)
    assert moved[0]['id']==rows[0]['id']
    assert rows[0]['attendees']==[{'name':'','email':'private@example.test'}]
    assert parse_calendar(calendar(BASE+extra),'America/New_York',FIRST,LAST)==rows


def test_recurrence_dst_exclusion_moved_override_and_cancellation():
    master='UID:series\r\nDTSTART;TZID=America/New_York:20260302T090000\r\nDTEND;TZID=America/New_York:20260302T100000\r\nRRULE:FREQ=WEEKLY;COUNT=4\r\nEXDATE;TZID=America/New_York:20260316T090000\r\nSUMMARY:Weekly'
    override='UID:series\r\nRECURRENCE-ID;TZID=America/New_York:20260309T090000\r\nDTSTART;TZID=America/New_York:20260310T110000\r\nDTEND;TZID=America/New_York:20260310T120000\r\nSUMMARY:Moved'
    cancel='UID:series\r\nRECURRENCE-ID;TZID=America/New_York:20260323T090000\r\nDTSTART;TZID=America/New_York:20260323T090000\r\nDTEND;TZID=America/New_York:20260323T100000\r\nSTATUS:CANCELLED'
    rows=decode(calendar(master,override,cancel),'America/New_York',FIRST,LAST)
    assert [r['start'] for r in rows]==['2026-03-02T09:00:00-05:00','2026-03-10T11:00:00-04:00']
    previous=decode(calendar(master),'America/New_York',FIRST,LAST)
    assert rows[1]['id']==previous[1]['id']


def test_all_day_free_and_point_events():
    rows=decode(calendar('UID:all\r\nDTSTART;VALUE=DATE:20260307\r\nDTEND;VALUE=DATE:20260310\r\nTRANSP:TRANSPARENT',
        'UID:point\r\nDTSTART:20260305T140000Z\r\nDTEND:20260305T140000Z'),'America/New_York',FIRST,LAST)
    assert all(not r['blocks_time'] for r in rows)
    all_day=next(r for r in rows if r['all_day'])
    assert all_day['start']=='2026-03-07' and all_day['end']=='2026-03-10'


def test_outlook_embedded_timezone_and_fall_back_interval():
    import icalendar
    from zoneinfo import ZoneInfo
    cal=icalendar.Calendar.from_ical(calendar('UID:fold\r\nDTSTART:20261101T054500Z\r\nDTEND:20261101T061500Z'))
    tz=icalendar.Timezone.from_tzinfo(ZoneInfo('America/New_York'),first_date=datetime(2026,1,1).date(),last_date=datetime(2027,1,1).date())
    tz['TZID']='Eastern Standard Time';cal.add_component(tz)
    event=icalendar.Event();event.add('uid','windows')
    event.add('dtstart',datetime(2026,11,2,9,tzinfo=ZoneInfo('America/New_York')))
    event.add('dtend',datetime(2026,11,2,10,tzinfo=ZoneInfo('America/New_York')))
    for key in ('DTSTART','DTEND'):event[key].params['TZID']='Eastern Standard Time'
    cal.add_component(event)
    rows=decode(cal.to_ical(),'America/New_York',datetime(2026,11,1,tzinfo=UTC),datetime(2026,11,3,tzinfo=UTC))
    assert len(rows)==2 and all(r['blocks_time'] for r in rows)
    assert rows[0]['start'].endswith('-04:00') and rows[0]['end'].endswith('-05:00')
    assert rows[1]['start']=='2026-11-02T09:00:00-05:00'


def test_utc_recurrence_stays_utc_and_floating_recurrence_uses_calendar_zone():
    master='UID:utc\r\nDTSTART:20260302T140000Z\r\nDTEND:20260302T150000Z\r\nRRULE:FREQ=WEEKLY;COUNT=2'
    raw=calendar(master).replace(b'VERSION:2.0',b'VERSION:2.0\r\nX-WR-TIMEZONE:America/New_York')
    rows=decode(raw,'America/New_York',FIRST,LAST)
    assert [r['start'] for r in rows]==['2026-03-02T09:00:00-05:00','2026-03-09T10:00:00-04:00']
    raw=calendar(master.replace('140000Z','090000').replace('150000Z','100000'))
    rows=decode(raw,'America/New_York',FIRST,LAST)
    assert [r['start'] for r in rows]==['2026-03-02T09:00:00-05:00','2026-03-09T09:00:00-04:00']


@pytest.mark.parametrize('raw', [b'<html>Sign in</html>', calendar(BASE,BASE),
    calendar(BASE.replace('UID:one\r\n','')), calendar(BASE+'\r\nRRULE:FREQ=SECONDLY'),
    calendar(BASE.replace('DTSTART:20260305T140000Z','DTSTART;TZID=Unrecognized/Zone:20260305T140000')),
    calendar(BASE).replace(b'END:VCALENDAR',b'')])
def test_invalid_feeds_fail_without_partial_results(raw):
    with pytest.raises((ValueError, KeyError)): decode(raw,'America/New_York',FIRST,LAST)


def test_occurrence_limit_rejects_instead_of_truncating(monkeypatch):
    monkeypatch.setattr('airlock.ics_parser.MAX_EVENTS',2)
    with pytest.raises(ValueError): decode(calendar(BASE+'\r\nRRULE:FREQ=DAILY;COUNT=10'),'UTC',FIRST,LAST)
    assert decode(calendar(),'UTC',FIRST,LAST)==[]


def test_subscription_api_sync_privacy_and_reconciliation(workspace,monkeypatch):
    _,llm,sessions,settings=workspace
    vault=Vault(); links=CalendarLinks(vault)
    stamp=datetime.now(UTC)+timedelta(days=1)
    event='UID:live\r\nDTSTART:'+stamp.strftime('%Y%m%dT%H%M%SZ')+'\r\nDTEND:'+(stamp+timedelta(hours=1)).strftime('%Y%m%dT%H%M%SZ')+'\r\nSUMMARY:Original local title\r\nDESCRIPTION:PRIVATE DETAILS\r\nATTENDEE;CN=Alex Example:mailto:alex@example.test'
    raw=[calendar(event)]
    monkeypatch.setattr('airlock.calendar_links.fetch_calendar',lambda url:raw[0])
    client=TestClient(create_app(settings,llm=llm,sessions=sessions,links=links),base_url=settings.origin)
    client.get('/');client.headers.update({'Origin':settings.origin,'X-Airlock-CSRF':client.get('/api/session').json()['csrf']})
    response=client.post('/api/calendar-links',json={'name':'Work calendar','url':URL})
    assert response.status_code==200,response.text
    ident=response.json()['id'];assert URL not in response.text
    assert client.post('/api/calendar-links',json={'name':'Work calendar','url':URL}).json()['id']==ident
    result=client.post(f'/api/calendar-sources/{ident}/sync',json={})
    assert result.json()['status']=='completed',result.text
    with sessions() as db:
        source=db.get(CalendarSource,uuid.UUID(ident));e=db.scalar(select(CalendarEvent).where(CalendarEvent.source_id==source.id))
        assert source.provider=='ics' and e.summary==''
        assert e.attendees==[{'name':'Alex Example','email':'alex@example.test'}]
        assert policy_payload(db)['paused']
        assert all(not x['candidate'] for x in preview(db)['items'])
        assert 'SYNTHETIC-PRIVATE-LINK' not in str(source.__dict__)+str(e.__dict__)+str([t.input_payload for t in db.scalars(select(ToolCall))])
        eid=e.id;e.local_note='Local note';db.commit()
    raw[0]=calendar(event.replace('Original local title','Changed title'))
    assert client.post(f'/api/calendar-sources/{ident}/sync',json={}).json()['status']=='completed'
    with sessions() as db:
        e=db.get(CalendarEvent,eid);assert e.title=='Changed title' and e.local_note=='Local note'
        policy=policy_payload(db)
        save_policy(db,PolicyBody(expected_revision=policy["revision"],paused=False,rules={},type_rules=TypeRules(calendar='original')))
        save_override(db,e.id,OverrideBody(expected_event_revision=e.revision,expected_policy_revision=policy_payload(db)['revision'],mode='reviewed',display_title='Work meeting'))
        db.commit();candidates=[x['candidate'] for x in preview(db)['items'] if x['candidate']]
        assert len(candidates)==1 and candidates[0]['title']=='Work meeting'
        assert 'Changed title' not in str(candidates) and 'PRIVATE' not in str(candidates)
        assert 'attendees' not in candidates[0]
        old_revision=e.revision
    raw[0]=raw[0].replace(b'alex@example.test',b'new@example.test')
    assert client.post(f'/api/calendar-sources/{ident}/sync',json={}).json()['status']=='completed'
    with sessions() as db:
        e=db.get(CalendarEvent,eid)
        assert e.attendees[0]['email']=='new@example.test' and e.revision==old_revision+1
        assert all(not x['candidate'] for x in preview(db)['items'])
    raw[0]=b'<html>Login expired</html>'
    assert client.post(f'/api/calendar-sources/{ident}/sync',json={}).json()['status']=='failed'
    with sessions() as db:
        assert db.get(CalendarEvent,eid).status!='cancelled'
        assert all(not x['candidate'] for x in preview(db)['items'])
    raw[0]=calendar()
    assert client.post(f'/api/calendar-sources/{ident}/sync',json={}).json()['status']=='completed'
    with sessions() as db:assert db.get(CalendarEvent,eid).status=='cancelled'
    assert client.post(f'/api/calendar-links/{ident}/disconnect',json={}).status_code==200
    assert vault.get(ident) is None
    assert client.patch(f'/api/calendar-sources/{ident}',json={'enabled':True}).status_code==200
    assert client.post(f'/api/calendar-sources/{ident}/sync',json={}).json()['status']=='failed'
    client.close()


def test_utf8_bom_and_unused_calendar_timezone():
    raw = b'\xef\xbb\xbf'+calendar(BASE).replace(b'VERSION:2.0', b'VERSION:2.0\r\nX-WR-TIMEZONE:Custom Outlook display name')
    assert parse_calendar(raw, 'America/New_York', FIRST, LAST) == decode(calendar(BASE), 'America/New_York', FIRST, LAST)
    floating = raw.replace(b'20260305T140000Z', b'20260305T140000')
    with pytest.raises(CalendarLinkError, match='ICS_TIMEZONE'):
        parse_calendar(floating, 'America/New_York', FIRST, LAST)


@pytest.mark.parametrize('raw,code', [
    (b'<html>PRIVATE calendar sign in</html>', 'ICS_ENVELOPE'),
    (calendar(BASE, BASE), 'ICS_IDENTITY'),
    (calendar(BASE+'\r\nRRULE:FREQ=SECONDLY'), 'ICS_RECURRENCE'),
    (calendar(BASE).replace(b'DTSTART:20260305T140000Z', b'DTSTART;TZID=PRIVATE-ZONE:20260305T140000'), 'ICS_TIMEZONE'),
])
def test_safe_parser_error_categories(raw, code):
    with pytest.raises(CalendarLinkError, match=code) as exc:
        parse_calendar(raw, 'America/New_York', FIRST, LAST)
    assert 'PRIVATE' not in str(exc.value) and len(str(exc.value)) < 240


def test_parser_runtime_and_timeout_diagnostics_never_echo_stderr(monkeypatch):
    from subprocess import TimeoutExpired
    monkeypatch.setattr('airlock.calendar_links.subprocess.run', lambda *a,**k: SimpleNamespace(returncode=1, stdout=b'', stderr=b'PRIVATE URL'))
    with pytest.raises(CalendarLinkError, match='ICS_RUNTIME') as exc:
        parse_calendar(calendar(BASE),'UTC',FIRST,LAST)
    assert 'PRIVATE' not in str(exc.value)
    def timeout(*a,**k): raise TimeoutExpired('PRIVATE URL',20)
    monkeypatch.setattr('airlock.calendar_links.subprocess.run',timeout)
    with pytest.raises(CalendarLinkError, match='ICS_TIMEOUT'):
        parse_calendar(calendar(BASE),'UTC',FIRST,LAST)

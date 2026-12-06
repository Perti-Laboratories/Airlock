"""Atomic bounded calendarView mirror; provider-expanded occurrences retain stable IDs."""
from datetime import UTC, datetime, timedelta
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from sqlalchemy import select
from .calendar_sync import ImportedEventBody
from .calendar import record_change
from .memory import DOMAIN, audited
from .models import CalendarEvent, LocalState, now
from .microsoft import MicrosoftError


@lru_cache(maxsize=1)
def windows_zones():
    return json.loads((Path(__file__).parent/'timezone_data/windows_zones.json').read_text())


def zone(name):
    try:return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        try:return ZoneInfo(windows_zones()[name])
        except (KeyError, TypeError, ZoneInfoNotFoundError):
            raise MicrosoftError('Microsoft returned an unsupported timezone. Previous data is retained.') from None


def timestamp(value):
    instant = datetime.fromisoformat(value['dateTime'].replace('Z','+00:00'))
    if instant.tzinfo is None:instant = instant.replace(tzinfo=zone(value['timeZone']))
    return instant


def normalize(raw, source):
    try:
        start, end = timestamp(raw['start']), timestamp(raw['end'])
        all_day = raw['isAllDay']
        if not isinstance(all_day,bool):raise ValueError()
        timezone = zone(raw.get('originalStartTimeZone') or raw['start']['timeZone']) if all_day else zone(source.timezone)
        start, end = start.astimezone(timezone), end.astimezone(timezone)
        if all_day and (start.time()!=datetime.min.time() or end.time()!=datetime.min.time()):raise ValueError()
        declined = (raw.get('responseStatus') or {}).get('response')=='declined'
        busy = raw.get('showAs') not in ('free','workingElsewhere') and not declined
        body = ImportedEventBody(title=(raw.get('subject') or 'Untitled event')[:240],
            start=start.date().isoformat() if all_day else start.isoformat(),
            end=end.date().isoformat() if all_day else end.isoformat(),
            all_day=all_day, timezone=timezone.key, blocks_time=busy,
            location=((raw.get('location') or {}).get('displayName') or '')[:320], summary='')
        attendees=[]
        for person in raw.get('attendees',[]):
            address=person['emailAddress']
            attendees.append({'email':address['address'], 'name':address.get('name') or address['address'],
                'resource':person.get('type')=='resource',
                'is_user':False, 'response_status':(person.get('status') or {}).get('response')})
        return body, declined, attendees
    except MicrosoftError:raise
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise MicrosoftError('Microsoft returned an unsupported event. Previous data is retained.') from exc


def sync_source(db, microsoft, source):
    today=now().date()
    first=datetime.combine(today-timedelta(days=90),datetime.min.time(),UTC)
    last=datetime.combine(today+timedelta(days=366),datetime.min.time(),UTC)
    items=audited(db,'microsoft.events.list',{'source_id':str(source.id)},lambda:microsoft.events(source,first,last))
    existing={e.external_event_id:e for e in db.scalars(select(CalendarEvent).where(
        CalendarEvent.domain_id==DOMAIN,CalendarEvent.source_id==source.id))}
    account=microsoft.status().get('account_label','')
    seen=set();changes=0
    for raw in items:
        raw_id=raw.get('id') if isinstance(raw,dict) else None
        if not isinstance(raw_id,str) or not 0<len(raw_id)<=2048:
            raise MicrosoftError('Microsoft returned an invalid event identity. Previous data is retained.')
        key=raw_id if len(raw_id)<=320 else 'sha256:'+hashlib.sha256(raw_id.encode()).hexdigest()
        if key in seen:raise MicrosoftError('Repeated Microsoft event identity. Previous data is retained.')
        seen.add(key);event=existing.get(key)
        if raw.get('isCancelled') is True:
            if event and event.status!='cancelled':
                event.status='cancelled';event.revision+=1
                record_change(db,event,'cancelled',event.source_refs);changes+=1
            continue
        body,declined,attendees=normalize(raw,source)
        fingerprint=hashlib.sha256(json.dumps(raw,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if event and event.external_etag==fingerprint and event.status!='cancelled':
            event.last_synced_at=now();continue
        start,end=body.times();action='updated' if event else 'created'
        if event is None:
            event=CalendarEvent(domain_id=DOMAIN,source_id=source.id,external_provider='microsoft_calendar',
                external_calendar_id=source.external_calendar_id,external_event_id=key,title=body.title,
                start_at=start,end_at=end,provenance={'owner':'microsoft_calendar','schema_version':1,'account_key':source.account_key})
            db.add(event);existing[key]=event
        else:event.revision+=1
        for field in ('title','summary','timezone','all_day','blocks_time','location'):setattr(event,field,getattr(body,field))
        event.start_at,event.end_at=start,end
        event.status='declined' if declined else ('tentative' if raw.get('showAs')=='tentative' else 'scheduled')
        event.scheduling_effect='hard' if body.blocks_time else 'informational'
        event.external_etag=fingerprint;event.last_synced_at=now();event.sync_status='synced'
        event.attendees=[{**a,'is_user':a['email'].casefold()==account.casefold()} for a in attendees]
        event.source_refs=[{'type':'microsoft_calendar','source_id':str(source.id),'external_event_id':raw_id}]
        event.metadata_={'recurring_event_id':raw.get('seriesMasterId'),'source_status':event.status}
        db.flush();record_change(db,event,action,event.source_refs);changes+=1
    for key,event in existing.items():
        if key not in seen and event.status!='cancelled':
            event.status='cancelled';event.revision+=1
            record_change(db,event,'removed_from_mirror',event.source_refs);changes+=1
    if changes:db.get(LocalState,1).context_reset_at=now()
    source.sync_token=None;source.window_date=today.isoformat();source.last_synced_at=now()
    source.next_sync_at=now()+timedelta(minutes=5);source.failure_count=0;source.error=None
    return {'source_id':str(source.id),'changes':changes,'full_sync':True}

"""Atomic subscription mirror. Retain local notes; never persist the publishing URL."""
from datetime import UTC, datetime, timedelta
import hashlib
import json
from sqlalchemy import select
from .calendar_sync import ImportedEventBody
from .calendar import record_change
from .memory import DOMAIN, audited
from .models import CalendarEvent, LocalState, now


def sync_source(db, links, source):
    today = now().date()
    first = datetime.combine(today-timedelta(days=90), datetime.min.time(), UTC)
    last = datetime.combine(today+timedelta(days=366), datetime.min.time(), UTC)
    items = audited(db, 'calendar_link.fetch', {'source_id': str(source.id)}, lambda: links.events(source, first, last))
    existing = {e.external_event_id: e for e in db.scalars(select(CalendarEvent).where(
        CalendarEvent.domain_id == DOMAIN, CalendarEvent.source_id == source.id))}
    seen = set(); changes = 0
    for item in items:
        key = item['id']
        if key in seen:
            raise ValueError('Duplicate occurrence')
        seen.add(key)
        body = ImportedEventBody(**{k: item[k] for k in ('title','start','end','timezone','all_day','blocks_time')})
        start, end = body.times()
        fingerprint = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
        event = existing.get(key)
        if event and event.external_etag == fingerprint and event.status != 'cancelled':
            event.last_synced_at = now(); continue
        action = 'updated' if event else 'created'
        if event is None:
            event = CalendarEvent(domain_id=DOMAIN, source_id=source.id, external_provider='ics_calendar',
                external_calendar_id=source.external_calendar_id, external_event_id=key,
                title=body.title, start_at=start, end_at=end,
                provenance={'owner':'ics_calendar','schema_version':1})
            db.add(event)
        else:
            event.revision += 1
        for field in ('title','timezone','all_day','blocks_time'):
            setattr(event, field, getattr(body, field))
        event.start_at, event.end_at = start, end
        event.summary = ''; event.location = ''; event.attendees = item.get('attendees', [])
        event.status = item['status']; event.scheduling_effect = 'hard' if body.blocks_time else 'informational'
        event.external_etag = fingerprint; event.last_synced_at = now(); event.sync_status = 'synced'
        event.source_refs = [{'type':'ics_calendar','source_id':str(source.id),'external_event_id':key}]
        db.flush(); record_change(db, event, action, event.source_refs); changes += 1
    for key, event in existing.items():
        if key not in seen and event.status != 'cancelled':
            event.status = 'cancelled'; event.revision += 1
            record_change(db, event, 'removed_from_mirror', event.source_refs); changes += 1
    if changes:
        db.get(LocalState, 1).context_reset_at = now()
    source.window_date = today.isoformat(); source.last_synced_at = now()
    source.next_sync_at = now()+timedelta(minutes=5); source.failure_count = 0; source.error = None
    return {'source_id':str(source.id),'changes':changes,'full_sync':True}

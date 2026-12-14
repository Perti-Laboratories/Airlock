"""Remove local calendar connections without modifying any upstream calendar."""
import uuid
from fastapi import HTTPException
from sqlalchemy import select
from .calendar import record_change
from .chat import report
from .memory import DOMAIN, audited
from .models import CalendarSource, CalendarEvent, LocalState, ReleasePolicy, ReleaseOverride, now


def remove_sources(db, sources):
    ids = {s.id for s in sources}
    count = 0
    for event in db.scalars(select(CalendarEvent).where(
            CalendarEvent.domain_id == DOMAIN, CalendarEvent.source_id.in_(ids))):
        event.status = 'cancelled'
        event.revision += 1
        record_change(db, event, 'connection_removed', event.source_refs)
        # Preserve the change log and provenance, but remove the imported active record.
        override = db.get(ReleaseOverride, event.id)
        if override:
            db.delete(override)
            db.flush()
        db.delete(event)
        count += 1
    policy = db.get(ReleasePolicy, DOMAIN)
    if policy:
        policy.rules = {k: v for k, v in policy.rules.items() if k not in {str(i) for i in ids}}
    db.get(LocalState, 1).context_reset_at = now()
    db.flush()
    for source in sources:
        db.delete(source)
    return {'sources_removed': len(ids), 'events_removed': count}


def attach_calendar_removal_routes(app, writer, release_lock, google, microsoft, links):
    @app.delete('/api/calendar-sources/{ident}')
    def remove_source(ident: uuid.UUID):
        # Hold from lookup through commit, including credential cleanup, so background
        # sync and publication cannot race a removal or recreate an in-flight snapshot.
        with release_lock, writer() as db:
            source = db.scalar(select(CalendarSource).where(
                CalendarSource.id == ident, CalendarSource.domain_id == DOMAIN))
            if source is None:
                raise HTTPException(404)
            if source.provider == 'ics':
                audited(db, 'calendar_link.disconnect', {'source_id': str(ident)}, lambda: links.disconnect(ident))
            result = audited(db, 'calendar.source.remove', {'source_id': str(ident)}, lambda: remove_sources(db, [source]))
            report(db, 'Imported calendar removed locally. Upstream calendar unchanged.',
                   operation='calendar_source_remove', changes=[result], source_refs=[])
            db.commit()
            return result

    @app.delete('/api/calendar-connections/{provider}')
    def remove_connection(provider: str):
        if provider not in ('google', 'microsoft'):
            raise HTTPException(404)
        with release_lock, writer() as db:
            client = google if provider == 'google' else microsoft
            audited(db, provider+'.disconnect', {}, client.remove if provider == 'microsoft' else client.disconnect)
            sources = list(db.scalars(select(CalendarSource).where(
                CalendarSource.domain_id == DOMAIN, CalendarSource.provider == provider)))
            result = audited(db, 'calendar.connection.remove', {'provider': provider}, lambda: remove_sources(db, sources))
            report(db, 'Calendar connection and imported events removed locally. Upstream calendars unchanged.',
                   operation='calendar_connection_remove', changes=[result], source_refs=[])
            db.commit()
            return result

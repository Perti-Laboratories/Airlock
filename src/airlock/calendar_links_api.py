"""Local-only subscription setup. No URL readback or changes to release authorization."""
import uuid
from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select
from .schemas import StrictModel
from .calendar_links import link_identity
from .calendar_sync import source_payload
from .models import CalendarSource
from .memory import DOMAIN, audited
from .chat import report


class LinkBody(StrictModel):
    name: str = Field(min_length=1, max_length=160)
    url: str = Field(min_length=1, max_length=4096, repr=False)


def attach_calendar_link_routes(app, writer, links, settings):
    @app.post('/api/calendar-links')
    def connect(body: LinkBody):
        identity = link_identity(body.url)
        with writer() as db:
            source = db.scalar(select(CalendarSource).where(CalendarSource.domain_id==DOMAIN,
                CalendarSource.provider=='ics', CalendarSource.external_calendar_id==identity))
            if source is None:
                source = CalendarSource(id=uuid.uuid4(), domain_id=DOMAIN, provider='ics',
                    external_calendar_id=identity, name=body.name.strip() or 'Subscribed calendar',
                    timezone=settings.workspace_timezone)
                db.add(source); db.flush()
            audited(db, 'calendar_link.connect', {'source_id':str(source.id)}, lambda: links.connect(source.id, body.url))
            source.enabled = True; source.next_sync_at = None; source.error = None
            result = source_payload(source)
            report(db, 'Calendar subscription saved. Sharing rules unchanged.', operation='calendar_link_connect', changes=[result], source_refs=[])
            db.commit(); return result

    @app.post('/api/calendar-links/{ident}/disconnect')
    def disconnect(ident: uuid.UUID):
        with writer() as db:
            source = db.scalar(select(CalendarSource).where(CalendarSource.domain_id==DOMAIN,
                CalendarSource.provider=='ics', CalendarSource.id==ident))
            if source is None:
                raise HTTPException(404)
            audited(db, 'calendar_link.disconnect', {'source_id':str(ident)}, lambda: links.disconnect(ident))
            source.enabled = False; source.error = 'Calendar link disconnected; retained events are stale.'
            report(db, 'Calendar subscription disconnected locally.', operation='calendar_link_disconnect', changes=[], source_refs=[])
            db.commit(); return {'status':'disconnected'}

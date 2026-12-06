"""Optional Microsoft source setup; never changes connector/release authorization."""
import uuid
from typing import Literal
from fastapi import Request, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from .schemas import StrictModel
from .workspace_api import SelectCalendar
from .calendar_sync import source_payload
from .models import CalendarSource
from .memory import DOMAIN, ActionError, audited, restore_audit_after_rollback
from .chat import report


class MicrosoftConfig(StrictModel):
    cloud: Literal['gcc','gcc_high']
    tenant_id: uuid.UUID
    client_id: uuid.UUID


def attach_microsoft_routes(app,sessions,writer,microsoft):
    def recorded(db, action, work):
        result=audited(db,'microsoft.'+action,{},work)
        report(db,'Microsoft calendar '+action+' completed.',operation='microsoft_'+action,changes=[],source_refs=[])
        db.commit()
        return result

    @app.get('/api/microsoft/status')
    def status():
        with sessions() as db:
            try:
                result=audited(db,'microsoft.credentials.status',{},microsoft.status);db.commit();return result
            except ActionError as exc:
                restore_audit_after_rollback(db);db.commit()
                return {'configured':False,'connected':False,'sharing_enabled':False,'error':str(exc)}

    @app.post('/api/microsoft/configure')
    def configure(body: MicrosoftConfig):
        with writer() as db:
            recorded(db,'configure',lambda:microsoft.configure(body.cloud,str(body.tenant_id),str(body.client_id)))
            return {'configured':True}

    @app.post('/api/microsoft/connect')
    def connect():
        with writer() as db:return recorded(db,'oauth.begin',microsoft.open_sign_in)

    @app.get('/oauth/microsoft/callback')
    def callback(request: Request):
        try:
            with writer() as db:
                state=request.query_params.get('state','')
                code=request.query_params.get('code','')
                if request.query_params.get('error') or not code:
                    recorded(db,'oauth.declined',lambda:microsoft.reject_callback(state))
                    return RedirectResponse('/?view=connections&microsoft=not_connected',status_code=303)
                recorded(db,'oauth.complete',lambda:microsoft.complete(state,code))
            return RedirectResponse('/?view=connections&microsoft=connected',status_code=303)
        except (ActionError,HTTPException):
            return RedirectResponse('/?view=connections&microsoft=not_connected',status_code=303)

    @app.get('/api/microsoft/calendars')
    def calendars():
        with writer() as db:return recorded(db,'calendars.list',microsoft.calendars)

    @app.post('/api/microsoft/calendar-sources')
    def select_calendar(body: SelectCalendar):
        with writer() as db:
            choices=audited(db,'microsoft.calendars.list',{},microsoft.calendars)
            selected=next((c for c in choices if c['id']==body.calendar_id),None)
            if not selected:raise ActionError('Choose a calendar from the connected Microsoft account.')
            source=db.scalar(select(CalendarSource).where(CalendarSource.domain_id==DOMAIN,
                CalendarSource.provider=='microsoft',CalendarSource.external_calendar_id==selected['id']))
            if source is None:
                source=CalendarSource(domain_id=DOMAIN,provider='microsoft',external_calendar_id=selected['id'],
                    account_key=selected['account_key'],provider_calendar_id=selected['provider_id'],
                    name=selected['name'],timezone=selected['timezone'])
                db.add(source)
            else:
                source.enabled=True;source.next_sync_at=None;source.error=None
            db.flush()
            result=source_payload(source)
            # No release-policy update: a new source has no approval and defaults to private.
            report(db,'Microsoft calendar selected. Sharing rules unchanged.',operation='microsoft_select',changes=[result],source_refs=[])
            db.commit();return result

    @app.post('/api/microsoft/disconnect')
    def disconnect():
        with writer() as db:
            audited(db,'microsoft.disconnect',{},microsoft.disconnect)
            for source in db.scalars(select(CalendarSource).where(CalendarSource.domain_id==DOMAIN,CalendarSource.provider=='microsoft')):
                source.enabled=False;source.sync_token=None;source.error='Microsoft disconnected; retained calendar is stale.'
            report(db,'Microsoft disconnected locally.',operation='microsoft_disconnect',changes=[],source_refs=[])
            db.commit();return {'status':'disconnected'}

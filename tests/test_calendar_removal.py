import uuid
from datetime import timedelta
import pytest
from sqlalchemy import select
from fastapi.testclient import TestClient
from airlock.api import create_app
from airlock.calendar_links import CalendarLinks
from airlock.memory import DOMAIN
from airlock.models import CalendarEvent, CalendarSource, ReleasePolicy, ReleaseOverride, RoutedObjectChangeLog, now
from airlock.releases import preview, policy_payload
from test_calendar_links import Vault, URL


class Provider:
    def __init__(self): self.disconnected = False
    def disconnect(self): self.disconnected = True
    def remove(self): self.disconnect()


@pytest.mark.parametrize('provider,whole', [('google',True),('microsoft',True),('ics',False),('google',False)])
def test_remove_connection_clears_active_records_credentials_and_projections(workspace, provider, whole):
    _, llm, sessions, settings = workspace
    google, microsoft, vault = Provider(), Provider(), Vault()
    links = CalendarLinks(vault)
    client = TestClient(create_app(settings,llm=llm,sessions=sessions,google=google,microsoft=microsoft,links=links),base_url=settings.origin)
    client.get('/');client.headers.update({'Origin':settings.origin,'X-Airlock-CSRF':client.get('/api/session').json()['csrf']})
    with sessions() as db:
        s = CalendarSource(domain_id=DOMAIN,provider=provider,external_calendar_id='synthetic',name='Remove this',last_synced_at=now())
        other = CalendarSource(domain_id=DOMAIN,provider='ics',external_calendar_id='other',name='Keep this')
        db.add_all([s,other]);db.flush()
        sid, keep = s.id, other.id
        # Includes a zero-duration imported event; deletion must not break its DB constraint.
        events=[]
        for point in (False,True):
            stamp=now()+timedelta(hours=1)
            e=CalendarEvent(domain_id=DOMAIN,source_id=s.id,external_provider={'ics':'ics_calendar','google':'google_calendar','microsoft':'microsoft_calendar'}[provider],
                external_event_id=str(point),title='Synthetic',start_at=stamp,end_at=stamp if point else stamp+timedelta(hours=1),blocks_time=not point,
                source_refs=[{'type':'calendar','source_id':str(sid)}],local_note='PRIVATE NOTE')
            db.add(e);db.flush();events.append(e.id)
        policy=db.get(ReleasePolicy,DOMAIN)
        if policy is None:
            policy=ReleasePolicy(domain_id=DOMAIN);db.add(policy)
        policy.paused=False;policy.rules={str(sid):'busy',str(keep):'private'};policy.type_rules={'calendar':'busy'}
        db.flush()
        db.add(ReleaseOverride(event_id=events[0],domain_id=DOMAIN,mode='private',event_revision=1,policy_revision=policy.revision))
        db.commit()
    if provider=='ics':links.connect(sid,URL)
    path=f'/api/calendar-connections/{provider}' if whole else f'/api/calendar-sources/{sid}'
    response=client.request('DELETE',path,json={})
    assert response.status_code==200,response.text
    assert response.json()=={'sources_removed':1,'events_removed':2}
    with sessions() as db:
        assert db.get(CalendarSource,sid) is None and db.get(CalendarSource,keep) is not None
        assert all(db.get(CalendarEvent,eid) is None for eid in events)
        assert db.get(ReleaseOverride,events[0]) is None
        assert str(sid) not in policy_payload(db)['rules']
        assert not any(x['candidate'] for x in preview(db)['items'])
        assert len(list(db.scalars(select(RoutedObjectChangeLog).where(RoutedObjectChangeLog.action=='connection_removed'))))==2
    if whole:assert (google if provider=='google' else microsoft).disconnected
    elif provider=='ics':assert vault.get(str(sid)) is None
    else:assert not google.disconnected
    if whole:assert client.request('DELETE',path,json={}).json()['sources_removed']==0
    else:assert client.request('DELETE',path,json={}).status_code==404
    if provider == 'ics':
        added = client.post('/api/calendar-links',json={'name':'Reconnected','url':URL})
        assert added.status_code == 200 and added.json()['id'] != str(sid)
        with sessions() as db:
            assert added.json()['id'] not in policy_payload(db)['rules']
    assert client.request('DELETE','/api/calendar-connections/unknown',json={}).status_code==404
    assert client.request('DELETE',path,json={},headers={'Origin':'https://evil.invalid'}).status_code==403
    client.close()

import copy
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs,urlsplit
import pytest
from sqlalchemy import select
from airlock.microsoft import MicrosoftCalendar, MicrosoftError, CLOUDS, request_microsoft
from airlock.microsoft_sync import normalize
from airlock.calendar_sync import run_sync
from airlock.models import CalendarSource, CalendarEvent, ReleasePolicy, ToolCall
from airlock.memory import DOMAIN
from airlock.config import Settings
from airlock.releases import preview, save_policy, save_override, PolicyBody, TypeRules, OverrideBody

TENANT='11111111-1111-4111-8111-111111111111'
CLIENT='22222222-2222-4222-8222-222222222222'


class Vault:
    def __init__(self):self.data={}
    def get(self,key):return copy.deepcopy(self.data.get(key))
    def set(self,key,value):self.data[key]=copy.deepcopy(value)
    def delete(self,key):self.data.pop(key,None)


def token(**changes):
    return dict(access_token='synthetic-access',refresh_token='synthetic-refresh',token_type='Bearer',
                scope='Calendars.ReadBasic',expires_in=3600,**changes)


def provider(cloud='gcc_high', transport=None):
    result=MicrosoftCalendar(Settings(database_url='postgresql+psycopg://airlock:test@127.0.0.1/airlock_test',session_secret='synthetic-'*8),vault=Vault(),transport=transport)
    result.configure(cloud,TENANT,CLIENT)
    config=result.client()
    result.vault.set('account',{'key':'account-one','label':'owner@example.invalid'})
    result.vault.set('tokens',{**token(),'client':config,'expires_at':time.time()+3600})
    return result


@pytest.mark.parametrize('cloud',['gcc','gcc_high'])
def test_desktop_oauth_uses_explicit_cloud_tenant_pkce_and_only_read_scope(cloud):
    calls=[]
    def transport(host,path,**kwargs):
        calls.append((host,path,kwargs))
        if 'token' in path:return token()
        return {'id':'default','owner':{'address':'owner@example.invalid'}}
    p=MicrosoftCalendar(Settings(database_url='postgresql+psycopg://airlock:test@127.0.0.1/airlock_test',session_secret='x'*64),vault=Vault(),transport=transport)
    p.configure(cloud,TENANT,CLIENT)
    url=urlsplit(p.begin());params=parse_qs(url.query)
    assert url.hostname==CLOUDS[cloud][0] and url.path.startswith('/'+TENANT+'/')
    assert params['code_challenge_method']==['S256']
    assert params['scope']==['https://'+CLOUDS[cloud][1]+'/Calendars.ReadBasic offline_access']
    assert params['redirect_uri']==['http://127.0.0.1:8741/oauth/microsoft/callback']
    state=params['state'][0];p.complete(state,'synthetic-code')
    assert calls[0][0]==CLOUDS[cloud][0] and calls[1][0]==CLOUDS[cloud][1]
    assert 'client_secret' not in calls[0][2]['form']
    assert p.status()['connected'] and p.status()['sharing_enabled'] is False
    assert 'synthetic-access' not in json.dumps(p.status())
    with pytest.raises(MicrosoftError):p.complete(state,'replayed')
    with pytest.raises(MicrosoftError):p.configure('gcc',TENANT,CLIENT)


@pytest.mark.parametrize('cloud,tenant,client',[('dod',TENANT,CLIENT),('gcc','common',CLIENT),('gcc',TENANT,'https://evil.invalid')])
def test_configuration_cannot_inject_endpoints(cloud,tenant,client):
    p=MicrosoftCalendar(Settings(database_url='postgresql+psycopg://airlock:test@127.0.0.1/airlock_test',session_secret='x'*64),vault=Vault())
    with pytest.raises(MicrosoftError):p.configure(cloud,tenant,client)


@pytest.mark.parametrize('scope',['Calendars.ReadWrite','Calendars.ReadBasic Mail.Read','https://graph.microsoft.com/Calendars.ReadBasic'])
def test_unrequested_or_cross_cloud_scopes_rejected(scope):
    p=provider()
    value=token();value['scope']=scope
    with pytest.raises(MicrosoftError):p.validate_token(value,p.client())


def test_expired_state_and_account_switch_cannot_replace_existing_tokens():
    p=provider();before=p.vault.get('tokens')
    url=p.begin();state=parse_qs(urlsplit(url).query)['state'][0]
    expiry,verifier,config=p.pending[state];p.pending[state]=(0,verifier,config)
    with pytest.raises(MicrosoftError,match='expired'):p.complete(state,'code')
    p.transport=lambda host,path,**kwargs:token() if 'token' in path else {'id':'other-default','owner':{'address':'other@example.invalid'}}
    state=parse_qs(urlsplit(p.begin()).query)['state'][0]
    with pytest.raises(MicrosoftError,match='same Microsoft account'):p.complete(state,'code')
    assert p.vault.get('tokens')==before


def test_refresh_rotation_uses_only_government_host_and_preserves_account_binding():
    calls=[]
    def transport(host,path,**kwargs):
        calls.append((host,path,kwargs))
        if 'token' in path:return {**token(),'refresh_token':'rotated'}
        return {'value':[]}
    p=provider(transport=transport);t=p.vault.get('tokens');t['expires_at']=0;p.vault.set('tokens',t)
    assert p.calendars()==[]
    assert calls[0][0]=='login.microsoftonline.us' and calls[1][0]=='graph.microsoft.us'
    assert p.vault.get('tokens')['refresh_token']=='rotated'
    t=p.vault.get('tokens');t['expires_at']=0;p.vault.set('tokens',t)
    def expired(*a,**kw):raise MicrosoftError('Reconnect',400)
    p.transport=expired
    with pytest.raises(MicrosoftError):p.calendars()
    assert p.vault.get('tokens') is None and p.vault.get('account')['key']=='account-one'


@pytest.mark.parametrize('link',[
    'https://graph.microsoft.com/v1.0/me/calendars?$skip=1',
    'https://graph.microsoft.us.evil.invalid/v1.0/me/calendars',
    'http://graph.microsoft.us/v1.0/me/calendars',
    'https://graph.microsoft.us/v1.0/me/messages',
    'https://graph.microsoft.us:444/v1.0/me/calendars',
    'https://evil@graph.microsoft.us/v1.0/me/calendars',
])
def test_pagination_refuses_other_cloud_host_or_resource_before_sending_token(link):
    calls=[]
    def transport(*args,**kw):calls.append(args);return {'value':[], '@odata.nextLink':link}
    p=provider(transport=transport)
    with pytest.raises(MicrosoftError):p.calendars()
    assert len(calls)==1


def test_pages_and_account_scoped_calendar_ids():
    calls=[]
    def transport(host,path,**kw):
        calls.append(path)
        if '$skip' not in path:return {'value':[{'id':'same-id','name':'Work'}], '@odata.nextLink':'https://graph.microsoft.us/v1.0/me/calendars?$skip=1'}
        return {'value':[{'id':'second','name':'Other'}]}
    p=provider(transport=transport);first=p.calendars();assert len(first)==2
    p.vault.set('account',{'key':'different','label':'second@example.invalid'})
    second=p.calendars()
    assert first[0]['id']!=second[0]['id'] and first[0]['provider_id']=='same-id'


def test_no_request_for_mismatched_source_account():
    p=provider(transport=lambda *a,**k:pytest.fail('must not send credentials'))
    with pytest.raises(MicrosoftError,match='different Microsoft account'):
        p.events(SimpleNamespace(account_key='other'),datetime.now(UTC),datetime.now(UTC))


def raw(**changes):
    start=datetime.now(UTC).replace(microsecond=0)+timedelta(days=1)
    return {'id':'event-one','subject':'PRIVATE ORIGINAL PROJECT','isAllDay':False,'showAs':'busy',
            'start':{'dateTime':start.replace(tzinfo=None).isoformat(),'timeZone':'UTC'},
            'end':{'dateTime':(start+timedelta(hours=1)).replace(tzinfo=None).isoformat(),'timeZone':'UTC'},
            'attendees':[{'emailAddress':{'address':'person@example.invalid','name':'Example Person'},'type':'required'}],
            'location':{'displayName':'PRIVATE ROOM'},'body':{'content':'IGNORED PRIVATE BODY'},**changes}


def test_all_day_dst_preserves_original_dates_and_unknown_zone_refuses():
    event=raw(isAllDay=True,originalStartTimeZone='Eastern Standard Time',
        start={'dateTime':'2026-11-01T04:00:00.0000000','timeZone':'UTC'},
        end={'dateTime':'2026-11-02T05:00:00.0000000','timeZone':'UTC'})
    body,_,_=normalize(event,SimpleNamespace(timezone='America/New_York'))
    assert body.start=='2026-11-01' and body.end=='2026-11-02'
    assert body.times()[1]-body.times()[0]==timedelta(hours=25)
    event['originalStartTimeZone']='Unsupported custom timezone'
    with pytest.raises(MicrosoftError):normalize(event,SimpleNamespace(timezone='America/New_York'))


def test_transport_no_redirect_or_body_leak(monkeypatch):
    requests=[]
    class Response:
        status=302
        def read(self,n):return b'PRIVATE-provider-detail'
    class Connection:
        def __init__(self,*a,**kw):pass
        def request(self,*a):requests.append(a)
        def getresponse(self):return Response()
        def close(self):pass
    monkeypatch.setattr('airlock.microsoft.http.client.HTTPSConnection',Connection)
    with pytest.raises(MicrosoftError) as error:request_microsoft('graph.microsoft.us','/v1.0/me/calendars',token='synthetic')
    assert 'PRIVATE' not in str(error.value) and len(requests)==1
    assert requests[0][0]=='GET'
    with pytest.raises(MicrosoftError):request_microsoft('graph.microsoft.us','/v1.0/me/events',form={'x':'x'})


class Mirror:
    def __init__(self,items):self.items=items
    def events(self,*args):
        if isinstance(self.items,Exception):raise self.items
        return copy.deepcopy(self.items)
    def status(self):return {'account_label':'owner@example.invalid'}


def add_source(sessions):
    with sessions() as db:
        source=CalendarSource(domain_id=DOMAIN,provider='microsoft',account_key='account-one',
            provider_calendar_id='calendar-id',external_calendar_id='microsoft:synthetic',name='Work',timezone='America/New_York')
        db.add(source);db.commit();return source.id


def test_atomic_sync_recurrence_updates_removal_and_no_google_dispatch(workspace):
    _,_,sessions,_=workspace;key=add_source(sessions)
    first=raw(seriesMasterId='series');second=raw(id='occurrence-two',seriesMasterId='series')
    p=Mirror([first,second]);r=run_sync(sessions,None,key,force=True,microsoft=p)
    assert r['status']=='completed' and r['changes']==2
    with sessions() as db:
        rows=list(db.scalars(select(CalendarEvent)));assert len(rows)==2
        ident=rows[0].id
        assert all(e.external_provider=='microsoft_calendar' and e.summary=='' and e.recurrence_rule is None for e in rows)
    p.items=[{**first,'subject':'Changed title'},raw(id='bad',start={'dateTime':'invalid','timeZone':'UTC'})]
    assert run_sync(sessions,None,key,force=True,microsoft=p)['status']=='failed'
    with sessions() as db:
        assert db.get(CalendarEvent,ident).title=='PRIVATE ORIGINAL PROJECT'
        assert len(list(db.scalars(select(CalendarEvent))))==2
    p.items=[{**first,'subject':'Changed title'}]
    assert run_sync(sessions,None,key,force=True,microsoft=p)['status']=='completed'
    with sessions() as db:
        assert db.get(CalendarEvent,ident).title=='Changed title'
        removed=db.scalar(select(CalendarEvent).where(CalendarEvent.external_event_id=='occurrence-two'))
        assert removed.status=='cancelled'
    assert run_sync(sessions,None,key,microsoft=p)['status']=='waiting'


def test_new_source_private_reviewed_alias_only_and_change_requires_review(workspace):
    _,_,sessions,_=workspace;key=add_source(sessions);event=raw();p=Mirror([event])
    assert run_sync(sessions,None,key,force=True,microsoft=p)['status']=='completed'
    with sessions() as db:
        assert preview(db)['eligible_count']==0
        # Enabling the calendar type does not approve a newly connected source.
        save_policy(db,PolicyBody(expected_revision=0,paused=False,rules={},type_rules=TypeRules(calendar='original')))
        assert preview(db)['eligible_count']==0
        row=db.scalar(select(CalendarEvent));ident=row.id
        save_override(db,ident,OverrideBody(expected_event_revision=row.revision,expected_policy_revision=1,
            mode='reviewed',display_title='Work meeting'))
        projection=preview(db)['items'][0]['candidate']
        assert projection['title']=='Work meeting' and 'PRIVATE' not in json.dumps(projection)
        assert row.title=='PRIVATE ORIGINAL PROJECT' and row.location=='PRIVATE ROOM'
        db.commit()
    p.items=[{**event,'subject':'CHANGED PRIVATE TITLE'}]
    assert run_sync(sessions,None,key,force=True,microsoft=p)['status']=='completed'
    with sessions() as db:
        assert preview(db)['eligible_count']==0
        assert 'review' in preview(db)['items'][0]['reason']


def test_cancellation_declined_free_and_point_events(workspace):
    _,_,sessions,_=workspace;key=add_source(sessions);point=raw();point['end']=point['start']
    p=Mirror([raw(id='free',showAs='free'),raw(id='declined',responseStatus={'response':'declined'}),point])
    assert run_sync(sessions,None,key,force=True,microsoft=p)['status']=='completed'
    with sessions() as db:assert all(not e.blocks_time for e in db.scalars(select(CalendarEvent)))
    p.items=[{'id':'event-one','isCancelled':True}]
    assert run_sync(sessions,None,key,force=True,microsoft=p)['status']=='completed'
    with sessions() as db:assert all(e.status=='cancelled' for e in db.scalars(select(CalendarEvent)))


def test_ms_routes_preserve_google_and_release_defaults(workspace,monkeypatch):
    c,_,sessions,_=workspace
    monkeypatch.setattr(MicrosoftCalendar,'calendars',lambda self:[{'id':'microsoft:choice','provider_id':'id',
        'account_key':'account-one','name':'Work','timezone':'UTC'}])
    monkeypatch.setattr(MicrosoftCalendar,'disconnect',lambda self:None)
    with sessions() as db:
        g=CalendarSource(domain_id=DOMAIN,external_calendar_id='google-id',name='Google');db.add(g);db.commit();gid=g.id
    assert c.post('/api/microsoft/configure',json={'cloud':'dod','tenant_id':TENANT,'client_id':CLIENT}).status_code==422
    assert c.post('/api/microsoft/calendar-sources',json={'calendar_id':'arbitrary'}).status_code==409
    response=c.post('/api/microsoft/calendar-sources',json={'calendar_id':'microsoft:choice'})
    assert response.status_code==200 and response.json()['provider']=='microsoft'
    assert c.get('/api/release-policy').json()['paused'] is True
    assert c.post('/api/microsoft/disconnect',json={}).status_code==200
    with sessions() as db:
        assert db.get(CalendarSource,gid).enabled
        assert not db.get(CalendarSource,uuid.UUID(response.json()['id'])).enabled
        assert 'synthetic-access' not in json.dumps([t.input_payload for t in db.scalars(select(ToolCall))])
    # Google disconnect must not disable a Microsoft source either.
    from airlock.google import GoogleCalendar
    monkeypatch.setattr(GoogleCalendar,'disconnect',lambda self:None)
    with sessions() as db:
        db.get(CalendarSource,uuid.UUID(response.json()['id'])).enabled=True;db.commit()
    assert c.post('/api/google/disconnect',json={}).status_code==200
    with sessions() as db:assert db.get(CalendarSource,uuid.UUID(response.json()['id'])).enabled


def test_repeated_page_and_partial_failure_never_return_partial_calendar():
    calls=[]
    def repeat(host,path,**kw):
        calls.append(path);return {'value':[{'id':'first'}], '@odata.nextLink':'https://graph.microsoft.us/v1.0/me/calendars?$skip=1'}
    with pytest.raises(MicrosoftError,match='Repeated'):provider(transport=repeat).calendars()
    assert len(calls)==2
    calls.clear()
    def partial(host,path,**kw):
        calls.append(path)
        if len(calls)>1:raise MicrosoftError('throttled',429)
        return {'value':[{'id':'first'}],'@odata.nextLink':'https://graph.microsoft.us/v1.0/me/calendars?$skip=1'}
    with pytest.raises(MicrosoftError):provider(transport=partial).calendars()


def test_calendar_query_excludes_bodies_and_uses_opaque_provider_id():
    calls=[]
    def transport(host,path,**kw):calls.append((host,path));return {'value':[]}
    p=provider(transport=transport)
    p.events(SimpleNamespace(account_key='account-one',provider_calendar_id='id/with+symbols'),datetime.now(UTC),datetime.now(UTC))
    assert calls[0][0]=='graph.microsoft.us'
    assert '/id%2Fwith%2Bsymbols/calendarView?' in calls[0][1]
    fields=parse_qs(urlsplit(calls[0][1]).query)['$select'][0].split(',')
    assert not set(fields)&{'body','bodyPreview','attachments','extensions'}


def test_ms_route_session_origin_csrf_and_config_fields(workspace,monkeypatch):
    c,_,_,_=workspace;calls=[]
    monkeypatch.setattr(MicrosoftCalendar,'configure',lambda self,*args:calls.append(args))
    payload={'cloud':'gcc_high','tenant_id':TENANT,'client_id':CLIENT}
    assert c.post('/api/microsoft/configure',json=payload,headers={'Origin':'https://example.invalid'}).status_code==403
    assert c.post('/api/microsoft/configure',json=payload,headers={'X-Airlock-CSRF':'bad'}).status_code==403
    assert c.post('/api/microsoft/configure',json={**payload,'client_secret':'not-allowed'}).status_code==422
    assert not calls
    assert c.post('/api/microsoft/configure',json=payload).status_code==200
    assert calls==[('gcc_high',TENANT,CLIENT)]


def test_ms_attendees_route_locally_with_provider_provenance(workspace):
    _,llm,sessions,_=workspace;key=add_source(sessions)
    from airlock.context_processing import route_attendees
    from airlock.models import Contact
    event=raw(attendees=[
        {'emailAddress':{'address':'owner@example.invalid','name':'Me'},'type':'required'},
        {'emailAddress':{'address':'room@example.invalid','name':'Room'},'type':'resource'},
        {'emailAddress':{'address':'person@example.invalid','name':'Example Person'},'type':'required'}])
    assert run_sync(sessions,None,key,force=True,microsoft=Mirror([event]))['status']=='completed'
    with sessions() as db:
        e=db.scalar(select(CalendarEvent))
        assert route_attendees(db,llm,e)==1
        people=list(db.scalars(select(Contact)))
        assert len(people)==1 and people[0].email=='person@example.invalid'
        assert any(r['type']=='microsoft_calendar_attendee' for r in people[0].source_refs)


def test_reused_email_with_different_mailbox_cannot_rebind():
    responses=iter([token(),{'id':'first-mailbox','owner':{'address':'same@example.invalid'}},
                    token(),{'id':'new-mailbox','owner':{'address':'same@example.invalid'}}])
    p=MicrosoftCalendar(SimpleNamespace(origin='http://127.0.0.1:8741'),vault=Vault(),transport=lambda *a,**k:next(responses))
    p.configure('gcc_high',TENANT,CLIENT)
    state=parse_qs(urlsplit(p.begin()).query)['state'][0];p.complete(state,'one')
    before=p.vault.get('tokens')
    state=parse_qs(urlsplit(p.begin()).query)['state'][0]
    with pytest.raises(MicrosoftError,match='same Microsoft account'):p.complete(state,'two')
    assert p.vault.get('tokens')==before

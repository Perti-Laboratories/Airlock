import json
import uuid
from datetime import timedelta
import pytest
from airlock_contracts import CalendarProjection, ContextProjection, RecordRules, filter_records, project_attendees
from airlock.models import CalendarEvent, ExchangeState, now
from airlock.memory import DOMAIN
from airlock.exchange import content
from airlock.ics_parser import decode
from test_calendar_links import calendar as ics, BASE, FIRST, LAST
from test_exchange_workspace import exchange, calendar, feed
from test_record_exchange import source_items, send

PEOPLE=[{'name':'Alex Example','email':'alex@example.test'}]


def save(c, level='attendees', source='attendees', paused=False, ack=True):
    p=c.get('/api/release-policy').json()
    return c.put('/api/release-policy',json={'expected_revision':p['revision'],'paused':paused,
        'rules':{'local':source},'type_rules':{'calendar':level},'acknowledge_titles':True,'acknowledge_attendees':ack})


def test_ics_attendees_are_minimal_bounded_and_do_not_follow_urls():
    raw=ics(BASE+'\r\nATTENDEE;CN=Alex Example;ROLE=CHAIR;PARTSTAT=ACCEPTED:mailto:alex@example.test'
        '\r\nATTENDEE;CN=Duplicate:mailto:ALEX@example.test\r\nATTENDEE;CN=Private room;CUTYPE=RESOURCE:mailto:room@example.test'
        '\r\nATTENDEE;CN=PRIVATE:https://private.invalid/credential\r\nORGANIZER:mailto:owner@example.test'
        '\r\nDESCRIPTION:PRIVATE BODY\r\nLOCATION:PRIVATE ROOM')
    rows=decode(raw,'UTC',FIRST,LAST)
    assert rows[0]['attendees']==PEOPLE
    assert all(s not in json.dumps(rows) for s in ['PRIVATE','owner@example','PARTSTAT','ACCEPTED','CHAIR'])
    assert len(project_attendees([{'email':f'p{i}@example.test'} for i in range(101)]))==100
    assert project_attendees([{'email':'valid@example.test','name':{'secret':'PRIVATE'}}])==[]


def test_contract_strips_people_at_lower_levels_and_keeps_legacy_wire_shape():
    item=CalendarProjection(**source_items()[0],attendees=PEOPLE)
    for level in ['busy','original']:
        lowered=filter_records([item],RecordRules(calendar=level))[0]
        assert 'attendees' not in lowered.model_dump(mode='json')
        assert 'alex@example.test' not in lowered.model_dump_json()
    assert filter_records([item],RecordRules())==[]
    assert filter_records([item],RecordRules(calendar='attendees'))==[item]
    for bad in [[{'email':'alex@example.test','name':'Alex','notes':'PRIVATE'}],PEOPLE*101]:
        with pytest.raises(ValueError): CalendarProjection(**source_items()[0],attendees=bad)
    with pytest.raises(ValueError):
        ContextProjection(**{**source_items()[0],'kind':'context','busy':False,'context_type':'routine','scheduling_effect':'prefer','attendees':PEOPLE})


def test_opt_in_both_gates_preview_release_return_and_downgrade(exchange):
    c,sessions,receiver,config,wire,tick=exchange
    _,ident=calendar(c)
    with sessions() as db:
        db.get(CalendarEvent,uuid.UUID(ident)).attendees=[{**PEOPLE[0],'notes':'PRIVATE','status':'accepted'}];db.commit()
    assert receiver.get('/v1/capabilities').status_code==401
    assert receiver.get('/v1/capabilities',headers={'Authorization':'Bearer '+config['harness_token']}).status_code==401
    assert save(c,ack=False).status_code==409
    for level,source in [('original','original'),('attendees','original'),('original','attendees'),('busy','attendees')]:
        assert save(c,level,source).status_code==200
        tick();assert 'alex@example.test' not in json.dumps(feed(receiver,config))
    assert save(c).status_code==200
    preview=c.get('/api/release-preview').json()['items'][0]['candidate']
    assert preview['attendees']==PEOPLE and 'notes' not in preview
    tick();item=feed(receiver,config)['items'][0]
    assert item['attendees']==PEOPLE
    assert all(k not in item for k in ['summary','location','source_id'])
    original_id=item['export_id']
    incoming=source_items()[:1];incoming[0]['attendees']=PEOPLE
    assert send(receiver,config,incoming).status_code==200;tick()
    window={'start':now().isoformat(),'end':(now()+timedelta(days=3)).isoformat()}
    assert any(e.get('attendees')==PEOPLE and e.get('read_only') for e in c.get('/api/calendar',params=window).json()['events'])
    with sessions() as db: assert len(content(db)['items'])==1  # incoming attendees never echo
    assert save(c,'original','original').status_code==200
    assert not any(e.get('read_only') for e in c.get('/api/calendar',params=window).json()['events'])
    tick();item=feed(receiver,config)['items'][0]
    assert item['export_id']==original_id and 'attendees' not in item
    assert save(c,paused=True).status_code==200;tick()
    assert feed(receiver,config)['items']==[]


def test_old_connector_never_receives_attendee_fields(exchange):
    c,sessions,receiver,config,wire,tick=exchange
    calendar(c);assert save(c).status_code==200
    request=wire.request;calls=[]
    def legacy(method,path,body=None):
        calls.append(path)
        if path=='/v1/capabilities':return {}
        return request(method,path,body)
    wire.request=legacy;tick()
    assert '/v1/releases' not in calls
    with sessions() as db:assert 'updated connector' in db.get(ExchangeState,DOMAIN).error
    assert save(c,'original','original').status_code==200
    tick();assert len(feed(receiver,config)['items'])==1
    # Withdrawal remains possible even with the new tier saved against an older receiver.
    assert save(c,paused=True).status_code==200
    tick();assert feed(receiver,config)['items']==[]

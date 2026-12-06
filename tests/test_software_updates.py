"""Local maintenance cannot accept remote code or skip release/backup guards."""
from pathlib import Path
from types import SimpleNamespace
import json
import plistlib
import subprocess
import pytest
from airlock import software_updates as su
from airlock.memory import ActionError
from test_work_laptop_update import checkout, trusted_updater
from test_work_laptop_package import script


def test_release_changed_since_click_stops_before_backup(tmp_path):
    work=checkout(tmp_path); updater=trusted_updater(work)
    with pytest.raises(SystemExit,match='release changed'):
        updater.update(work,tmp_path/'absent',tmp_path/'backups',expected_target='0'*40)
    assert not (work/'next.txt').exists() and not (tmp_path/'backups').exists()


def test_lock_serializes_cli_and_ui_operations(tmp_path):
    with su.operation_lock(tmp_path):
        with pytest.raises(ActionError,match='already running'):
            with su.operation_lock(tmp_path):pass
    with su.operation_lock(tmp_path):pass


def controller(tmp_path,monkeypatch):
    instance=su.SoftwareUpdates(SimpleNamespace(),tmp_path)
    monkeypatch.setattr(instance,'supported',lambda:True)
    monkeypatch.setattr(su,'updater',lambda root:SimpleNamespace(verify_origin=lambda root:None))
    return instance


def test_status_hides_internal_fields_and_recovers_interrupted_job(tmp_path,monkeypatch):
    instance=controller(tmp_path,monkeypatch)
    su.write_state(tmp_path,state='installing',pid=99999999,private='secret',message='Installing')
    def gone(*args):raise ProcessLookupError()
    monkeypatch.setattr(su.os,'kill',gone)
    status=instance.status()
    assert status['state']=='failed' and 'private' not in status and 'pid' not in status
    assert (tmp_path/'data/update-status.json').stat().st_mode & 0o777==0o600


@pytest.mark.parametrize('action,expected',[('shell',None),('install','b'*40),('install',None)])
def test_unreviewed_or_arbitrary_action_never_launches(tmp_path,monkeypatch,action,expected):
    instance=controller(tmp_path,monkeypatch)
    su.write_state(tmp_path,state='available',target='a'*40)
    def never(*args,**kwargs):pytest.fail('must not execute')
    monkeypatch.setattr(su.subprocess,'run',never)
    with pytest.raises(ActionError):instance.launch(action,expected)


def test_launch_uses_fixed_detached_job_with_only_reviewed_revision(tmp_path,monkeypatch):
    instance=controller(tmp_path,monkeypatch);calls=[]
    su.write_state(tmp_path,state='available',target='a'*40)
    def run(command,**kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=1 if command[1]=='print' else 0,stdout='')
    monkeypatch.setattr(su.subprocess,'run',run)
    assert instance.launch('install','a'*40)['state']=='queued'
    config=plistlib.loads((tmp_path/'data/update-job.plist').read_bytes())
    assert config['ProgramArguments']==[str(tmp_path/'.venv/bin/python'),str(tmp_path/'scripts/ui_update_runner.py'),'install','a'*40]
    assert config['Label']!='io.perti.airlock' and config['KeepAlive'] is False
    assert set(config['EnvironmentVariables'])=={'PATH'}
    assert calls[-1][1]=='bootstrap'
    with pytest.raises(ActionError,match='already running'):instance.launch('check')


def test_job_from_other_install_is_never_stopped(tmp_path,monkeypatch):
    instance=controller(tmp_path,monkeypatch);calls=[]
    def run(command,**kwargs):calls.append(command);return SimpleNamespace(returncode=0,stdout='/other/scripts/ui_update_runner.py')
    monkeypatch.setattr(su.subprocess,'run',run)
    with pytest.raises(ActionError,match='another installation'):instance.launch('check')
    assert len(calls)==1 and calls[0][1]=='print'


def test_launch_failure_is_visible_and_redacted(tmp_path,monkeypatch):
    instance=controller(tmp_path,monkeypatch)
    def run(command,**kwargs):
        if command[1]=='bootstrap':raise subprocess.CalledProcessError(1,command,stderr='PRIVATE')
        return SimpleNamespace(returncode=1,stdout='')
    monkeypatch.setattr(su.subprocess,'run',run)
    with pytest.raises(ActionError):instance.launch('check')
    assert instance.status()['state']=='failed' and 'PRIVATE' not in json.dumps(instance.status())


def test_runner_pins_install_and_persists_result(tmp_path,monkeypatch):
    runner=script('ui_update_runner');monkeypatch.setattr(runner,'ROOT',tmp_path);calls=[]
    monkeypatch.setattr(runner,'updater',lambda root:SimpleNamespace(update=lambda *args,**kw:calls.append(kw)))
    runner.perform('install','a'*40)
    assert calls==[{'expected_target':'a'*40}]
    assert su.read_state(tmp_path)['state']=='complete'


def test_runner_failure_cannot_claim_success(tmp_path,monkeypatch):
    runner=script('ui_update_runner');monkeypatch.setattr(runner,'ROOT',tmp_path)
    def fail(*args,**kwargs):raise SystemExit('Backup failed')
    monkeypatch.setattr(runner,'updater',lambda root:SimpleNamespace(update=fail))
    with pytest.raises(SystemExit):runner.perform('install','a'*40)
    assert su.read_state(tmp_path)['state']=='failed'


def test_update_endpoints_require_session_csrf_and_strict_fields(workspace,monkeypatch):
    client,_,sessions,settings=workspace;calls=[]
    monkeypatch.setattr(su.SoftwareUpdates,'launch',lambda self,*args:calls.append(args) or {'state':'queued'})
    endpoint='/api/software-updates/install';body={'expected_commit':'a'*40}
    assert client.post(endpoint,json=body,headers={'Origin':'https://untrusted.invalid'}).status_code==403
    assert client.post(endpoint,json=body,headers={'X-Airlock-CSRF':'bad'}).status_code==403
    assert client.post(endpoint,json={**body,'command':'evil'}).status_code==422
    assert client.post(endpoint,json={'expected_commit':'not-a-hash'}).status_code==422
    assert calls==[]
    response=client.post(endpoint,json=body)
    assert response.status_code==200 and response.json()['report_id']
    assert calls==[('install','a'*40)]
    assert client.post('/api/software-updates/check',json={'url':'https://evil.invalid'}).status_code==422

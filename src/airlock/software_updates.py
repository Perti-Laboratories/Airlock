"""Local-user initiated release maintenance. Never accepts commands or repository URLs."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from . import __version__
from .memory import ActionError

BUSY={'queued','checking','installing'}
LABEL='io.perti.airlock.update'


def read_state(root):
    try:return json.loads((root/'data/update-status.json').read_text())
    except (OSError,ValueError):return {'state':'idle'}


def write_state(root, **value):
    folder=root/'data';folder.mkdir(mode=0o700,exist_ok=True)
    path=folder/'update-status.json';temp=folder/('update-'+uuid.uuid4().hex+'.tmp')
    with temp.open('x') as out:
        os.chmod(temp,0o600);json.dump({**value,'updated_at':time.time()},out)
    temp.replace(path)


@contextmanager
def operation_lock(root):
    (root/'data').mkdir(mode=0o700,exist_ok=True)
    with (root/'data/update.lock').open('a') as handle:
        os.chmod(handle.name,0o600)
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ActionError('An update operation is already running.') from None
        try:yield
        finally:fcntl.flock(handle,fcntl.LOCK_UN)


def updater(root):
    spec=importlib.util.spec_from_file_location('airlock_release_updater',root/'scripts/update_work_laptop.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


class SoftwareUpdates:
    def __init__(self,settings,root=None):
        self.settings=settings;self.root=(root or Path.cwd()).resolve()

    def supported(self):
        if sys.platform!='darwin':return False
        if not all((self.root/p).exists() for p in ('.git','.env','.venv/bin/python','scripts/ui_update_runner.py')):return False
        try:
            from .config import Settings
            installed=Settings(_env_file=self.root/'.env')
            return installed.database_url==self.settings.database_url and installed.port==self.settings.port
        except Exception:return False

    def status(self):
        if not self.supported():return {'supported':False,'state':'unavailable','version':__version__,'message':'Updates require an installed macOS work-pilot checkout.'}
        data=read_state(self.root)
        if data.get('state') in BUSY:
            pid=data.get('pid')
            alive=True
            if pid:
                try:os.kill(pid,0)
                except ProcessLookupError:alive=False
            if (pid and not alive) or (not pid and time.time()-data.get('updated_at',0)>90):
                data={**data,'state':'failed','message':'Update interrupted. Keep your data and backup; inspect data/update.log before retrying.'}
        # Never expose raw command output, environment, paths or exception tracebacks.
        return {'supported':True,'version':__version__,**{k:v for k,v in data.items() if k in ('state','message','target','available_version','updated_at')}}

    def launch(self,action,expected=None):
        if action not in ('check','install') or not self.supported():raise ActionError('This installation cannot run UI updates.')
        with operation_lock(self.root):
            status=self.status()
            if status.get('state') in BUSY:raise ActionError('An update operation is already running.')
            if action=='install' and (status.get('state')!='available' or expected!=status.get('target')):
                raise ActionError('Check for updates again before installing.')
            module=updater(self.root)
            try:module.verify_origin(self.root)
            except (SystemExit, OSError, subprocess.SubprocessError):
                raise ActionError('Cannot verify the official release repository. No update was started.') from None
            path=self.root/'data/update-job.plist';log=self.root/'data/update.log'
            env={'PATH':os.environ.get('PATH','/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin')}
            command=[str(self.root/'.venv/bin/python'),str(self.root/'scripts/ui_update_runner.py'),action]
            if action=='install':command.append(expected)
            plist={'Label':LABEL,'ProgramArguments':command,'WorkingDirectory':str(self.root),'RunAtLoad':True,
                'KeepAlive':False,'EnvironmentVariables':env,'StandardOutPath':str(log),'StandardErrorPath':str(log)}
            # Separate launchd job survives stopping/restarting the main application job.
            existing=subprocess.run(['launchctl','print',f'gui/{os.getuid()}/{LABEL}'],capture_output=True,text=True,timeout=10)
            if existing.returncode==0:
                if str(self.root/'scripts/ui_update_runner.py') not in existing.stdout:
                    raise ActionError('An updater belongs to another installation.')
                subprocess.run(['launchctl','bootout',f'gui/{os.getuid()}/{LABEL}'],check=True,capture_output=True,timeout=10)
            path.write_bytes(plistlib.dumps(plist));path.chmod(0o600)
            log.touch(mode=0o600,exist_ok=True);log.chmod(0o600)
            write_state(self.root,state='queued',message='Starting update check…' if action=='check' else 'Preparing backup and update…')
            try:subprocess.run(['launchctl','bootstrap',f'gui/{os.getuid()}',str(path)],check=True,capture_output=True,timeout=10)
            except Exception:
                write_state(self.root,state='failed',message='Could not start the updater. Check data/update.log.')
                raise ActionError('Could not start the updater.') from None
        return self.status()

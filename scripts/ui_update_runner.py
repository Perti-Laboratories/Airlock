"""Fixed-action launchd worker, separate from the application it can restart."""
import os
from pathlib import Path
import sys
import time
import tomllib
from contextlib import ExitStack

ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
from airlock.software_updates import operation_lock,write_state,updater
from airlock.memory import ActionError


def main():
    os.umask(0o077)
    action=sys.argv[1] if len(sys.argv)>1 else ''
    if action not in ('check','install'):raise SystemExit('Invalid update action.')
    # The launching request briefly holds the same lock through launchctl bootstrap.
    with ExitStack() as stack:
        for attempt in range(50):
            try:
                stack.enter_context(operation_lock(ROOT))
                break
            except ActionError:
                if attempt==49:raise
                time.sleep(.1)
        perform(action,sys.argv[2] if len(sys.argv)==3 else None)


def perform(action,expected):
    write_state(ROOT,state='checking' if action=='check' else 'installing',pid=os.getpid(),
        message='Checking work-pilot…' if action=='check' else 'Backing up, installing and restarting…')
    try:
        module=updater(ROOT);plist=Path.home()/'Library/LaunchAgents/io.perti.airlock.plist'
        if action=='check':
            current,target,_=module.plan(ROOT,plist)
            version=tomllib.loads(module.git(ROOT,'show',target+':pyproject.toml'))['project']['version']
            write_state(ROOT,state='current' if current==target else 'available',target=target,available_version=version,
                message='You are up to date.' if current==target else f'Version {version} is ready to install.')
        else:
            if not expected or len(expected)!=40 or any(c not in '0123456789abcdef' for c in expected):raise ValueError('Invalid release revision.')
            module.update(ROOT,plist,ROOT/'data/backups',expected_target=expected)
            write_state(ROOT,state='complete',message='Update complete. Reload Airlock to use the new version.')
    except BaseException as exc:
        print(str(exc),flush=True)
        write_state(ROOT,state='failed',message='Update stopped. Keep your data and backup. Details are in data/update.log.')
        raise


if __name__=='__main__':main()

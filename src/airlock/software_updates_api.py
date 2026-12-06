"""Same-origin, session/CSRF-protected local maintenance endpoints."""
from pydantic import Field
from .schemas import StrictModel
from .software_updates import SoftwareUpdates
from .memory import audited
from .chat import report


class CheckUpdate(StrictModel):
    pass


class InstallUpdate(StrictModel):
    expected_commit: str = Field(pattern=r'^[0-9a-f]{40}$')


def attach_update_routes(app, settings, writer):
    updates = SoftwareUpdates(settings)

    @app.get('/api/software-updates')
    def status():
        return updates.status()

    def start(action, expected=None):
        # Commit the request audit before a detached worker can stop this process.
        with writer() as db:
            audited(db, 'software_update.request', {'action':action, 'revision':expected},
                    lambda:{'status':'requested'})
            record = report(db, 'Software update '+action+' requested.', operation='software_update_'+action,
                            changes=[], source_refs=[])
            ident = str(record.id)
            db.commit()
        return {**updates.launch(action, expected), 'report_id':ident}

    @app.post('/api/software-updates/check')
    def check(body: CheckUpdate):
        return start('check')

    @app.post('/api/software-updates/install')
    def install(body: InstallUpdate):
        return start('install', body.expected_commit)

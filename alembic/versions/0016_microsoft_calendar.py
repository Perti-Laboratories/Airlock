"""Separate Microsoft and Google source ownership without changing existing identities."""
from alembic import op
import sqlalchemy as sa
revision = '0016'
down_revision = '0015'
branch_labels = depends_on = None


def upgrade():
    op.add_column('calendar_sources',sa.Column('provider',sa.String(40),nullable=False,server_default='google'))
    op.add_column('calendar_sources',sa.Column('account_key',sa.String(64)))
    op.add_column('calendar_sources',sa.Column('provider_calendar_id',sa.Text()))
    op.drop_constraint('event_time_order','calendar_events',type_='check')
    op.create_check_constraint('event_time_order','calendar_events',
        "end_at > start_at OR (end_at = start_at AND source_id IS NOT NULL "
        "AND external_provider IS NOT NULL AND external_provider IN ('google_calendar','microsoft_calendar') "
        "AND external_event_id IS NOT NULL AND NOT all_day AND NOT blocks_time AND recurrence_rule IS NULL)")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM calendar_sources WHERE provider='microsoft')")):
        raise RuntimeError('Microsoft sources must be deliberately removed before downgrade; no data was deleted.')
    op.drop_constraint('event_time_order','calendar_events',type_='check')
    op.create_check_constraint('event_time_order','calendar_events',
        "end_at > start_at OR (end_at = start_at AND source_id IS NOT NULL "
        "AND external_provider IS NOT DISTINCT FROM 'google_calendar' "
        "AND external_event_id IS NOT NULL AND NOT all_day AND NOT blocks_time AND recurrence_rule IS NULL)")
    for name in ('provider_calendar_id','account_key','provider'):op.drop_column('calendar_sources',name)

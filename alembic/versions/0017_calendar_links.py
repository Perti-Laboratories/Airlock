"""Permit nonblocking point events from read-only ICS subscriptions."""
from alembic import op
import sqlalchemy as sa
revision = '0017'
down_revision = '0016'
branch_labels = depends_on = None


def constraint(providers):
    op.drop_constraint('event_time_order','calendar_events',type_='check')
    op.create_check_constraint('event_time_order','calendar_events',
        "end_at > start_at OR (end_at = start_at AND source_id IS NOT NULL "
        "AND external_provider IS NOT NULL AND external_provider IN ("+providers+") "
        "AND external_event_id IS NOT NULL AND NOT all_day AND NOT blocks_time AND recurrence_rule IS NULL)")


def upgrade():
    constraint("'google_calendar','microsoft_calendar','ics_calendar'")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM calendar_sources WHERE provider='ics')")):
        raise RuntimeError('Remove calendar-link sources deliberately before downgrade; no data was deleted.')
    constraint("'google_calendar','microsoft_calendar'")

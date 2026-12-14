"""Record one Gmail draft per posting and preserve cross-channel holds."""

from alembic import op
import sqlalchemy as sa

revision = "0032_gmail_drafts"
down_revision = "0031_repository_sources"
branch_labels = None
depends_on = None

_CHANNELS = "channel IN ('LEVER', 'GMAIL', 'BROWSER', 'MANUAL', 'SIMULATION'"
_STATES = ("state IN ('RESERVED', 'WRITE_INTENT', 'CONFIRMATION_UNKNOWN', 'TRANSPORT_ACCEPTED', "
           "'CONFIRMED', 'ATTESTED', 'PROVEN_NOT_SENT', 'SIMULATED'")


def _constraints(*, draft: bool):
    with op.batch_alter_table("delivery_attempts") as table:
        table.drop_constraint("ck_delivery_channel", type_="check")
        table.drop_constraint("ck_delivery_state", type_="check")
        table.create_check_constraint("ck_delivery_channel", _CHANNELS + (", 'GMAIL_DRAFT')" if draft else ")"))
        table.create_check_constraint("ck_delivery_state", _STATES + (", 'DRAFT_READY', 'DRAFT_OUTCOME_UNKNOWN')" if draft else ")"))


def upgrade():
    _constraints(draft=True)
    op.create_table(
        "gmail_drafts",
        sa.Column("posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("submission_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("attempt_id", sa.String(36), sa.ForeignKey("delivery_attempts.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("recipient", sa.String(254), nullable=False),
        sa.Column("message_sha256", sa.String(64), nullable=False),
        sa.Column("resume_sha256", sa.String(64), nullable=False),
        sa.Column("cover_letter_sha256", sa.String(64), nullable=False),
        sa.Column("connection_sha256", sa.String(64), nullable=False),
        sa.Column("provider_draft_id", sa.String(256)),
        sa.Column("error_code", sa.String(100)),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM delivery_attempts WHERE channel = 'GMAIL_DRAFT'")):
        raise RuntimeError("Back up and restore with a compatible app to preserve Gmail draft holds.")
    op.drop_table("gmail_drafts")
    _constraints(draft=False)

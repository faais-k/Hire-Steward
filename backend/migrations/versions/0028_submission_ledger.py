"""Preserve channel history and add one durable submission ledger."""

from datetime import datetime
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5

from alembic import op
import sqlalchemy as sa

revision = "0028_submission_ledger"
down_revision = "0027_source_identity"
branch_labels = None
depends_on = None


def _id(key):
    return str(uuid5(NAMESPACE_URL, "hire-steward:ledger:" + key))


def _digest(value):
    return sha256(value.encode()).hexdigest()


def upgrade():
    intents = op.create_table(
        "submission_intents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), nullable=False),
        sa.Column("canonical_job_id", sa.String(36), nullable=False),
        sa.ForeignKeyConstraint(["canonical_job_id", "workspace_id"], ["canonical_jobs.id", "canonical_jobs.workspace_id"],
                                name="fk_submission_intent_workspace", ondelete="RESTRICT"),
        sa.UniqueConstraint("workspace_id", "canonical_job_id", name="uq_submission_intent_canonical"),
    )
    attempts = op.create_table(
        "delivery_attempts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("intent_id", sa.String(36), sa.ForeignKey("submission_intents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("application_id", sa.String(36), sa.ForeignKey("tracked_applications.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("submission_plans.id", ondelete="RESTRICT")),
        sa.Column("source_ref", sa.String(120), nullable=False, unique=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("revisioned", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.Column("permit_expires_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("channel IN ('LEVER', 'GMAIL', 'BROWSER', 'MANUAL', 'SIMULATION')", name="ck_delivery_channel"),
        sa.CheckConstraint("state IN ('RESERVED', 'WRITE_INTENT', 'CONFIRMATION_UNKNOWN', 'TRANSPORT_ACCEPTED', "
                           "'CONFIRMED', 'ATTESTED', 'PROVEN_NOT_SENT', 'SIMULATED')", name="ck_delivery_state"),
    )
    for name in ("intent", "application", "posting"):
        op.create_index(f"ix_delivery_{name}", "delivery_attempts", [f"{name}_id"])
    active = sa.text("state IN ('RESERVED', 'WRITE_INTENT') AND revisioned")
    op.create_index("uq_delivery_active_intent", "delivery_attempts", ["intent_id"], unique=True,
                    postgresql_where=active, sqlite_where=active)
    op.create_table(
        "delivery_action_grants",
        sa.Column("attempt_id", sa.String(36), sa.ForeignKey("delivery_attempts.id", ondelete="RESTRICT"), primary_key=True),
        *[sa.Column(name, sa.String(64), nullable=False) for name in (
            "packet_sha256", "reviewed_sha256", "destination_sha256", "attachment_sha256",
        )],
        sa.Column("tracker_version", sa.Integer(), nullable=False),
        sa.Column("contract", sa.String(32), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("expires_at >= issued_at", name="ck_delivery_grant_window"),
    )
    receipts = op.create_table(
        "delivery_receipts",
        sa.Column("attempt_id", sa.String(36), sa.ForeignKey("delivery_attempts.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("proof_kind", sa.String(24), nullable=False),
        sa.Column("scope_sha256", sa.String(64), nullable=False),
        sa.Column("external_id_sha256", sa.String(64)),
        sa.Column("proof_sha256", sa.String(64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("proof_kind", "scope_sha256", "external_id_sha256", name="uq_delivery_receipt_scope"),
        sa.CheckConstraint("proof_kind IN ('PROVIDER_CONFIRMED', 'TRANSPORT_ACCEPTED', 'CANDIDATE_ATTESTED', "
                           "'SIMULATION')", name="ck_delivery_receipt_kind"),
    )
    _backfill(intents, attempts, receipts)


def _backfill(intents, attempts, receipts):
    conn = op.get_bind()
    conn.execute(sa.text("""
        INSERT INTO canonical_jobs (id, workspace_id)
        SELECT p.id, w.id FROM job_postings p CROSS JOIN workspace_identity w WHERE w.singleton = 1
        AND NOT EXISTS (SELECT 1 FROM job_identity_aliases a WHERE a.posting_id = p.id)
        AND NOT EXISTS (SELECT 1 FROM canonical_jobs c WHERE c.id = p.id)
    """))
    conn.execute(sa.text("""
        INSERT INTO job_identity_aliases (posting_id, workspace_id, canonical_job_id, state, witness_hash)
        SELECT p.id, c.workspace_id, c.id, 'UNRESOLVED', p.current_raw_hash FROM job_postings p
        JOIN canonical_jobs c ON c.id = p.id
        WHERE NOT EXISTS (SELECT 1 FROM job_identity_aliases a WHERE a.posting_id = p.id)
    """))
    seen_intents = set()
    seen_receipts = set()

    def insert(row, channel, state, kind=None, scope="", external=None, proof=None):
        canonical = row["canonical_job_id"]
        intent_id = _id(canonical)
        if intent_id not in seen_intents:
            conn.execute(intents.insert().values(id=intent_id, canonical_job_id=canonical, workspace_id=row["workspace_id"]))
            seen_intents.add(intent_id)
        ref = f"legacy:{channel}:{row['id']}"
        attempt_id = _id(ref)
        key = (kind, _digest(scope), _digest(external) if external else None)
        created = row["created_at"]
        settled = row["settled_at"]
        created = datetime.fromisoformat(created) if isinstance(created, str) else created
        settled = datetime.fromisoformat(settled) if isinstance(settled, str) else settled
        if key[2] is not None and key in seen_receipts:
            state, kind = "CONFIRMATION_UNKNOWN", None
        conn.execute(attempts.insert().values(
            id=attempt_id, intent_id=intent_id, channel=channel, state=state, source_ref=ref,
            posting_id=row["posting_id"], application_id=row["application_id"], plan_id=row["plan_id"], revisioned=False,
            created_at=created, settled_at=settled,
        ))
        if kind:
            conn.execute(receipts.insert().values(attempt_id=attempt_id, proof_kind=kind, scope_sha256=key[1],
                                                   external_id_sha256=key[2], proof_sha256=proof or _digest(external or ref),
                                                   received_at=settled or created))
            seen_receipts.add(key)

    for channel, table, external, scope, proof in (
        ("LEVER", "lever_dispatches", "d.provider_application_id", "p.employer_handle", "NULL"),
        ("GMAIL", "gmail_dispatches", "d.provider_message_id", "'legacy-account'", "NULL"),
        ("BROWSER", "browser_dispatches", "d.provider_application_id", "d.destination", "d.receipt_sha256"),
    ):
        rows = conn.execute(sa.text(f"""
            SELECT d.id, d.status, d.posting_id, d.plan_id, p.application_id, a.canonical_job_id, a.workspace_id,
                   d.created_at, d.completed_at AS settled_at, {external} AS external, {scope} AS scope, {proof} AS proof
            FROM {table} d JOIN submission_plans p ON p.id = d.plan_id
            JOIN job_identity_aliases a ON a.posting_id = d.posting_id ORDER BY d.id
        """)).mappings().all()
        for row in rows:
            if row["status"] == "CONFIRMED" and row["external"]:
                insert(row, channel, "CONFIRMED", "PROVIDER_CONFIRMED", f"{channel}:{row['scope']}", row["external"], row["proof"])
            elif row["status"] == "ACCEPTED" and row["external"]:
                insert(row, channel, "TRANSPORT_ACCEPTED", "TRANSPORT_ACCEPTED", f"{channel}:{row['scope']}", row["external"])
            else:
                state = {"QUEUED": "RESERVED", "REJECTED": "PROVEN_NOT_SENT"}.get(row["status"], "CONFIRMATION_UNKNOWN")
                insert(row, channel, state)

    history = conn.execute(sa.text("""
        SELECT t.id, t.id AS application_id, t.job_posting_id AS posting_id, NULL AS plan_id,
               a.canonical_job_id, a.workspace_id, t.submitted_resume_sha256, t.submitted_cover_letter_sha256,
               COALESCE(t.applied_at, t.last_status_change_at) AS created_at, t.applied_at AS settled_at
        FROM tracked_applications t JOIN job_identity_aliases a ON a.posting_id = t.job_posting_id
        WHERE (t.applied_at IS NOT NULL OR t.status = 'APPLIED') AND NOT EXISTS (
            SELECT 1 FROM delivery_attempts d WHERE d.application_id = t.id AND d.state = 'CONFIRMED'
        ) ORDER BY t.id
    """)).mappings().all()
    for row in history:
        proof = _digest(f"{row['id']}:{row['submitted_resume_sha256']}:{row['submitted_cover_letter_sha256']}")
        insert(row, "MANUAL", "ATTESTED", "CANDIDATE_ATTESTED", proof=proof)

    simulations = conn.execute(sa.text("""
        SELECT s.id, s.application_id, s.submission_plan_id AS plan_id, t.job_posting_id AS posting_id,
               a.canonical_job_id, a.workspace_id, s.simulated_receipt, s.plan_sha256,
               s.started_at AS created_at, s.completed_at AS settled_at
        FROM application_attempts s JOIN tracked_applications t ON t.id = s.application_id
        JOIN job_identity_aliases a ON a.posting_id = t.job_posting_id ORDER BY s.id
    """)).mappings().all()
    for row in simulations:
        insert(row, "SIMULATION", "SIMULATED", "SIMULATION", proof=_digest(row["simulated_receipt"] or row["plan_sha256"]))


def downgrade():
    op.drop_table("delivery_receipts")
    op.drop_table("delivery_action_grants")
    op.drop_table("delivery_attempts")
    op.drop_table("submission_intents")

"""Approval CAS and database privileges for isolated fulfillment."""

from alembic import op

revision = "0003_m3"
down_revision = "0002_m2"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE case_revisions
            ADD COLUMN review_note text NOT NULL DEFAULT '',
            ADD COLUMN remember_precedent boolean NOT NULL DEFAULT false
    """)
    op.execute("""
        ALTER TABLE action_executions
            ADD COLUMN attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now(),
            ADD CHECK (status IN ('queued', 'retry', 'succeeded', 'blocked')),
            ADD CHECK (tool_name IN ('refund', 'issue_compensation', 'send_ruling')),
            ADD CHECK (payload_hash ~ '^[a-f0-9]{64}$')
    """)
    op.execute("""
        CREATE INDEX pending_fulfillment ON action_executions (case_id, revision_id)
        WHERE status IN ('queued', 'retry')
    """)
    for role in ("claimledger_app", "claimledger_dispatch", "claimledger_fulfill"):
        op.execute(f"""
            DO $$ BEGIN
                CREATE ROLE {role} NOLOGIN;
            EXCEPTION WHEN duplicate_object THEN NULL;
            END $$;
            GRANT USAGE ON SCHEMA public TO {role};
        """)
    op.execute("""
        GRANT SELECT ON orders, policy_clauses, precedent_memories TO claimledger_app;
        GRANT SELECT, INSERT ON evidence_items, case_revisions, trace_spans TO claimledger_app;
        GRANT SELECT, INSERT, UPDATE ON dispute_cases TO claimledger_app;
        GRANT SELECT, INSERT ON action_executions TO claimledger_app;

        GRANT SELECT ON action_executions TO claimledger_dispatch;

        GRANT SELECT ON dispute_cases, orders, action_executions, case_revisions
            TO claimledger_fulfill;
        GRANT SELECT, INSERT ON trace_spans TO claimledger_fulfill;
        GRANT UPDATE (refunded_cents) ON orders TO claimledger_fulfill;
        GRANT UPDATE (status, hold_reason) ON dispute_cases TO claimledger_fulfill;
        GRANT UPDATE (status, receipt_json, attempts, updated_at)
            ON action_executions TO claimledger_fulfill;
    """)


def downgrade() -> None:
    raise RuntimeError("Downgrading requires restoring the pre-fulfillment database snapshot")

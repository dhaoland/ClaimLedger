"""Versioned policy search, evidence investigation, and review states."""

from alembic import op

revision = "0002_m2"
down_revision = "0001_m1"

STATES = (
    "'open', 'investigating', 'held', 'review', 'stale', "
    "'approved', 'rejected', 'executing', 'executed'"
)
TRIGGERS = "'demo_run', 'investigation', 'policy_change', 'manual_override'"


def upgrade() -> None:
    op.execute("ALTER TABLE dispute_cases DROP COLUMN demo_clause_id")
    op.execute("ALTER TABLE dispute_cases DROP CONSTRAINT dispute_cases_status_check")
    op.execute(f"ALTER TABLE dispute_cases ADD CHECK (status IN ({STATES}))")
    op.execute("ALTER TABLE dispute_cases ADD COLUMN hold_reason text")
    op.execute("ALTER TABLE dispute_cases ADD COLUMN active_run_id uuid")
    op.execute("ALTER TABLE dispute_cases ADD COLUMN evaluation_split text")
    op.execute("ALTER TABLE case_revisions DROP CONSTRAINT case_revisions_trigger_type_check")
    op.execute(f"ALTER TABLE case_revisions ADD CHECK (trigger_type IN ({TRIGGERS}))")
    op.execute("""
        ALTER TABLE case_revisions
            ADD COLUMN rejected_clauses jsonb NOT NULL DEFAULT '[]',
            ADD COLUMN visual_checks jsonb NOT NULL DEFAULT '[]'
    """)
    op.execute("ALTER TABLE policy_clauses ADD COLUMN scope_json jsonb NOT NULL DEFAULT '{}'")
    op.execute("ALTER TABLE policy_clauses ADD COLUMN embedding_origin text")
    op.execute(
        "CREATE INDEX policy_search_metadata ON policy_clauses "
        "(status, policy_epoch, effective_from)"
    )
    op.execute("""
        DO $$ BEGIN
            CREATE ROLE claimledger_evidence NOLOGIN;
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
        GRANT USAGE ON SCHEMA public TO claimledger_evidence;
        GRANT SELECT ON orders TO claimledger_evidence;
        ALTER ROLE claimledger_evidence SET default_transaction_read_only = on;
    """)


def downgrade() -> None:
    raise RuntimeError("Downgrading requires restoring the pre-investigation database snapshot")

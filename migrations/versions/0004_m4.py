"""Policy impact, revision diffs, and reviewed precedent memory."""

from alembic import op

revision = "0004_m4"
down_revision = "0003_m3"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE dispute_cases ADD COLUMN review_epoch integer CHECK (review_epoch > 0);
        UPDATE dispute_cases c SET review_epoch = r.policy_epoch
            FROM case_revisions r WHERE c.latest_revision_id = r.revision_id;
        ALTER TABLE case_revisions
            ADD COLUMN diff_from_prev jsonb NOT NULL DEFAULT '[]',
            ADD COLUMN used_precedents jsonb NOT NULL DEFAULT '[]';
        ALTER TABLE policy_clauses ADD COLUMN publication_json jsonb;
        ALTER TABLE precedent_memories
            ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
            ADD UNIQUE (source_revision_id);
        GRANT INSERT ON policy_clauses TO claimledger_app;
        GRANT INSERT, UPDATE (revoked) ON precedent_memories TO claimledger_app;
    """)


def downgrade() -> None:
    raise RuntimeError("Downgrading requires restoring the pre-publication database snapshot")

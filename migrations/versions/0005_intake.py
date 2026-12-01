"""Case intake and the active supplement pointer; originals remain append-only."""

from alembic import op

revision = "0005_intake"
down_revision = "0004_m4"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE dispute_cases ADD COLUMN supplement_id text REFERENCES
            evidence_items(evidence_id);
        GRANT INSERT ON orders TO claimledger_app;
    """)


def downgrade() -> None:
    op.execute(
        "REVOKE INSERT ON orders FROM claimledger_app; ALTER TABLE dispute_cases DROP "
        "COLUMN supplement_id"
    )

"""M1 dispute and trace contracts."""

from alembic import op

revision = "0001_m1"
down_revision = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
        CREATE TABLE orders (
            order_id text PRIMARY KEY,
            paid_cents bigint NOT NULL CHECK (paid_cents BETWEEN 0 AND 9007199254740991),
            refunded_cents bigint NOT NULL CHECK (refunded_cents BETWEEN 0 AND paid_cents),
            items_json jsonb NOT NULL DEFAULT '[]',
            timeline_events jsonb NOT NULL DEFAULT '[]',
            seed_version integer NOT NULL CHECK (seed_version > 0)
        )
    """)
    op.execute("""
        CREATE TABLE policy_clauses (
            clause_id text PRIMARY KEY,
            doc_id text NOT NULL,
            policy_epoch integer NOT NULL CHECK (policy_epoch > 0),
            status text NOT NULL CHECK (status IN ('active', 'superseded')),
            specificity_tier integer NOT NULL CHECK (specificity_tier > 0),
            effective_from timestamptz NOT NULL,
            effective_to timestamptz CHECK (effective_to > effective_from),
            parent_context text NOT NULL,
            norm_content text NOT NULL,
            refund_cap_cents bigint NOT NULL
                CHECK (refund_cap_cents BETWEEN 0 AND 9007199254740991),
            tokens_json jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(tokens_json) = 'array'),
            embedding vector(1024),
            seed_version integer NOT NULL CHECK (seed_version > 0)
        )
    """)
    op.execute("""
        CREATE TABLE dispute_cases (
            case_id text PRIMARY KEY,
            order_id text NOT NULL REFERENCES orders,
            domain_type text NOT NULL CHECK (domain_type IN ('goods', 'billing')),
            title text NOT NULL,
            customer_claim text NOT NULL,
            requested_cents bigint NOT NULL CHECK (requested_cents BETWEEN 0 AND 9007199254740991),
            media_refs jsonb NOT NULL DEFAULT '[]',
            status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'review')),
            demo_clause_id text NOT NULL REFERENCES policy_clauses,
            latest_revision_id uuid,
            approved_revision_id uuid,
            external_freeze_flag boolean NOT NULL DEFAULT false,
            seed_version integer NOT NULL CHECK (seed_version > 0)
        )
    """)
    op.execute("""
        CREATE TABLE evidence_items (
            evidence_id text PRIMARY KEY,
            case_id text NOT NULL REFERENCES dispute_cases,
            source_type text NOT NULL CHECK (source_type IN ('POLICY', 'TOOL', 'MEDIA')),
            norm_text_utf8_lf text NOT NULL CHECK (
                norm_text_utf8_lf <> '' AND strpos(norm_text_utf8_lf, chr(13)) = 0
                AND left(norm_text_utf8_lf, 1) <> chr(65279)
            ),
            content_hash text NOT NULL CHECK (
                content_hash = encode(sha256(convert_to(norm_text_utf8_lf, 'UTF8')), 'hex')
            ),
            meta_json jsonb NOT NULL DEFAULT '{}',
            seed_version integer NOT NULL CHECK (seed_version > 0)
        )
    """)
    op.execute("""
        CREATE FUNCTION reject_snapshot_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION USING MESSAGE = 'immutable snapshot in ' || TG_TABLE_NAME,
                ERRCODE = '23514';
        END;
        $$
    """)
    op.execute("""
        CREATE TABLE case_revisions (
            revision_id uuid PRIMARY KEY,
            case_id text NOT NULL REFERENCES dispute_cases,
            rev_number integer NOT NULL CHECK (rev_number > 0),
            run_id uuid NOT NULL UNIQUE,
            policy_epoch integer NOT NULL CHECK (policy_epoch > 0),
            trigger_type text NOT NULL CHECK (trigger_type = 'demo_run'),
            evidence_ids jsonb NOT NULL,
            applied_clauses jsonb NOT NULL,
            proposal_json jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (case_id, rev_number),
            UNIQUE (case_id, revision_id)
        )
    """)
    for table in ("evidence_items", "case_revisions"):
        op.execute(f"""
            CREATE TRIGGER immutable_snapshot BEFORE UPDATE OR DELETE OR TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION reject_snapshot_mutation()
        """)
    op.execute("""
        ALTER TABLE dispute_cases
            ADD FOREIGN KEY (case_id, latest_revision_id)
                REFERENCES case_revisions (case_id, revision_id),
            ADD FOREIGN KEY (case_id, approved_revision_id)
                REFERENCES case_revisions (case_id, revision_id)
    """)
    op.execute("""
        CREATE TABLE precedent_memories (
            precedent_id uuid PRIMARY KEY,
            source_case_id text NOT NULL,
            source_revision_id uuid NOT NULL,
            scenario_summary text NOT NULL,
            ruling_principle text NOT NULL,
            scope_json jsonb NOT NULL DEFAULT '{}',
            revoked boolean NOT NULL DEFAULT false,
            embedding vector(1024),
            FOREIGN KEY (source_case_id, source_revision_id)
                REFERENCES case_revisions (case_id, revision_id)
        )
    """)
    op.execute("""
        CREATE TABLE action_executions (
            execution_id uuid PRIMARY KEY,
            case_id text NOT NULL,
            revision_id uuid NOT NULL,
            action_key text NOT NULL UNIQUE,
            payload_hash text NOT NULL,
            tool_name text NOT NULL,
            payload_json jsonb NOT NULL,
            status text NOT NULL,
            receipt_json jsonb,
            FOREIGN KEY (case_id, revision_id) REFERENCES case_revisions (case_id, revision_id)
        )
    """)
    op.execute("""
        CREATE TABLE trace_spans (
            span_id uuid PRIMARY KEY,
            parent_span_id uuid REFERENCES trace_spans,
            run_id uuid NOT NULL,
            case_id text NOT NULL REFERENCES dispute_cases,
            seq integer NOT NULL CHECK (seq > 0),
            node_name text NOT NULL,
            detail_json jsonb NOT NULL DEFAULT '{}',
            otel_trace_id text,
            otel_span_id text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (case_id, seq)
        )
    """)


def downgrade() -> None:
    for table in ("trace_spans", "action_executions", "precedent_memories", "evidence_items"):
        op.drop_table(table)
    op.execute("ALTER TABLE dispute_cases DROP COLUMN approved_revision_id")
    op.execute("ALTER TABLE dispute_cases DROP COLUMN latest_revision_id")
    for table in ("case_revisions", "dispute_cases", "policy_clauses", "orders"):
        op.drop_table(table)
    op.execute("DROP FUNCTION reject_snapshot_mutation()")

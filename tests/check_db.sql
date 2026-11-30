DO $$
DECLARE
    business_count integer;
    current_case record;
    blocked boolean := false;
BEGIN
    IF current_setting('server_version_num')::int / 10000 <> 16
        OR current_setting('server_encoding') <> 'UTF8'
        OR NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        RAISE EXCEPTION 'expected PostgreSQL 16, UTF8 and pgvector';
    END IF;

    SELECT count(*) INTO business_count FROM pg_tables
    WHERE schemaname = 'public' AND tablename NOT IN (
        'alembic_version', 'checkpoint_migrations', 'checkpoints', 'checkpoint_blobs',
        'checkpoint_writes'
    );
    IF business_count <> 8 THEN RAISE EXCEPTION 'business table count: %', business_count; END IF;
    IF (SELECT count(*) FROM dispute_cases) < 5
        OR (SELECT count(*) FROM orders) < 5
        OR (SELECT count(*) FROM policy_clauses WHERE embedding IS NOT NULL) < 9
        OR (SELECT count(*) FROM evidence_items) < 4 THEN
        RAISE EXCEPTION 'seed cardinality mismatch';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
        WHERE table_name = 'dispute_cases' AND column_name = 'demo_clause_id')
        OR has_table_privilege('claimledger_evidence', 'orders', 'UPDATE')
        OR has_table_privilege('claimledger_evidence', 'action_executions', 'SELECT')
        OR has_column_privilege('claimledger_app', 'orders', 'refunded_cents', 'UPDATE')
        OR has_table_privilege('claimledger_dispatch', 'action_executions', 'INSERT') THEN
        RAISE EXCEPTION 'investigation role or policy binding is incorrect';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM dispute_cases c JOIN orders o USING (order_id)
        WHERE c.case_id = 'CL-1002' AND c.media_refs = '[]' AND o.refunded_cents = 3000
            AND NOT (o.items_json->0 ? 'batch_code')
    ) THEN RAISE EXCEPTION 'billing seed mismatch'; END IF;

    BEGIN
        UPDATE evidence_items SET norm_text_utf8_lf = 'changed' WHERE evidence_id = 'CL-1001-policy-v1';
    EXCEPTION WHEN check_violation THEN
        blocked := SQLERRM LIKE 'immutable snapshot%';
    END;
    IF NOT blocked THEN RAISE EXCEPTION 'immutable evidence update unexpectedly succeeded'; END IF;

    BEGIN
        DELETE FROM evidence_items WHERE evidence_id = 'CL-1001-policy-v1';
        RAISE EXCEPTION 'immutable evidence deletion unexpectedly succeeded';
    EXCEPTION WHEN check_violation THEN NULL;
    END;

    FOR current_case IN SELECT case_id FROM dispute_cases LOOP
        IF EXISTS (
            SELECT 1 FROM (
                SELECT seq, row_number() OVER (ORDER BY seq) AS expected
                FROM trace_spans WHERE case_id = current_case.case_id
            ) events WHERE seq <> expected
        ) THEN RAISE EXCEPTION 'invalid event sequence for %', current_case.case_id; END IF;
    END LOOP;
END;
$$;

SELECT case_id, seed_version, status, latest_revision_id FROM dispute_cases ORDER BY case_id;
SELECT case_id, count(*), max(seq) FROM trace_spans GROUP BY case_id ORDER BY case_id;
SELECT evidence_id, content_hash FROM evidence_items ORDER BY evidence_id;

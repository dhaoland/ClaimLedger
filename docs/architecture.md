# ClaimLedger architecture

ClaimLedger investigates disputes, presents evidence-linked proposals for human approval, and records the resulting fulfillment. PostgreSQL 16 with pgvector holds eight business tables. Alembic and the LangGraph checkpointer own their framework tables.

```mermaid
flowchart LR
    Browser --> API
    API --> Investigation
    Investigation --> ReadMCP["Streamable HTTP evidence MCP"]
    ReadMCP --> Ledger[(PostgreSQL 16)]
    Investigation --> Search["BM25, pgvector, RRF, rerank"]
    Search --> Ledger
    Investigation --> Provider["Chat, vision, embedding and rerank"]
    API --> Review["Transactional approval"]
    Review --> Ledger
    Dispatch --> WriteMCP["Streamable HTTP fulfillment MCP"]
    WriteMCP --> Ledger
    API --> Policy["Policy impact and precedent memory"]
    Policy --> Ledger
```

## Investigation and evidence

The LangGraph parent graph loads a case and starts a bounded child investigation. The planner selects evidence operations from a typed list, with at most five steps. The read MCP returns paid and refunded amounts, shipment or bill identifiers, objective timelines, and aggregated risk. Supplemental images are deterministic generated PNGs. The vision provider reads the pixels before the graph compares extracted fields with the MCP record. Mismatches, unreadable evidence, insufficient data, and exhausted budgets lead to a persisted manual hold.

Policy Markdown keeps parent sections, scope conditions, and exception clauses. PostgreSQL restricts retrieval by status, domain, policy epoch, and effective interval. The application calculates Okapi BM25 over jieba tokens with protected identifiers, retrieves cosine neighbors through pgvector, fuses ranks with RRF, and reranks with BGE. Applicability and specificity determine the entitlement and the disposition records excluded clauses.

Raw evidence uses normalized UTF-8/LF, SHA-256, and immutable database records. A citation carries the evidence ID and exact Unicode code-point range `[start, end)`. Context budgets apply to instructions, claim, policies, and tool views. Folding retains each evidence ID for reopening. The workbench displays a conservative UTF-8 byte bound for context and the provider's usage separately.

The graph independently checks the requested amount, paid balance, policy cap, and compensation ceiling. Failed validation gives the model up to two repair attempts. Review snapshots preserve the chosen clauses, original evidence, applicable limits and previous-version differences.

## Review and fulfillment

Approval acquires a shared policy-epoch lock and the case row before validating the requested revision, review status, current policy coverage, and freeze flag. A manual adjustment receives a new immutable revision in the same transaction. A conflict returns HTTP 409 with the current dossier. Chargeback and withdrawal use the same case lock.

The approval transaction creates deterministic action keys and hashes from the approved revision. A read-only dispatcher submits these actions to the isolated MCP. The fulfillment transaction reacquires the case and order locks, validates the approved snapshot and payload, and rechecks remaining cash. It posts the ledger change and durable receipt together. A repeated key returns the original receipt. Refund, compensation, and notification run in sequence with progress recorded per action.

Compose separates the evidence and fulfillment networks. The app and evidence MCP hold database roles with no order-refund privilege. The execution MCP receives a dedicated token and a restricted ledger role. The bootstrap service owns migrations and receives the administrative credential for its short startup job.

## Policy impact and learning

A new policy retrieves similar current clauses through pgvector and asks the reasoning provider for structured semantic overrides. An exclusive policy lock publishes the new epoch and marks affected reviews stale in the same database transaction. The coordinator queues only matched cases and records skip counts. Unaffected reviews retain their revisions and acquire the updated approval coverage. Recomputed cases carry a field-level before/after Diff.

An approved manual override can be queued for distillation. A unique source revision makes retries idempotent. Precedent search uses vector similarity and skips the same source case, revoked memories, held-out sources, and records created after the run snapshot. Current caps remain authoritative. Operators can export reviewed candidates in JSONL.

Case locks also serialize the sequences of committed SSE events. The timeline reconnects from its cursor, and clients may send `Last-Event-ID`. Revisions, evidence, receipts, cases, and graph checkpoints persist in PostgreSQL across restarts.

## Provider and offline boundaries

Live and Replay use the same validated response envelopes. Request keys hash the version, operation, and canonical request. A replay entry carries a response checksum. The recorder coalesces identical calls across cases and errors on conflicting responses to one request.

The sealed Compose override clears provider keys and makes all networks internal. The loopback relay forwards TCP streams through the local Docker control channel to the application container's loopback interface. The container retains its internal-only network routes. The evaluation harness uses a separate disposable database, marks its sample split at ingestion, and keeps ablation outputs outside the production approval path.

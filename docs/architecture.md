# M1 architecture

The API runs a LangGraph with three nodes. It loads a seeded case and the linked current clause, requests a structured draft from the Provider, then validates and saves a revision. `AsyncPostgresSaver` persists graph checkpoints with one thread per run. Each run produces a reviewable recommendation. The ledger is read for validation and no settlement is executed in this milestone.

| Contract | M1 behavior |
| --- | --- |
| Money | Strict, nonnegative integer cents up to the JavaScript safe-integer limit. The independent caps are `paid_cents - refunded_cents` and the cited current clause's refund entitlement. A rejected run cannot write a revision. |
| Evidence | Ingest strips a leading UTF-8 BOM and converts line endings to LF. Text and SHA-256 are checked at the app and database boundaries. PostgreSQL rejects update, delete, and truncate for the evidence table. Citations use Unicode code-point positions `[start, end)` and exact source text. |
| Revision | An immutable snapshot with a case-scoped version number, run ID, policy epoch, evidence and clause links, proposal and amount limits. The transaction saves the revision, updates the dossier pointer, and appends terminal events together. |
| SSE | `trace_spans` stores event frames with a contiguous sequence per case. A case-row lock orders commits. Subscribers read committed rows in sequence and can restart after `Last-Event-ID` or `?after=N`. The header takes precedence. The stream uses short database polls and periodic heartbeats. |
| Provider | The same chat decoder runs after the Live or Replay transport. Replay keys hash the operation, format version, and canonical JSON request. Missing matches, duplicate entries, invalid formats, damaged checksums, and malformed response payloads fail closed. |

Eight business tables implement or reserve the data boundaries. Alembic and LangGraph manage their own framework tables. The `policy_clauses.tokens_json` column reserves application tokenization data and the vector columns reserve dense embeddings. M1 selects a linked seed clause and validates its status and effective time. Search, investigation loops, MCP servers, approval, execution, policy changes, and experiments are later milestones.

This Compose profile is a local demonstration. The app binds to loopback and the database is reachable only through the Compose network. Its database uses developer-local trust authentication. The API keeps a run open until the graph finishes. A process exit can leave partial trace/checkpoint data, and M1 does not expose a resume endpoint.

# Provider recordings

`m1-v1.json` is a synthetic, deterministic baseline using the DeepSeek Chat Completions response envelope. Its usage values are synthetic. Regenerate it with `uv run python -m claimledger.providers.baseline` after intentional changes to the seed inputs or request format.

The opt-in live smoke writes `local-live.json` only after all three sanitized synthetic probes pass on the configured endpoint. This file is ignored by Git.

`m2-v1.json` captures synthetic Chat Completions, embedding, and rerank responses while the investigation graph runs with real PostgreSQL and read-only MCP. The recording stores request and response checksums. Generate it with `python -m claimledger.providers.capture` against a fresh migrated database and running MCP service. The capture writes cases and traces to that database, so use a disposable volume.

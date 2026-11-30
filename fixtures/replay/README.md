# Provider recordings

`m1-v1.json` is a synthetic, deterministic baseline using the DeepSeek Chat Completions response envelope. Its usage values are synthetic. Regenerate it with `uv run python -m claimledger.providers.baseline` after intentional changes to the seed inputs or request format.

The opt-in live smoke writes `local-live.json` only after all three sanitized synthetic probes pass on the configured endpoint. This file is ignored by Git.

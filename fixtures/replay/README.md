# Provider recordings

`m4-v1.json` is the default workbench recording. It contains `sanitized_live` responses from DeepSeek, Ollama, and vLLM for the public-product training ledgers and official OPSS photographs. The recording stores only request digests, checksummed response fields, and reported chat usage. The demo's manual-review branch uses the note in the repository README.

`m1-v1.json` is a deterministic unit-test baseline. Regenerate it with `uv run --locked python -m claimledger.providers.baseline` when its seed or wire format changes. `m2-v1.json` is a historical synthetic fixture from the original investigation build.

## Record the workbench

Configure Live endpoints in `.env`. Use a fresh Compose project and an empty writable output directory. Run the browser driver against the live app and stop it gracefully to flush the response bundle.

```sh
export CLAIMLEDGER_CAPTURE_DIR="$(mktemp -d)"
export CLAIMLEDGER_PORT=8494
docker compose -f docker-compose.yml -f compose.capture.yml -p claimledger-capture up -d --build --wait
CLAIMLEDGER_BASE_URL=http://127.0.0.1:8494 \
  node web/scripts/record-demo.mjs "$CLAIMLEDGER_CAPTURE_DIR/screenshots"
docker compose -f docker-compose.yml -f compose.capture.yml -p claimledger-capture stop app
```

The migration writes the initial policy-vector responses. The app extends that bundle with investigation, policy impact, distillation, and recall. A subsequent capture can reuse earlier Live responses for unchanged request digests. Verify the resulting `m4-v1.json` against the sealed demo before publishing. The assessment recording is separate and lives under `evals/`.

# Locked adversarial evaluation

`adversarial-v2.jsonl` contains 50 independently labelled cases across five dimensions. Each dimension contributes six development and four holdout cases. The companion SHA-256 file locks case content and partition membership. The retained v1 manifest is the original contract fixture.

The runner evaluates the same case and policy snapshot in each variant.

| Experiment | Settings |
| --- | --- |
| Exp-0 | Plain text retrieval, fixed ledger reads, Fast text requests |
| Exp-1 | Hybrid clause retrieval |
| Exp-2 | Model-directed investigation, vision grounding, deterministic guards and reasoning for text nodes |
| Exp-3 | Context folding and reviewed precedent retrieval |
| Exp-4 | Exp-3 settings applied to both arms, with every text node in reasoning mode in one arm and conflict-driven thinking in the other |

Each operational scenario exercises the normal full-guard path once on the isolated database. The ten drills cover policy publication and stale approval, chargeback and withdrawal, and recovery after lost refund replies and failed coupon issuance. The runner checks their outcomes alongside the 300 dry-run ablation results. A held-out vector is deliberately present to verify that retrieval filters it out.

From the repository root, build the runtime image before disconnecting external access. Run the assessment on a new Compose project and start only the migration and evidence services.

```sh
docker compose build migrate
docker compose -f docker-compose.yml -f compose.offline.yml -p claimledger-assessment up -d --no-build --wait db migrate mcp-read
docker compose -f docker-compose.yml -f compose.offline.yml -p claimledger-assessment run --name claimledger-assessment-results --no-deps -e EVIDENCE_MCP_URL=http://mcp-read:8461/mcp migrate python -m evals.run --disposable-db --output /tmp/assessment
docker cp claimledger-assessment-results:/tmp/assessment ./assessment
```

The output contains `records.jsonl` and `summary.md`. The summary reports denominators by arm and split, correct outcomes, referrals, runtime failures, refund-limit violations, local latency, and replay usage. Measured latency is local replay wall time. Usage comes from the synthetic envelopes.

To regenerate the provider recording, use `--capture --recording /path/on/a/mounted/output` on a separate fresh project. The default runner uses strict checksum-verified Replay for chat, embeddings, and reranking.

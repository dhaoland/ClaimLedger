# Evaluation manifest

`Manifest.model_json_schema()` exposes the versioned manifest schema. Every sample declares its source case, dimension, partition, and named checks. `score_sample` checks completeness and returns `passed` and `total` for a sample.

The included development example exercises the ledger dimension. The remaining dimension values reserve slots for policy conflict, cross-modal grounding, long-context input and injection, and policy change and recovery. No holdout dataset or experiment metrics are included in this fixture.

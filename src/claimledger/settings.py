import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
EMBEDDING_BASE_URL = "http://127.0.0.1:11434/v1"
EMBEDDING_MODEL = "qwen3-embedding:8b-q4_K_M"
RERANK_BASE_URL = "http://127.0.0.1:8100/v1"
RERANK_MODEL = "bge-reranker-v2-m3"


def database_url() -> str:
    return os.getenv("DATABASE_URL", "postgresql://claimledger@localhost/claimledger")

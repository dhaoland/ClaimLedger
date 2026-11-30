import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"


def database_url() -> str:
    return os.getenv("DATABASE_URL", "postgresql://claimledger@localhost/claimledger")

import os
from collections.abc import Iterator

import httpx
import pytest


@pytest.fixture
def integration() -> Iterator[httpx.Client]:
    url = os.getenv("CLAIMLEDGER_TEST_URL")
    project = os.getenv("CLAIMLEDGER_TEST_COMPOSE_PROJECT")
    if not url or not project:
        pytest.skip("Compose test URL and project are required")
    with httpx.Client(base_url=url, timeout=30) as client:
        yield client

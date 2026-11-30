# ClaimLedger

ClaimLedger traces dispute recommendations to ledger facts and immutable policy evidence. The demo includes verified, mismatched, and unreadable receipts as well as a text-only billing dispute. The goods case proposes ¥385 against a ¥420 payment. The text-only billing case proposes ¥120 after a ¥30 partial refund on a ¥150 payment.

## Run locally

Use Docker Desktop in Linux container mode or Docker Engine with Compose. From this directory, run:

```sh
docker compose up -d --build --wait
```

Open [http://127.0.0.1:8460](http://127.0.0.1:8460) and select **运行研判**. The case shows its latest recommendation, the cited source text, and the persisted event timeline. Use **暂停接收** and **恢复接收** to exercise event catch-up.

The app upgrades the database and seeds policies and cases idempotently. The PostgreSQL volume survives ordinary stops. Auto mode uses Replay unless both `DEEPSEEK_API_KEY` and `EMBEDDING_API_KEY` are configured. See `.env.example` for local settings. For an existing M1 volume, configure password authentication for network clients and set the database password before starting the updated services.

## Verify the milestone

Use Python 3.12 through uv and Node 22.12+ with pnpm 10.15.1. The static gates and deterministic tests are:

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pyright
CLAIMLEDGER_TEST_URL=http://127.0.0.1:8460 uv run pytest -m 'm1 or m2'
pnpm --dir web install --frozen-lockfile
pnpm --dir web typecheck
pnpm --dir web build
```

With the Compose app running in Replay mode, install a local browser once and run the browser smoke. On Windows, `CLAIMLEDGER_BROWSER_CHANNEL=msedge` selects an installed Microsoft Edge instead.

```sh
pnpm --dir web exec playwright install chromium
pnpm --dir web smoke
```

For the database checks on PowerShell:

```powershell
Get-Content tests/check_db.sql | docker compose exec -T db psql -U claimledger -d claimledger -v ON_ERROR_STOP=1
docker compose stop app
docker compose up -d --wait
Get-Content tests/check_db.sql | docker compose exec -T db psql -U claimledger -d claimledger -v ON_ERROR_STOP=1
```

Compare the results across the two runs. The seed counts, hashes, revision pointers, and event sequences should match. The browser smoke creates revisions and uses both a reconnect cursor and `Last-Event-ID` to verify committed events can be read back.

With `DEEPSEEK_API_KEY` in the shell environment, run `uv run pytest -m live_smoke`. The test uses generated probe data for text, image, and reasoning calls. It saves sanitized output after all three probes pass. See [recording details](fixtures/replay/README.md).

For the M3 concurrency and recovery suite, use a disposable Compose project. Start it with `SIMULATE_COUPON_TIMEOUT=1` and `SIMULATE_REFUND_REPLY_LOSS=1`. Set `CLAIMLEDGER_TEST_COMPOSE_PROJECT` to its project name and `CLAIMLEDGER_TEST_URL` to its published URL, then run `uv run pytest -m 'm1 or m2 or m3'`. The test runner inserts isolated orders, stops the dispatcher during contention tests, and restarts the execution MCP during recovery.

See [M1 architecture](docs/architecture.md) for contracts and implementation scope.

# ClaimLedger

ClaimLedger is a three-column workbench for evidence-led dispute investigation, human review and transactional fulfillment. It investigates through read-only MCP, retrieves current policies, compares evidence with the ledger, and prepares an immutable decision for approval. The workbench shows the pending queue, source citations, revision differences, and an event timeline with reconnect support.

## Start the workbench

Use Docker Desktop in Linux container mode or Docker Engine with Compose.

```sh
docker compose up -d --build --wait
```

Open [http://127.0.0.1:8460](http://127.0.0.1:8460). Choose a case and select **运行研判**. The default mode uses synthetic Replay. Auto mode uses Live when both `DEEPSEEK_API_KEY` and `EMBEDDING_API_KEY` are configured. The first boot initializes PostgreSQL, applies migrations, and loads the versioned corpus. Named volumes retain verdicts and receipts across restarts. See [.env.example](.env.example) for configuration.

### Try the four interactions

1. Open **附账单凭证的重复计收**. Run the investigation and approve the ¥120 decision. The refund and ruling receipt appear in the review column.
2. Open **咖啡机漏水售后争议**. Run the investigation for ¥385, then select **发布新规**. The recall changes the decision to ¥420 plus a ¥30 coupon and displays the Diff.
3. Run **订阅费用重复计收**. Leave the review open in one tab with its timeline paused. Open the case in another tab and select **注入拒付冻结**. Approval from the paused tab returns 409 and refreshes its dossier.
4. Run **归档账单的边缘争议** and adjust the refund to ¥110. Enter `10 元为已履约项目，按已复核的重复扣费 110 元退款。` as the note. Select **沉淀判例并加入候选样本** and approve. The precedent appears in **查看判例库** and is retrieved when **相似订阅账单争议** is investigated.

Each step can be run on a fresh Replay volume. The bundled recording includes the demonstration inputs and the listed review note.

## Keep the runtime sealed

Build images while dependency registries are accessible, then start a fresh offline project and expose it on loopback through the Docker control channel.

```sh
docker compose build migrate
docker compose -f docker-compose.yml -f compose.offline.yml -p claimledger-offline up -d --no-build --wait
python -m evals.offline_relay --project claimledger-offline --port 8460
```

Leave the relay running while using the browser. The offline override clears provider keys and makes all Compose networks internal. The relay streams browser traffic through Docker exec to the app's container loopback.

## Verify

Python 3.12, uv, Node 22.12+, and pnpm 10.15.1 run the local gates.

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -m 'm1 or m2 or m3 or m4 or m5'
pnpm --dir web install --frozen-lockfile
pnpm --dir web typecheck
pnpm --dir web build
```

Use a disposable Compose project with `CLAIMLEDGER_TEST_URL` and `CLAIMLEDGER_TEST_COMPOSE_PROJECT` for the full database and concurrency suite. Set `SIMULATE_COUPON_TIMEOUT=1` and `SIMULATE_REFUND_REPLY_LOSS=1` when starting that stack. The integration suite inserts independent test orders and temporarily restarts fulfillment services.

Run Playwright against a separate fresh demo volume. Set `CLAIMLEDGER_BASE_URL` to the app URL, and use `CLAIMLEDGER_BROWSER_CHANNEL=msedge` if you want to use a local Edge installation. The sealed test requires a new offline project and `CLAIMLEDGER_OFFLINE_DEMO=1`.

```sh
pnpm --dir web exec playwright install chromium
pnpm --dir web exec playwright test
pnpm --dir web exec playwright test --grep offline-demo
```

[Architecture](docs/architecture.md) · [Paired evaluation and replay](evals/README.md) · [Provider recordings](fixtures/replay/README.md)

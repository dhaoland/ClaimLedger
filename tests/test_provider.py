import asyncio
import json
from collections import Counter
from pathlib import Path

import httpx
import pytest
from openai import AsyncOpenAI

from claimledger.contracts import ProposalDraft
from claimledger.graphs.demo import proposal_request, verify_proposal
from claimledger.providers.baseline import baseline_calls
from claimledger.providers.capture import CaptureTransport
from claimledger.providers.deepseek import ChatProvider, DeepSeekTransport, Mode, chat_request
from claimledger.providers.recording import LiveRecorder
from claimledger.providers.replay import (
    Operation,
    ProviderError,
    ReplayError,
    ReplayTransport,
    Wire,
    recording_scope,
    write_recording,
)
from claimledger.providers.search import SearchProvider
from claimledger.settings import FIXTURES
from claimledger.storage.seed import load_seed

pytestmark = pytest.mark.m1
BASELINE = FIXTURES / "replay" / "m1-v1.json"


def test_replay_and_generation_are_deterministic(tmp_path: Path) -> None:
    generated = tmp_path / "generated.json"
    write_recording(generated, "synthetic_baseline", baseline_calls())
    assert generated.read_bytes() == BASELINE.read_bytes()
    provider = ChatProvider(ReplayTransport(BASELINE))

    async def check() -> None:
        for seed, expected in zip(load_seed().cases, (38500, 12000), strict=True):
            run = seed.run_input()
            result = await provider.complete(proposal_request(run))
            proposal = verify_proposal(run, ProposalDraft.model_validate_json(result.content))
            assert proposal.refund_cents == expected
            assert result.usage.total_tokens == 230
        with pytest.raises(ReplayError, match="no recording matches"):
            await provider.complete(chat_request("changed", "changed"))

    asyncio.run(check())


@pytest.mark.parametrize("damage", ["version", "checksum", "duplicate", "truncation"])
def test_broken_recording_fails_closed(tmp_path: Path, damage: str) -> None:
    payload = json.loads(BASELINE.read_bytes())
    if damage == "version":
        payload["version"] = 975
    elif damage == "checksum":
        payload["entries"][0]["response"]["usage"]["total_tokens"] = 1
    elif damage == "duplicate":
        payload["entries"].append(payload["entries"][0])
    path = tmp_path / "broken.json"
    path.write_text("{" if damage == "truncation" else json.dumps(payload), encoding="utf-8")
    with pytest.raises(ReplayError):
        ReplayTransport(path)


def test_valid_checksum_does_not_override_response_contract(tmp_path: Path) -> None:
    operation, request, response = next(baseline_calls())
    response.pop("usage")
    path = tmp_path / "bad-response.json"
    write_recording(path, "synthetic_baseline", [(operation, request, response)])
    provider = ChatProvider(ReplayTransport(path))
    with pytest.raises(ProviderError, match="invalid or incomplete"):
        asyncio.run(provider.complete(request))


def test_live_recording_scrubs_metadata_and_caches_embeddings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-credential-1234")
    path = tmp_path / "live.json"
    raw_calls: Counter[Operation] = Counter()
    fixture = CaptureTransport()

    class Live:
        async def exchange(self, operation: Operation, request: Wire) -> Wire:
            raw_calls[operation] += 1
            if operation == "embed":
                return await fixture.exchange(operation, request)
            _, _, response = next(baseline_calls())
            response["id"] = "provider-response-id"
            response["choices"][0]["message"]["reasoning_content"] = "internal reasoning"
            response["choices"][0]["message"]["content"] = json.dumps(
                {"answer": "test-credential-1234 at C:/Users/sample/private.txt"}
            )
            return response

    async def run() -> None:
        recorder = LiveRecorder(Live())
        search = SearchProvider(recorder)
        first = await search.embed(["甲", "乙", "甲"])
        assert first == [first[0], first[1], first[0]]
        assert await search.embed(["乙", "甲"]) == [first[1], first[0]]
        request = chat_request("Return a JSON object.", "Read the bundled case.")
        for scope in ("run-a", "run-b"):
            token = recording_scope.set(scope)
            try:
                result = await ChatProvider(recorder).complete(request)
                assert result.reasoning_present
                assert json.loads(result.content) == {"answer": "[redacted] at [redacted]"}
            finally:
                recording_scope.reset(token)
        assert raw_calls == {"embed": 1, "chat": 2}
        recorder.save(path)
        raw = path.read_text(encoding="utf-8")
        for private in (
            "provider-response-id",
            "internal reasoning",
            "private.txt",
            "test-credential",
        ):
            assert private not in raw
        replay = ReplayTransport(path)
        assert replay.origin == "sanitized_live"
        assert await SearchProvider(replay).embed(["乙", "甲"]) == [first[1], first[0]]
        token = recording_scope.set("run-a")
        try:
            assert (await ChatProvider(replay).complete(request)).reasoning_present
        finally:
            recording_scope.reset(token)
        with pytest.raises(ReplayError, match="no recording matches"):
            await ChatProvider(replay).complete(request)

    asyncio.run(run())


@pytest.mark.parametrize("mode", ["fast", "vision", "reasoning"])
def test_openai_compatible_wire_mapping(mode: Mode) -> None:
    _, _, response = next(baseline_calls())
    image = "data:image/png;base64,test" if mode == "vision" else None
    request = chat_request("Return a JSON object.", "Use the given prompt.", mode, image)

    def exchange(incoming: httpx.Request) -> httpx.Response:
        assert incoming.url.path == "/chat/completions"
        assert json.loads(incoming.content) == request
        body = json.loads(incoming.content)
        assert body["response_format"] == {"type": "json_object"}
        assert body["thinking"] == {"type": "enabled" if mode == "reasoning" else "disabled"}
        if mode == "vision":
            assert body["messages"][1]["content"][1]["image_url"]["url"] == image
        if mode == "reasoning":
            assert body["reasoning_effort"] == "high"
            response["choices"][0]["message"]["reasoning_content"] = "synthetic marker"
        return httpx.Response(200, json=response)

    async def check() -> None:
        http = httpx.AsyncClient(transport=httpx.MockTransport(exchange), trust_env=False)
        async with AsyncOpenAI(
            api_key="unit-test",
            base_url="https://provider.invalid",
            max_retries=0,
            http_client=http,
        ) as client:
            result = await ChatProvider(DeepSeekTransport(client)).complete(request)
            assert result.reasoning_present is (mode == "reasoning")
            assert result.usage.prompt_cache_miss_tokens == 180

    asyncio.run(check())

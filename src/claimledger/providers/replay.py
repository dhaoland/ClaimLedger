import json
from collections.abc import Iterable
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

type Wire = dict[str, Any]
type Operation = Literal["chat", "embed", "rerank"]
FORMAT_VERSION = 1


class ProviderError(RuntimeError):
    pass


class ReplayError(ProviderError):
    pass


class Transport(Protocol):
    async def exchange(self, operation: Operation, request: Wire) -> Wire: ...


def fingerprint(value: Wire) -> str:
    canonical = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return sha256(canonical.encode("utf-8")).hexdigest()


def request_key(operation: Operation, request: Wire) -> str:
    return fingerprint({"operation": operation, "version": FORMAT_VERSION, "body": request})


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    response_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    operation: Operation
    response: Wire


class Recording(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: Literal[1]
    origin: Literal["synthetic_baseline", "sanitized_live_smoke"]
    entries: list[Entry] = Field(min_length=1)


class ReplayTransport:
    def __init__(self, path: Path) -> None:
        try:
            recording = Recording.model_validate_json(path.read_bytes())
            self.entries: dict[str, Entry] = {}
            for entry in recording.entries:
                if entry.request_sha256 in self.entries:
                    raise ReplayError("duplicate replay request")
                if fingerprint(entry.response) != entry.response_sha256:
                    raise ReplayError("replay response checksum mismatch")
                self.entries[entry.request_sha256] = entry
        except (OSError, ValidationError, ValueError) as error:
            raise ReplayError("invalid replay recording") from error

    async def exchange(self, operation: Operation, request: Wire) -> Wire:
        entry = self.entries.get(request_key(operation, request))
        if entry is None or entry.operation != operation:
            raise ReplayError("no recording matches this provider request")
        return entry.model_copy(deep=True).response


def write_recording(
    path: Path,
    origin: Literal["synthetic_baseline", "sanitized_live_smoke"],
    calls: Iterable[tuple[Operation, Wire, Wire]],
    *,
    compact: bool = False,
) -> None:
    entries: dict[str, Entry] = {}
    for operation, request, response in calls:
        entry = Entry(
            operation=operation,
            request_sha256=request_key(operation, request),
            response_sha256=fingerprint(response),
            response=response,
        )
        previous = entries.get(entry.request_sha256)
        if previous is not None and previous.response_sha256 != entry.response_sha256:
            raise ReplayError("conflicting replay responses for the same provider request")
        entries[entry.request_sha256] = entry
    recording = Recording(version=FORMAT_VERSION, origin=origin, entries=list(entries.values()))
    path.write_text(
        recording.model_dump_json(indent=None if compact else 2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

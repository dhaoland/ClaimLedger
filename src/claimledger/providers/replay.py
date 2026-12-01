import json
from collections.abc import Iterable
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

type Wire = dict[str, Any]
type Operation = Literal["chat", "embed", "rerank"]
type RecordingOrigin = Literal["synthetic_baseline", "sanitized_live_smoke", "sanitized_live"]
FORMAT_VERSION = 1
recording_scope = ContextVar("recording_scope", default="")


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
    key = {"operation": operation, "version": FORMAT_VERSION, "body": request}
    if operation == "chat" and (scope := recording_scope.get()):
        key["scope"] = scope
    return fingerprint(key)


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    response_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    operation: Operation
    response: Wire


class Recording(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: Literal[1]
    origin: RecordingOrigin
    entries: list[Entry] = Field(min_length=1)


class ReplayTransport:
    def __init__(self, path: Path) -> None:
        self.misses: set[str] = set()
        try:
            recording = Recording.model_validate_json(path.read_bytes())
            self.origin = recording.origin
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
        key = request_key(operation, request)
        entry = self.entries.get(key)
        if entry is None or entry.operation != operation:
            self.misses.add(key)
            raise ReplayError("no recording matches this provider request")
        if entry.response.get("error") == "provider_error":
            raise ProviderError("recorded live provider failure")
        return entry.model_copy(deep=True).response


def write_recording(
    path: Path,
    origin: RecordingOrigin,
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
    save_entries(path, origin, entries.values(), compact=compact)


def save_entries(
    path: Path, origin: RecordingOrigin, entries: Iterable[Entry], *, compact: bool
) -> None:
    recording = Recording(version=FORMAT_VERSION, origin=origin, entries=list(entries))
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(
        recording.model_dump_json(indent=None if compact else 2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    pending.replace(path)

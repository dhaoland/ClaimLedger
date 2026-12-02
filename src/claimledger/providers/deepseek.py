from typing import Literal, cast

from openai import APIError, AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel, Field, ValidationError

from claimledger.providers.replay import Operation, ProviderError, Transport, Wire

type Mode = Literal["fast", "vision", "reasoning"]
MODEL = "deepseek-flash"


class Usage(BaseModel):
    prompt_tokens: int = Field(strict=True, ge=0)
    completion_tokens: int = Field(strict=True, ge=0)
    total_tokens: int = Field(strict=True, ge=0)
    prompt_cache_hit_tokens: int | None = Field(default=None, strict=True, ge=0)
    prompt_cache_miss_tokens: int | None = Field(default=None, strict=True, ge=0)


class ChatResult(BaseModel):
    content: str = Field(min_length=1)
    usage: Usage
    reasoning_present: bool


class ChatMessage(BaseModel):
    role: Literal["assistant"]
    content: str = Field(min_length=1)
    reasoning_content: str | None = None


class ChatChoice(BaseModel):
    finish_reason: Literal["stop"]
    message: ChatMessage


class ChatResponse(BaseModel):
    object: Literal["chat.completion"]
    model: str = Field(min_length=1)
    choices: list[ChatChoice] = Field(min_length=1, max_length=1)
    usage: Usage

    def result(self) -> ChatResult:
        message = self.choices[0].message
        return ChatResult(
            content=message.content,
            usage=self.usage,
            reasoning_present=bool(message.reasoning_content),
        )

    def sanitized_wire(self, known_content: str) -> Wire:
        return {
            "id": "sanitized-smoke",
            "object": self.object,
            "model": MODEL,
            "created": 0,
            "usage": self.usage.model_dump(exclude_none=True),
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "logprobs": None,
                    "message": {
                        "role": "assistant",
                        "content": known_content,
                        "reasoning_content": "[redacted]"
                        if self.result().reasoning_present
                        else None,
                    },
                }
            ],
        }


def chat_request(
    system: str, prompt: str, mode: Mode = "fast", image_url: str | None = None
) -> Wire:
    if (mode == "vision") != (image_url is not None):
        raise ValueError("vision mode requires an image URL")
    content: str | list[Wire] = prompt
    if image_url is not None:
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]
    request: Wire = {
        "model": MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        "thinking": {"type": "enabled" if mode == "reasoning" else "disabled"},
        "response_format": {"type": "json_object"},
        "max_tokens": 6144 if mode == "reasoning" else 1024,
        "stream": False,
    }
    if mode == "reasoning":
        request["reasoning_effort"] = "high"
    return request


class DeepSeekTransport:
    def __init__(self, client: AsyncOpenAI) -> None:
        self.client = client

    async def exchange(self, operation: Operation, request: Wire) -> Wire:
        if operation != "chat":
            raise ProviderError("operation is unavailable for this live provider")
        extra: Wire = {"thinking": request["thinking"]}
        if "reasoning_effort" in request:
            extra["reasoning_effort"] = request["reasoning_effort"]
        try:
            response = await self.client.chat.completions.create(
                model=request["model"],
                messages=cast(list[ChatCompletionMessageParam], request["messages"]),
                response_format=request["response_format"],
                max_tokens=request["max_tokens"],
                stream=False,
                extra_body=extra,
            )
        except APIError as error:
            raise ProviderError(f"DeepSeek request failed ({type(error).__name__})") from None
        return response.model_dump(mode="json", exclude_none=True)


class ChatProvider:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    async def complete(self, request: Wire) -> ChatResult:
        response = await self.transport.exchange("chat", request)
        choices = response.get("choices", [])
        if len(choices) == 1 and choices[0].get("finish_reason") == "length":
            extended = {**request, "max_tokens": request["max_tokens"] * 2}
            response = await self.transport.exchange("chat", extended)
        try:
            return ChatResponse.model_validate(response).result()
        except ValidationError:
            raise ProviderError("invalid or incomplete chat response") from None

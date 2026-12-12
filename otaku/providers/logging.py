"""What the package records, as the app's logs take it: the seam a
client hands its halves (`RequestSink`) — every half that sends a
request records it there, and how it ended — and what a request came to
(`Stats`); and the seam the transport files a failure with
(`ErrorSink`).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass
class Stats:
    """What one request came to, filled as it goes — a completion's
    stream, a decision, a drawing: the usage report's tokens where the
    model counts them, and the time; for a stream, the two spans that
    split a turn — the wait for the first token (the prefill) and the
    rest (the generation, whose tok/s is completion_tokens over the
    difference)."""

    prompt_tokens: int | None = None
    # Generated, reasoning included where the engine counts it so — the
    # wire's own word for them.
    completion_tokens: int | None = None
    # Of prompt_tokens, served from the provider's cache; None where the
    # provider reports nothing.
    cached_tokens: int | None = None
    first_token_seconds: float | None = None  # request sent → first token; None when none came
    total_seconds: float = 0.0  # request sent → stream ended
    # Why the model stopped, in the wire's word: "stop" for its own end
    # or a stop word, "length" for the reply limit — a reply cut short,
    # mid-sentence, that every engine reports the same way; None where
    # the stream ended without a word (cut, failed, or never said).
    finish_reason: str | None = None


class RequestSink(Protocol):
    """Where requests and their answers are recorded — the injected
    seam the app's request log satisfies, a mirror of
    `logging.RequestLog` method for method. `record_request` returns
    the id the answer is later filed under; `record_response` files what
    the request came to: the status, its `Stats`, the answer's text and
    reasoning."""

    def record_request(self, provider: str, purpose: str, body: dict[str, object]) -> str: ...

    def record_response(
        self,
        provider: str,
        purpose: str,
        request_id: str,
        *,
        status: str,
        stats: Stats,
        text: str,
        reasoning: str = "",
    ) -> None: ...


class ErrorSink(Protocol):
    """Where a failure is filed — a mirror of `logging.ErrorLog`, method
    for method: `record` appends the exception's traceback, its cause
    chained, under a `context` line, which the transport writes as the
    provider and the purpose the request served. Never raises."""

    def record(self, context: str, exc: BaseException) -> Path: ...

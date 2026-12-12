"""One warm-up run (`WarmUpRun`): the next turn's exact request, as the
backend assembled it, sent with max_tokens=1, so the engine reads it
into its cache while the reader still reads. LOCAL engines only: a
hosted catalog keeps no per-session cache an OpenAI-compatible request
could warm — the same request there is a full context window BILLED for
one token — nor does the generic provider, whose url could name one. The
model is loaded first where it is cold, as the turn loads it, and the
request is sent only where the window it loads with is the one the
request was cut to: the next turn cuts to the window it finds, and a
prefix cut to another warms nothing. `log` (the agents log) stays
content-free: ids and counts, never prose.
"""

import threading
from collections.abc import Callable, Sequence

from otaku.agents.base.run import AgentLog
from otaku.agents.warm_up.job import WarmUpJob, WarmUpResult, WarmUpStatus
from otaku.logging import LogLevel
from otaku.providers import Locality, OpenAIClient, ProviderError, Stats, WireMessage
from otaku.store import Store


class WarmUpRun:
    """One warm-up of one story's next request on the turns' model, plus
    the channels it reports through. `run` is the whole of it."""

    def __init__(
        self,
        store: Store,
        client: OpenAIClient,
        job: WarmUpJob,
        *,
        cancel: threading.Event,
        say: Callable[[str], None],
        log: AgentLog,
    ) -> None:
        self._store = store
        self._client = client
        self._job = job
        self._cancel = cancel
        self._say = say
        self._log = log

    def run(self) -> WarmUpResult:
        """The warm-up: skipped off a local engine, or where the model
        loads with a window other than the one the request was cut to;
        stopped at once where the run is cancelled."""
        job, client = self._job, self._client
        if client.locality_of(job.model) is not Locality.LOCAL:
            return WarmUpResult(WarmUpStatus.SKIPPED)
        self._say("warming the prompt cache")
        try:
            found = client.models.ready(job.model, on_idle=lambda: not self._cancel.is_set())
            if self._cancel.is_set():
                return WarmUpResult(WarmUpStatus.CANCELLED)
            context_window = found.context_window if found else None
            if context_window != job.context_window:
                self._log(
                    f"skipped (story {job.story_id}): the window is {context_window}, "
                    f"the request was cut to {job.context_window}"
                )
                return WarmUpResult(WarmUpStatus.SKIPPED)
            final = self._prefill(job.prompt.as_chat())
        except ProviderError as e:
            self._log(f"request failed (story {job.story_id}): {type(e).__name__}", LogLevel.ERROR)
            return WarmUpResult(WarmUpStatus.FAILED, error=str(e) or type(e).__name__)
        if self._cancel.is_set():
            return WarmUpResult(WarmUpStatus.CANCELLED)
        if final is not None:
            self._store.usage.record(
                client.config.name,
                job.model,
                "warm",
                story_id=job.story_id,
                prompt_tokens=final.prompt_tokens,
                completion_tokens=final.completion_tokens,
                cached_tokens=final.cached_tokens,
                duration_seconds=final.total_seconds,
            )
        return WarmUpResult(WarmUpStatus.DONE)

    def _prefill(self, wire: Sequence[WireMessage]) -> Stats | None:
        """The one-token completion: what the engine read is the point, not
        the answer. Cut where the run is cancelled, a prefill in flight
        included; its stats where they came."""
        stream = self._client.completion.chat(
            self._job.model,
            wire,
            {"temperature": 0, "max_tokens": 1},
            thinking_level=self._job.thinking_level,
            purpose="warm",
            watched=False,
            on_idle=lambda: not self._cancel.is_set(),
        )
        final: Stats | None = None
        try:
            for chunk in stream:
                if self._cancel.is_set():
                    return None  # finally closes the stream → the engine stops
                if isinstance(chunk, Stats):
                    final = chunk
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()
        return final

"""One warm-up run, tested from the module's contract.

The warm-up sends the next turn's exact request — the prompt the job
carries, as the chat — with one token to answer, at the turns' thinking
level, so the engine reads it into its cache. A local engine only: a
hosted model is skipped. The model is loaded first, as the turn loads
it, and the request is sent only where it loads with the window the
request was cut to — another window, or none known, skips it. A cancel
stops it, the load or the prefill in flight, which records nothing. Its
usage is recorded against the story, and a request the engine refuses is
a failed run.
"""

import threading
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from otaku.agents.warm_up.job import WarmUpJob, WarmUpStatus
from otaku.agents.warm_up.run import WarmUpRun
from otaku.context.prompt import AssembledPrompt, PromptPiece, PromptPieceMetadata, Provenance
from otaku.providers import Locality, ProviderError, Stats

PROMPT = AssembledPrompt(
    pieces=(
        PromptPiece(
            role="system", text="Be terse.", metadata=PromptPieceMetadata(Provenance.SYSTEM)
        ),
        PromptPiece(
            role="user",
            text="I knock.",
            metadata=PromptPieceMetadata(Provenance.MESSAGE, message_id=1),
        ),
    ),
    story_framing="",
    limit=8192,
    transcript_tokens=4,
    head=1,
    middle=0,
    tail=0,
    tail_target=150,
    scenes_rolled_up=0,
)


@dataclass
class Engine:
    """A client as the warm-up asks it: where the model runs, its load,
    and the one-token chat — each call recorded."""

    locality: Locality = Locality.LOCAL
    window: int | None = 8192
    refusal: ProviderError | None = None
    cancel_on_load: threading.Event | None = None
    cancel_on_read: threading.Event | None = None  # set as the engine reads the prompt
    asked: list[dict[str, Any]] = field(default_factory=list)
    loads: int = 0
    closed: bool = False

    def __post_init__(self) -> None:
        self.models = SimpleNamespace(ready=self._ready)
        self.completion = SimpleNamespace(chat=self._chat)
        self.config = SimpleNamespace(name="omlx")

    def locality_of(self, model: str) -> Locality:
        return self.locality

    def _ready(self, model: str, on_idle: Any = None) -> Any:
        self.loads += 1
        if self.cancel_on_load is not None:
            self.cancel_on_load.set()
        return SimpleNamespace(context_window=self.window)

    def _chat(self, model: str, wire: Any, params: dict[str, Any], **kwargs: Any) -> Any:
        if self.refusal is not None:
            raise self.refusal
        self.asked.append({"model": model, "wire": list(wire), "params": params, **kwargs})
        engine = self

        class Stream:
            def __iter__(self) -> Any:
                if engine.cancel_on_read is not None:
                    engine.cancel_on_read.set()
                    yield "…"
                yield Stats(prompt_tokens=120, completion_tokens=1, cached_tokens=100)

            def close(self) -> None:
                engine.closed = True

        return Stream()


class Usage:
    def __init__(self) -> None:
        self.recorded: list[tuple[Any, ...]] = []

    def record(self, *args: Any, **kwargs: Any) -> None:
        self.recorded.append((args, kwargs))


def run(engine: Engine, *, window: int | None = 8192, cancel: threading.Event | None = None):
    usage = Usage()
    store = SimpleNamespace(usage=usage)
    job = WarmUpJob(
        provider="omlx",
        model="m",
        thinking_level="low",
        story_id=3,
        prompt=PROMPT,
        context_window=window,
    )
    logged: list[str] = []
    result = WarmUpRun(
        store,  # type: ignore[arg-type]
        engine,  # type: ignore[arg-type]
        job,
        cancel=cancel or threading.Event(),
        say=lambda line: None,
        log=lambda message, level=None: logged.append(message),
    ).run()
    return result, usage, logged


class TestWarmUp:
    def test_the_turns_request_is_sent_with_one_token_at_the_turns_level(self) -> None:
        engine = Engine()
        result, _, _ = run(engine)
        assert result.status is WarmUpStatus.DONE
        (asked,) = engine.asked
        assert asked["wire"] == list(PROMPT.as_chat())
        assert asked["params"] == {"temperature": 0, "max_tokens": 1}
        assert (asked["thinking_level"], asked["purpose"], asked["watched"]) == (
            "low",
            "warm",
            False,
        )
        assert engine.closed

    def test_its_usage_is_recorded_against_the_story(self) -> None:
        _, usage, _ = run(Engine())
        ((args, kwargs),) = usage.recorded
        assert args == ("omlx", "m", "warm")
        assert kwargs["story_id"] == 3 and kwargs["cached_tokens"] == 100

    def test_a_hosted_model_is_skipped_unasked(self) -> None:
        engine = Engine(locality=Locality.REMOTE)
        result, usage, _ = run(engine)
        assert result.status is WarmUpStatus.SKIPPED
        assert (engine.loads, engine.asked, usage.recorded) == (0, [], [])

    def test_another_window_skips_it_after_the_load(self) -> None:
        engine = Engine(window=4096)
        result, _, logged = run(engine, window=8192)
        assert result.status is WarmUpStatus.SKIPPED
        assert engine.loads == 1 and engine.asked == []
        assert logged == ["skipped (story 3): the window is 4096, the request was cut to 8192"]

    def test_a_window_neither_side_knows_is_the_same_window(self) -> None:
        assert run(Engine(window=None), window=None)[0].status is WarmUpStatus.DONE

    def test_a_cancel_during_the_load_sends_nothing(self) -> None:
        cancel = threading.Event()
        engine = Engine(cancel_on_load=cancel)
        result, _, _ = run(engine, cancel=cancel)
        assert result.status is WarmUpStatus.CANCELLED
        assert engine.asked == []

    def test_a_cancel_during_the_prefill_cuts_it_and_records_nothing(self) -> None:
        cancel = threading.Event()
        engine = Engine(cancel_on_read=cancel)
        result, usage, _ = run(engine, cancel=cancel)
        assert result.status is WarmUpStatus.CANCELLED
        assert engine.closed and usage.recorded == []

    def test_a_refused_request_fails_the_run(self) -> None:
        result, usage, _ = run(Engine(refusal=ProviderError("The engine refused.")))
        assert result.status is WarmUpStatus.FAILED
        assert result.failed and result.error == "The engine refused."
        assert usage.recorded == []

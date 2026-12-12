"""The completion half of every client: the protocol's two streams,
`/chat/completions` and `/completions`, the token counts where an
engine has them, and the class knowledge of the wire — the fields a
reasoning effort rides on, whether prompt-cache marks are honoured,
whether tokens are counted — and how a thinking level is spelled on
each request field an engine reads (`build_reasoning_fields`; the
fields by name, the `…_KNOB`s), and a catalog's effort words read into
the vocabulary (`from_wire`).

A stream yields `Reasoning` and `Text` deltas, then one `Stats`. A 400
to the reasoning knobs is retried once without them; a stream that
ends without `[DONE]` is a lost connection; closing a stream closes
the connection, which stops the server. Every request and its answer
are filed with the `RequestSink`, a stream's failure with the
transport, past the retry; bursty output is paced (`smoothing`) unless
nobody watches. A chat may be held to a JSON schema (`response_format`),
for a model listed as able to be. The half reads the server off its
config and asks it through the transport it is handed; of the model half
it reads what a model honours, off its cache, and nothing else.
"""

import contextlib
import json
import time
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from typing import Any, ClassVar, final

from otaku.providers.base import smoothing
from otaku.providers.base.client import Bounds
from otaku.providers.base.completion import (
    EFFORT_LEVELS,
    SWITCH_LEVELS,
    Chunk,
    PicturesRide,
    Reasoning,
    Reply,
    Text,
    WireMessage,
    budget_of,
)
from otaku.providers.base.models import ProviderModels
from otaku.providers.errors import DeclinedError, ProviderError, StatusError, UnreachableError
from otaku.providers.logging import RequestSink, Stats
from otaku.providers.openai import frames, requests
from otaku.providers.transport.http import ASK_TIMEOUT, REPLY_TIMEOUT, Cut, Http, StreamCut
from otaku.settings.providers import ProviderConfig

# What a stream reads off each frame: (reasoning, text) deltas.
_DeltaReader = Callable[[dict[str, Any]], tuple[str, str]]


# The request fields a level may go out on, as the path each takes in
# the body; each engine's completion half declares which its engine
# reads. By name, which is by shape.
#
# A budget in tokens, enforced by the engine's own sampler whatever the
# template reads: the one off switch that holds on every thinking
# model, and the budget a level names. Carried as 0 for off, as the
# number for a budget, and not at all for a rung or on. omlx's
# spelling, OpenRouter's (in its reasoning object, spent as the model
# takes it) and llama.cpp's (KoboldCpp takes it as an alias).
BUDGET_KNOB = "thinking_budget"
BUDGET_MAX_TOKENS_KNOB = "reasoning.max_tokens"
BUDGET_TOKENS_KNOB = "thinking_budget_tokens"
# The rung by name: OpenAI's field, and the same word as a template
# variable — what the templates that grade their reasoning (gpt-oss's)
# read, and what an engine that forwards chat_template_kwargs verbatim
# (llama.cpp, omlx) reads at all. For none too: the flag alone is not
# the off switch — a template that reads no flag turns its reasoning
# off on the word (Cohere's), and one that reads neither is switched
# off by the budget.
EFFORT_KNOB = "reasoning_effort"
EFFORT_TEMPLATE_KNOB = "chat_template_kwargs.reasoning_effort"
# The switch's position: the template's flag, false for off.
SWITCH_TEMPLATE_KNOB = "chat_template_kwargs.enable_thinking"

# The parameters every OpenAI endpoint reads, by the app's names — the
# ones `/set` takes (`backend.app.core.services.PARAMETERS`), which the body
# carries as they are.
PROTOCOL_PARAMS: frozenset[str] = frozenset(
    {"temperature", "top_p", "max_tokens", "presence_penalty", "frequency_penalty", "seed", "stop"}
)
# The three beyond the protocol; an engine declares the ones its
# endpoint reads. `top_k` and `min_p` are llama.cpp's names;
# `repetition_penalty` is omlx's and the catalogs' — llama.cpp and LM
# Studio read it as `repeat_penalty`, which their `_convert_params`
# respell.
SAMPLER_PARAMS: frozenset[str] = frozenset({"top_k", "min_p", "repetition_penalty"})
# The spellings a refusal of a sampler would name.
_SAMPLER_WORDS: frozenset[str] = SAMPLER_PARAMS | {"repeat_penalty"}


class OpenAICompletion:
    # ---------- class knowledge: what is true of the engine's wire ----------

    # The parameter bounds the engine holds where they differ from the
    # app's table: the local engines take any temperature and penalty,
    # NanoGPT no top_k below 1, KoboldCpp no repetition penalty below 1.
    bounds: ClassVar[dict[str, Bounds]] = {}
    # The parameters the wire reads, out of the app's — and the only
    # ones that go out (`_wire_params`): one outside the set is left
    # behind, since the engine would keep its default either way and a
    # strict server would refuse the field. A model is served by more
    # than one provider and its saved parameters are one set, so the
    # app hands every one over and the engine takes its own. The base
    # is the protocol's own, which every endpoint reads (Ollama's reads
    # nothing more); an engine adds what its server reads beyond it.
    # `_convert_params` respells, it never adds or drops.
    supported_params: ClassVar[frozenset[str]] = PROTOCOL_PARAMS

    # Honours prompt-cache breakpoints (`cache_control` on content
    # parts: Anthropic's marking, forwarded by OpenRouter). The
    # section's `prompt_cache` key ("off" | "5m" | "1h") modulates it,
    # never enables it where the engine cannot.
    can_mark_cache: ClassVar[bool] = False
    # The request fields a reasoning effort goes out on: the protocol's
    # `reasoning_effort`, the chat template's flag, or both; none for
    # an engine that reads neither.
    chat_reasoning_knobs: ClassVar[frozenset[str]] = frozenset({EFFORT_KNOB})
    # The chat knobs left unsent for off, the others saying it: an
    # engine that misreads one of them there. The base names none.
    chat_knobs_unsent_for_off: ClassVar[frozenset[str]] = frozenset()
    # The same for the text wire, where no template stands between the
    # prompt and the model; the base sends nothing there.
    text_reasoning_knobs: ClassVar[frozenset[str]] = frozenset()
    # Whether `count_chat_tokens` and `count_text_tokens` answer — the
    # engine's fact, not a model's.
    can_count_tokens: ClassVar[bool] = False
    # Where a picture ends up on this engine's wire: on the message it
    # was sent on, or gathered with every other picture in the request
    # onto the latest prompt — omlx's VLM prompt building at 0.6, which
    # cannot keep two turns' pictures apart and shows the model one
    # stacked image. Not a capability: a quirk of one engine's wire,
    # written on that client. Never NONE here: that is the model's.
    pictures_ride: ClassVar[PicturesRide] = PicturesRide.EACH

    def __init__(
        self,
        config: ProviderConfig,
        http: Http,
        *,
        request_sink: RequestSink | None,
        smooth: bool,
        models: ProviderModels | None = None,
    ) -> None:
        self._config = config
        self._http = http
        self._request_sink = request_sink
        self._smooth = smooth
        # The model half, for what a model honours of the parameters:
        # a catalog states it per route, and the wire sends only that.
        # Without one — a half on its own — the wire's set is the word.
        self._models = models

    # ---------- the protocol ----------

    @final
    def chat(
        self,
        model: str,
        messages: Sequence[WireMessage],
        params: dict[str, object],
        *,
        thinking_level: str | None = None,
        schema: Mapping[str, object] | None = None,
        timeout: float = REPLY_TIMEOUT,
        purpose: str = "chat",
        watched: bool = True,
        on_idle: Callable[[], bool | None] | None = None,
    ) -> Reply:
        """Stream one chat completion: Reasoning and Text deltas, then a
        final Stats. `thinking_level` is a thinking level in `base.completion`'s
        vocabulary — a rung, off or on, a budget — sent on every knob
        the engine reads; `schema` is a JSON schema the answer is held
        to, sent for a model listed as able to be and left out for any
        other, whose answer the caller reads as it comes;
        `watched=False` skips the pacing for a call nobody watches, so
        its cancel is not delayed. `on_idle` is ticked
        while the reply is waited on — before the first token above all
        — and may answer False to say nobody reads any more: the stream
        ends as cancelled then, its request cut. Given, it is ticked
        whether the reply is paced or not; without it, and without the
        pacing, the caller's own thread is in the read and nothing
        ticks."""
        body, knobs = self._chat_request(model, messages, params, thinking_level=thinking_level)
        if schema is not None and self._can_hold_schema(model):
            body["response_format"] = requests.response_format(purpose, schema)
        url = f"{self._config.url}/chat/completions"
        return self._relayed(
            url, body, knobs, purpose, timeout, frames.chat_delta, watched, on_idle
        )

    @final
    def text(
        self,
        model: str,
        prompt: str,
        params: dict[str, object],
        *,
        thinking_level: str | None = None,
        timeout: float = REPLY_TIMEOUT,
        purpose: str = "chat",
        watched: bool = True,
        on_idle: Callable[[], bool | None] | None = None,
    ) -> Reply:
        """Stream one text completion: the prompt continued where it
        ends, Text deltas then a final Stats. `thinking_level` goes out on the
        engine's text knobs. Whatever the model reasons arrives
        inline, in the text — nothing stands between the prompt and
        the model to tell a thought from the rest."""
        body = requests.text_completion_body(model, prompt, self._wire_params(params, model))
        knobs = build_reasoning_fields(thinking_level, self.text_reasoning_knobs)
        url = f"{self._config.url}/completions"
        return self._relayed(
            url, body, knobs, purpose, timeout, frames.completion_delta, watched, on_idle
        )

    def _relayed(
        self,
        url: str,
        body: dict[str, object],
        knobs: dict[str, object],
        purpose: str,
        timeout: float,
        read_delta: _DeltaReader,
        watched: bool,
        on_idle: Callable[[], bool | None] | None,
    ) -> Reply:
        """The reply, read under a cut whenever a thread other than the
        reader's will hold the stream — the pacing's pump for a watched
        reply, the tick's for a caller with `on_idle` — and through the
        relay then: a pump thread reading, the caller's emitting and
        ticking `on_idle`, paced only for a reader watching. Without
        either, the caller's own thread reads and nobody could cut it."""
        stats = Stats()
        cut = Cut() if on_idle is not None or (watched and self._smooth) else None
        stream = self._stream(url, body, knobs, purpose, timeout, read_delta, stats, cut)
        if cut is None:
            return Reply(stream, stats)
        paced = watched and self._smooth
        return Reply(smoothing.smoothen(stream, on_idle, cut.cut, paced=paced), stats)

    def count_chat_tokens(
        self,
        model: str,
        messages: Sequence[WireMessage],
        *,
        thinking_level: str | None = None,
        timeout: float = ASK_TIMEOUT,
    ) -> int | None:
        """How many tokens the chat wire would spend on `messages`, as
        the engine itself counts them, of the request a turn would send:
        `thinking_level` on the knobs and each message's pictures on it, where
        the engine's count renders them. None where it cannot say, which
        the base cannot. Best level: a caller keeps its estimate for
        None."""
        return None

    def count_text_tokens(
        self, model: str, prompt: str, timeout: float = ASK_TIMEOUT
    ) -> int | None:
        """How many tokens the text wire would spend on `prompt` — None
        where the engine cannot say, which the base cannot."""
        return None

    # ---------- streaming ----------

    def honoured(self, model: str) -> frozenset[str]:
        """The app's parameters that reach `model`: the ones this wire
        reads (`supported_params`), and among those, where a catalog
        states the model's own (`ModelCapabilities.supported_params`),
        the ones it honours — the rest it would drop, silently. Off the
        cache, as listed; the wire's whole set for a model not listed."""
        found = self._models.cached(model) if self._models is not None else None
        stated = found.capabilities.supported_params if found and found.capabilities else None
        return self.supported_params if stated is None else self.supported_params & stated

    def _can_hold_schema(self, model: str) -> bool:
        """Whether `model`'s answer can be held to a JSON schema, as
        listed (`ModelCapabilities.structured_output`) — off the cache;
        no for a model not listed, or one whose engine cannot say."""
        found = self._models.cached(model) if self._models is not None else None
        caps = found.capabilities if found is not None else None
        return caps is not None and caps.structured_output is True

    def _wire_params(self, params: dict[str, object], model: str) -> dict[str, object]:
        """The params as they go out: the ones that reach `model`
        (`honoured`), spelled the engine's way (`_convert_params`)."""
        reaching = self.honoured(model)
        return self._convert_params({k: v for k, v in params.items() if k in reaching})

    def _chat_request(
        self,
        model: str,
        messages: Sequence[WireMessage],
        params: dict[str, object],
        *,
        thinking_level: str | None,
    ) -> tuple[dict[str, object], dict[str, object]]:
        """The chat request as the wire gets it: the body, and the
        reasoning knobs beside it — apart, since a 400 to the knobs
        sends the body again without them. What a turn sends, and what
        a count is asked to count."""
        body = requests.chat_completion_body(
            model,
            messages,
            self._wire_params(params, model),
            cache_ttl=self._cache_ttl(),
        )
        knobs = build_reasoning_fields(
            thinking_level,
            self.chat_reasoning_knobs,
            unsent_for_off=self.chat_knobs_unsent_for_off,
        )
        return body, knobs

    def _cache_ttl(self) -> str | None:
        """The prompt-cache TTL to mark with, or None: the engine must
        honour markers and the section must not have said off. Chat
        only — a marker is a content part of a message, and the text
        wire has no message to put one on."""
        if not self.can_mark_cache or self._config.prompt_cache == "off":
            return None
        return self._config.prompt_cache or "5m"

    def _stream(
        self,
        url: str,
        body: dict[str, object],
        knobs: dict[str, object],
        purpose: str,
        timeout: float,
        read_delta: _DeltaReader,
        stats: Stats,
        cut: Cut | None = None,
    ) -> Iterator[Chunk]:
        """The request with its reasoning `knobs`, and — should a 400
        refuse it before anything streamed, naming a knob — once more
        without them: "none" cannot be sent to a model whose reasoning
        is mandatory, and some engines reject the field outright. The
        second take is filed as such, with the refusal's words: sent
        bare, the engine keeps its default, which for a model that
        insists on reasoning is reasoning — visible on screen as the
        thought it streams, and in the log as this note. A 400 that
        names no knob (a context overflow) is the answer, sent once; a
        take that yielded is never retried, since its words are on
        someone's screen. The same once more for a sampler: a strict
        server (OpenAI's own, behind the generic provider) refuses a
        field it does not know by name, and the take goes out again
        without the samplers. Nothing named, one take. A failure is
        filed as it escapes — past the retry, so a 400 that was sent
        again was no failure."""
        try:
            first = self._generate(url, {**body, **knobs}, purpose, timeout, read_delta, stats, cut)
            yielded = False
            try:
                # Closed the moment the consumer lets go, not at collection:
                # cancel-and-keep records the partial right then.
                with contextlib.closing(first):
                    for chunk in first:
                        yielded = True
                        yield chunk
            except StatusError as e:
                # The server's whole sentence, not the cut a reader is
                # shown: the word can sit past the cut. Less the model's
                # own name: an id may spell "thinking" (NanoGPT's
                # `:thinking` models) and a 400 that echoes it — a context
                # overflow — names no knob.
                sentence = (e.detail or str(e)).lower()
                sentence = sentence.replace(str(body.get("model", "")).lower(), "")
                knob_refused = bool(knobs) and any(
                    word in sentence for word in self._refusal_words(knobs)
                )
                # A strict server (OpenAI's own, behind the generic
                # provider) refuses a sampler it does not know by name:
                # sent again without the samplers, the knobs kept.
                samplers = {k for k in body if k in _SAMPLER_WORDS}
                sampler_refused = bool(samplers) and any(word in sentence for word in samplers)
                if yielded or e.status != 400 or not (knob_refused or sampler_refused):
                    raise
                again = (
                    {k: v for k, v in body.items() if k not in samplers}
                    if sampler_refused
                    else body
                )
                again_knobs = {} if knob_refused else knobs
                dropped = " and ".join(
                    what
                    for what, went in (
                        ("the reasoning knobs", knob_refused),
                        ("the samplers", sampler_refused),
                    )
                    if went
                )
                yield from self._generate(
                    url,
                    {**again, **again_knobs},
                    purpose,
                    timeout,
                    read_delta,
                    stats,
                    cut,
                    retried=f"sent again without {dropped}: {e}",
                )
        except ProviderError as e:
            self._http.record(e, purpose)
            raise

    def _generate(
        self,
        url: str,
        body: dict[str, object],
        purpose: str,
        timeout: float,
        read_delta: _DeltaReader,
        stats: Stats,
        cut: Cut | None = None,
        retried: str = "",
    ) -> Generator[Chunk, None, None]:
        """One take: the request recorded, the wire read, and the answer
        filed under the request's id — once, however it ends: the clean
        end, the consumer closing it (the cancel-and-keep door), a cut
        it asked for from another thread, or a failure. What had
        arrived rides along either way, in `stats` — the caller's, filled
        as the stream goes and yielded whole at a clean end, so a caller
        that stopped reading still holds what came. `retried` is the
        note a second take is filed with — what was dropped, and the
        refusal that made it — so the log says why."""
        name = self._config.name
        request_id = ""
        if self._request_sink is not None:
            request_id = self._request_sink.record_request(name, purpose, body)
        start = time.monotonic()
        text: list[str] = []
        thoughts: list[str] = []
        trouble: list[str] = []
        lines = self._http.stream(url, body, timeout=timeout, cut=cut)
        events = self._events(lines, name)
        # A close before the end is a cancel: GeneratorExit is no
        # Exception, so it leaves the word as it is.
        status = "cancelled"
        try:
            try:
                for event in events:
                    usage = self._read_usage(event)
                    if usage is not None:
                        # Each count as the report states it: a later
                        # report that states one alone leaves the others.
                        prompt, completion, cached = usage
                        if prompt is not None:
                            stats.prompt_tokens = prompt
                        if completion is not None:
                            stats.completion_tokens = completion
                        if cached is not None:
                            stats.cached_tokens = cached
                    sentence = frames.trouble(event)
                    if sentence and sentence not in trouble:
                        trouble.append(sentence)
                    reason = frames.finish(event)
                    if reason:
                        stats.finish_reason = reason
                    thought, content = read_delta(event)
                    if (thought or content) and stats.first_token_seconds is None:
                        stats.first_token_seconds = time.monotonic() - start
                    if thought:
                        thoughts.append(thought)
                        yield Reasoning(thought)
                    if content:
                        text.append(content)
                        yield Text(content)
            except UnreachableError:
                # An engine that reports its trouble mid-stream (llama.cpp)
                # ends without [DONE]: the trouble is the answer, not the
                # lost connection that follows it.
                if not trouble:
                    raise
            if trouble:
                raise DeclinedError(" ".join(trouble))
            status = "ok" if not retried else f"ok, {retried}"
        except StreamCut:
            return  # the consumer cut the read: cancelled, as the word stands
        except Exception as e:
            # The provider's sentence where there is one; a bug's type name.
            status = f"failed: {e if isinstance(e, ProviderError) else type(e).__name__}"
            raise
        finally:
            # Deterministically, not at collection: the connection closes
            # the moment the consumer lets go, and the server stops. A
            # close that fails is no reason to leave the answer unfiled.
            with contextlib.suppress(ProviderError):
                lines.close()
            stats.total_seconds = time.monotonic() - start
            if self._request_sink is not None and request_id:
                self._request_sink.record_response(
                    name,
                    purpose,
                    request_id,
                    status=status,
                    stats=stats,
                    text="".join(text),
                    reasoning="".join(thoughts),
                )
        yield stats

    @staticmethod
    def _refusal_words(knobs: dict[str, object]) -> set[str]:
        """The field names a refusal of `knobs` would mention: each key,
        nested ones included, and the stems a sentence uses without the
        field — OpenRouter's "reasoning" for a mandatory one, Ollama's
        "thinking" for a model without any."""
        words = {"reasoning", "thinking"}
        for key, value in knobs.items():
            words.add(key)
            if isinstance(value, dict):
                words.update(value)
        return words

    @staticmethod
    def _events(lines: Iterator[str], name: str) -> Generator[dict[str, Any], None, None]:
        """The protocol's frames off a stream's lines: each `data:` line's
        JSON, up to `[DONE]`; anything else — comments, keepalives, a line
        that will not parse — is skipped, except a bare JSON object
        carrying `error`: a server that answers a wrong path with a 200
        and one of those (LM Studio's "Unexpected endpoint") sent a frame
        in all but name, and its sentence beats "lost the connection".
        Lines that run out without `[DONE]` are a lost connection: every
        engine sends it on a clean end, and Ollama closes without it
        after swallowing a runner's error mid-reply."""
        for line in lines:
            if not line.startswith("data:"):
                event = _object(line)
                if event is not None and "error" in event:
                    yield event
                continue
            payload = line[len("data:") :].strip()
            if payload == "[DONE]":
                return
            event = _object(payload)
            if event is not None:
                yield event
        raise UnreachableError(f"Lost the connection to {name}.")

    # ---------- the hooks ----------

    def _convert_params(self, params: dict[str, object]) -> dict[str, object]:
        """The params as this engine spells them: the app sends
        `repetition_penalty`, which llama.cpp and LM Studio read only as
        `repeat_penalty`. A respelling only — what the engine reads at
        all is `supported_params`. The base spells nothing differently."""
        return params

    def _read_usage(self, event: dict[str, Any]) -> frames.Usage | None:
        """The usage report on a frame, or None: the protocol's `usage`
        object, which is all the base reads."""
        return frames.read_usage(event)


def _object(text: str) -> dict[str, Any] | None:
    """`text` as the JSON object it is, or None: not JSON, or not an object."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def build_reasoning_fields(
    thinking_level: str | None,
    knobs: frozenset[str],
    *,
    unsent_for_off: frozenset[str] = frozenset(),
) -> dict[str, object]:
    """The request fields that carry `thinking_level`, one per knob the engine
    reads, each placed at its path — but, for off, none of `unsent_for_off`.
    No level, or no knob, is nothing: the engine keeps its default. Raises
    ValueError for a word outside the vocabulary, so a misspelling cannot
    travel silently."""
    if thinking_level is None:
        return {}
    budget = budget_of(thinking_level)
    if (
        budget is None
        and thinking_level not in EFFORT_LEVELS
        and thinking_level not in SWITCH_LEVELS
    ):
        raise ValueError(f"unknown thinking level {thinking_level!r}")
    off = thinking_level in ("none", "off") or budget == 0
    # The ladder's word where the level is one, or off: a switch's on
    # and a budget name no rung.
    word = "none" if off else thinking_level if thinking_level in EFFORT_LEVELS else None
    # What each knob carries for this level; None, and it carries nothing.
    values: dict[str, object] = {
        BUDGET_KNOB: 0 if off else budget,
        BUDGET_MAX_TOKENS_KNOB: budget or None,  # off goes as none, never as a budget of 0
        BUDGET_TOKENS_KNOB: 0 if off else budget,
        EFFORT_KNOB: word,
        EFFORT_TEMPLATE_KNOB: word,
        SWITCH_TEMPLATE_KNOB: not off,
    }
    out: dict[str, object] = {}
    for knob, value in values.items():
        if knob not in knobs or value is None or (off and knob in unsent_for_off):
            continue
        head, dot, rest = knob.partition(".")  # the path, one dot deep at most
        if not dot:
            out[head] = value
        else:
            nested = out.setdefault(head, {})
            assert isinstance(nested, dict)
            nested[rest] = value
    return out


def from_wire(words: Iterable[object]) -> frozenset[str]:
    """A catalog's effort words, a word we do not spell dropped."""
    return frozenset(word for word in words if isinstance(word, str) and word in EFFORT_LEVELS)

"""OpenRouter: a hosted catalog over many upstream providers, speaking
the OpenAI protocol at https://openrouter.ai/api/v1. The catalog names
each model's max context and the one its top provider serves it
with, its input modalities, and — in its `reasoning` object — the
efforts it takes and whether reasoning is mandatory; the key's own
endpoint answers a bad key with 401, which is how a key is checked,
the catalog itself being public. A rung goes out as
`reasoning_effort`, a budget as `reasoning.max_tokens`, and OpenRouter
spends either as the model takes it (`_thinking_of`). On Anthropic's
models a rung is a share of `max_tokens`, and a share under
Anthropic's floor of 1024 thinking tokens is dropped: a small
`max_tokens` turns the level off there, not the level. Its decision
models are a list of their own in the catalog, asked at /v1/systemone;
its drawing models another (`/images/models`), drawn by its own images
call (`/images`) — a prompt, a shape by its ratio, a seed and the
pictures sent along where the model takes them; no negative prompt, and
no progress told.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any, ClassVar

from otaku.formatting import Money
from otaku.providers.base.auth import ProviderAuth
from otaku.providers.base.completion import ALL_EFFORT_LEVELS
from otaku.providers.base.drawing import (
    Drawing,
    DrawingModelInfo,
    DrawingProgress,
    DrawingRequest,
    DrawingResult,
    decode,
    sniff_media_type,
)
from otaku.providers.base.models import Locality, ModelCapabilities, ModelInfo
from otaku.providers.errors import ProviderError, UnauthorizedError
from otaku.providers.openai.client import OpenAIClient
from otaku.providers.openai.completion import (
    BUDGET_MAX_TOKENS_KNOB,
    EFFORT_KNOB,
    PROTOCOL_PARAMS,
    SAMPLER_PARAMS,
    OpenAICompletion,
    from_wire,
)
from otaku.providers.openai.dictation import OpenAIDictation
from otaku.providers.openai.models import OpenAIModels
from otaku.providers.systemone.decision import SystemOneDecision
from otaku.providers.transport.http import ASK_TIMEOUT, Http, positive_int
from otaku.settings.providers import ProviderConfig

# OpenRouter attributes a request to the app that sent it, by three
# headers it reads and nobody else does — the referer is the app's
# identity (without it there is no app at all), the title is how it is
# named, and the categories are which shelves it is browsed from. They
# say WHICH APP, never which user, and go to OpenRouter alone.
#
# The categories must come from OpenRouter's own vocabulary or they are
# dropped in silence, and two is the documented maximum per request.
_ATTRIBUTION = {
    "HTTP-Referer": "https://otaku.sh",
    "X-OpenRouter-Title": "otaku",
    "X-OpenRouter-Categories": "roleplay,creative-writing",
}
_MAX_REFERENCES = 3  # the most pictures sent along, to a model that reads them
# How long a read of the drawing models' list serves what each takes, in
# seconds, before it is read again.
_DRAWING_MODELS_MAX_AGE = 10 * 60.0


class OpenRouterAuth(ProviderAuth):
    @property
    def headers(self) -> dict[str, str]:
        return {**super().headers, **_ATTRIBUTION}

    def verify_key(self, http: Http) -> None:
        # The key's own endpoint answers a bad key with 401; nothing
        # else is read of it here.
        http.get(f"{self._config.base_url}/v1/key")


class OpenRouterModels(OpenAIModels):
    listing_keyed = True
    dictation_query = "/models?output_modalities=transcription"
    decision_query = "/models?output_modalities=decisions"
    drawing_query = "/images/models"

    def _decode(self, listed: dict[str, Any], model: ModelInfo) -> ModelInfo:
        architecture = listed.get("architecture")
        modalities = (
            architecture.get("input_modalities") if isinstance(architecture, dict) else None
        )
        parameters = listed.get("supported_parameters")
        top = listed.get("top_provider")
        levels, switch, budget = self._thinking_of(listed)
        # The route's own parameters, in the app's names: a catalog
        # spelling the app does not have is not one of the app's, and
        # `max_completion_tokens` is the reply cap under its newer name.
        honoured = (
            frozenset(
                "max_tokens" if p == "max_completion_tokens" else p
                for p in parameters
                if isinstance(p, str)
            )
            & (PROTOCOL_PARAMS | SAMPLER_PARAMS)
            if isinstance(parameters, list)
            else None
        )
        return replace(
            model,
            context_loaded=self._top_provider_int(top, "context_length"),
            max_output_tokens=self._top_provider_int(top, "max_completion_tokens"),
            capabilities=ModelCapabilities(
                vision="image" in modalities if isinstance(modalities, list) else None,
                audio="audio" in modalities if isinstance(modalities, list) else None,
                supported_params=honoured,
                reasoning_efforts=levels,
                reasoning_switch=switch,
                reasoning_budget=budget,
                # The completions endpoint is per model and the catalog
                # does not say which take it.
                text_completion=None,
                structured_output=(
                    "structured_outputs" in parameters or "response_format" in parameters
                    if isinstance(parameters, list)
                    else None
                ),
            ),
        )

    def _thinking_of(
        self, listed: dict[str, Any]
    ) -> tuple[frozenset[str] | None, bool | None, bool | None]:
        """(the rungs, whether it switches, whether a budget holds), as
        the entry's `reasoning` object states them and OpenRouter's wire
        completes them. Every model that reasons takes every rung and a
        budget there, because OpenRouter converts between the two: a
        rung is native to OpenAI's and Grok's models and a share of
        `max_tokens` on the rest (max and xhigh 95%, high 80%, medium
        50%, low 20%, minimal 10%), a budget is native to Anthropic's,
        Gemini's and Qwen's and a rung on the rest, and a budget under
        Anthropic's floor is raised to it. So `supported_efforts` names
        the rungs a model grades natively, kept as named where it does —
        OpenAI refuses a word off its list — and every rung otherwise.
        "none" is off, and among them, unless reasoning is mandatory.
        Never a switch: the ladder has the off. A model whose parameters
        do not take `reasoning` cannot reason, object or not; one that
        takes it without an object reasons in a way the catalog does not
        say; one that says neither cannot be read."""
        parameters = listed.get("supported_parameters")
        if not isinstance(parameters, list):
            return None, None, None
        if "reasoning" not in parameters:
            return frozenset(), False, False
        spec = listed.get("reasoning")
        if not isinstance(spec, dict):
            return None, None, None
        named = spec.get("supported_efforts")
        rungs = from_wire(named) if isinstance(named, list) else frozenset()
        rungs = rungs or ALL_EFFORT_LEVELS
        return (rungs - {"none"} if spec.get("mandatory") else rungs | {"none"}), False, True

    def _top_provider_int(self, top: object, key: str) -> int | None:
        """A figure off the entry's `top_provider` object, the provider a
        request is routed to first."""
        return positive_int(top.get(key)) if isinstance(top, dict) else None


class OpenRouterCompletion(OpenAICompletion):
    # The wire takes every one; what reaches a given model is that
    # model's `supported_parameters`, a catalog fact left unread.
    supported_params = PROTOCOL_PARAMS | SAMPLER_PARAMS
    # OpenRouter forwards `cache_control` breakpoints to the providers
    # that honour them (Anthropic above all) and drops them elsewhere —
    # marking is safe across the whole catalog.
    can_mark_cache = True
    # The rung by name, and the budget in the reasoning object. No text
    # knob: on the raw wire an effort derails the model (Gemma 4
    # answered a puzzle with a page of "Good,") and no reasoning comes.
    # The reply cap goes out under both its names: the catalog marks
    # `max_tokens` deprecated, and a few routes take only the newer.
    chat_reasoning_knobs: ClassVar[frozenset[str]] = frozenset(
        {EFFORT_KNOB, BUDGET_MAX_TOKENS_KNOB}
    )

    def _convert_params(self, params: dict[str, object]) -> dict[str, object]:
        if "max_tokens" not in params:
            return params
        return {**params, "max_completion_tokens": params["max_tokens"]}


class OpenRouterDictation(OpenAIDictation):
    # The recordings its transcription endpoint takes, as documented.
    formats = frozenset({"wav", "mp3", "flac", "m4a", "ogg", "webm", "aac"})


class OpenRouterDrawing(Drawing):
    """OpenRouter's images call: what a model takes read from the drawing
    models' list — reference pictures where it takes `input_references`,
    a seed where it takes `seed` — held a while for the drawings that
    ask."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # the drawing models' list as last read, by name, and when
        self._drawing_models: tuple[float, dict[str, DrawingModelInfo]] | None = None

    def describe(self, name: str) -> DrawingModelInfo:
        found = self._list_drawing_models().get(name)
        if found is None:
            raise ProviderError(f"{self._config.name} has no drawing model {name}.")
        return found

    def find_issue(self, name: str) -> str:
        return "" if self._auth.api_key else f"No api key for {self._config.name}."

    def draw(
        self,
        name: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        issue = self.find_issue(name)
        if issue:
            raise UnauthorizedError(issue)
        sent = request.references[: self.describe(name).references]
        width, height = request.aspect.ratio
        body: dict[str, Any] = {
            "model": name,
            "prompt": request.positive_prompt,
            "n": 1,
            "aspect_ratio": f"{width}:{height}",
            "seed": request.seed,
        }
        logged = dict(body)
        if sent:
            body["input_references"] = [
                {"type": "image_url", "image_url": {"url": each.data_uri}} for each in sent
            ]
            logged["input_references"] = [
                {"type": "image_url", "image_url": {"url": each.elided_data_uri}} for each in sent
            ]
        data, media_type = self._post_picture(
            f"{self._config.url}/images",
            body,
            logged=logged,
            cancelled=cancelled,
            find_picture=self._find_picture,
        )
        return DrawingResult(data, media_type, references=len(sent))

    def _list_drawing_models(self) -> dict[str, DrawingModelInfo]:
        """What each drawing model takes, by name, as read within
        `_DRAWING_MODELS_MAX_AGE`, else now. Raises the error family where
        the list cannot be read."""
        if self._drawing_models is not None:
            read_at, held = self._drawing_models
            if time.monotonic() - read_at < _DRAWING_MODELS_MAX_AGE:
                return held
        http = self._http.within(ASK_TIMEOUT, "drawing models")
        data = http.get(f"{self._config.url}/images/models")
        listed = data.get("data") if isinstance(data, dict) else None
        found: dict[str, DrawingModelInfo] = {}
        for entry in listed if isinstance(listed, list) else []:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                continue
            takes = entry.get("supported_parameters")
            takes = takes if isinstance(takes, dict | list) else ()
            title = entry.get("name")
            found[entry["id"]] = DrawingModelInfo(
                name=entry["id"],
                label=entry["id"],
                title=title if isinstance(title, str) else "",
                references=_MAX_REFERENCES if "input_references" in takes else 0,
                can_take_negative_prompt=False,
                can_set_size=True,
                can_set_seed="seed" in takes,
                issue=self.find_issue(entry["id"]),
            )
        self._drawing_models = (time.monotonic(), found)
        return found

    def _find_picture(self, answer: object) -> tuple[bytes, str] | None:
        """The first picture OpenRouter's images answer holds, and its media
        type — the one it states, else its first bytes'; None for none."""
        pictures = answer.get("data") if isinstance(answer, dict) else None
        first = pictures[0] if isinstance(pictures, list) and pictures else None
        data = decode(first.get("b64_json")) if isinstance(first, dict) else None
        if data is None:
            return None
        said = first.get("media_type") if isinstance(first, dict) else None
        if isinstance(said, str) and said.startswith("image/"):
            return data, said
        return data, sniff_media_type(data)


class OpenRouterClient(OpenAIClient):
    id = "openrouter"
    label = "OpenRouter"
    locality = Locality.REMOTE
    env_key = "OPENROUTER_API_KEY"
    auth_class = OpenRouterAuth
    models_class = OpenRouterModels
    completion_class = OpenRouterCompletion
    dictation_class = OpenRouterDictation
    decision_class = SystemOneDecision
    drawing_class = OpenRouterDrawing

    @classmethod
    def autoconfigure(cls) -> ProviderConfig:
        # The deliberate-add default: the catalog's one endpoint; the api
        # key is the user's to provide.
        return ProviderConfig(name=cls.id, url="https://openrouter.ai/api/v1")

    def balance(self, timeout: float = ASK_TIMEOUT) -> Money | None:
        # /credits reports the account's lifetime purchases and spend, in
        # dollars; /key what this key may still spend, when it is capped
        # below that. What is left is the tighter of the two.
        http = self._http.within(timeout)
        credits = self._account("/v1/credits", http)
        total = Money.of(credits.get("total_credits"))
        used = Money.of(credits.get("total_usage"))
        if total is None or used is None:
            return None
        left = Money(total.amount - used.amount, total.currency)
        cap = Money.of(self._account("/v1/key", http).get("limit_remaining"))
        if cap is not None and cap.amount < left.amount:
            return Money(cap.amount, left.currency)
        return left

    def _account(self, path: str, http: Http) -> dict[str, Any]:
        """The `data` object of an account endpoint, asked through the
        balance's view; {} when it will not say."""
        data = http.get(f"{self.config.base_url}{path}", quiet=True)
        inner = data.get("data") if isinstance(data, dict) else None
        return inner if isinstance(inner, dict) else {}

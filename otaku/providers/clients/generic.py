"""The generic provider: any server behind the OpenAI protocol, by url
and key, over the protocol alone. The base listing reads /models, with
the model's own max context where an entry carries `context_length` or
llama.cpp's `meta`, and the served window where it carries the vLLM
extension `max_model_len` or that `meta` — and nothing an engine's API
would add: no state, no sizes, every capability unknown, which a reader
treats as no. Permissive, never
restrictive: what the server reads cannot be known, so everything the
app can send goes out — every parameter, the penalty under both its
spellings, a thinking level on every knob an engine could read — in
the hope it is taken, and the server drops what it does not read; one
that refuses an unknown field names it, and the take goes out again
without the knobs. It draws through OpenAI's images call,
`/images/generations` (`GenericDrawing`) — OpenAI itself,
stable-diffusion.cpp's server, llama-swap in front of one — sending a
prompt and a size and nothing else otaku asks: no negative prompt, no
seed, no reference picture, no progress told, a stop cutting the
request. A listing cannot say which of its models draw: at OpenAI itself
they are known by their names, drawing alone; any other server is asked
once whether it answers the call — an empty one, refused as wanting a
prompt where it does, not found where it does not — and where it does
every model it lists draws too. OpenAI's own gpt-image models take three
sizes alone, so there a shape is drawn at its nearest, and they answer
in base64 unasked, refusing to be asked to. The url may name a local
engine as well as a catalog, so `locality` stays UNKNOWN.
Configured entirely by hand, so no first-run section.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import replace
from typing import Any, ClassVar
from urllib.parse import urlsplit

from otaku.providers.base.auth import ProviderAuth
from otaku.providers.base.drawing import (
    Drawing,
    DrawingAspect,
    DrawingModelInfo,
    DrawingProgress,
    DrawingRequest,
    DrawingResult,
    decode,
    sniff_media_type,
)
from otaku.providers.base.models import Listing, ModelKind
from otaku.providers.errors import ProviderError, StatusError
from otaku.providers.openai.client import OpenAIClient
from otaku.providers.openai.completion import (
    BUDGET_KNOB,
    BUDGET_TOKENS_KNOB,
    EFFORT_KNOB,
    EFFORT_TEMPLATE_KNOB,
    PROTOCOL_PARAMS,
    SAMPLER_PARAMS,
    SWITCH_TEMPLATE_KNOB,
    OpenAICompletion,
)
from otaku.providers.openai.models import OpenAIModels
from otaku.providers.transport.http import Http
from otaku.settings.providers import ProviderConfig

# What a server answers the empty images call with, by whether it draws:
# refused as wanting a prompt where it serves the call, not found or not
# allowed where it does not; any other answer says neither.
_DRAWS = frozenset({400, 422})
_DRAWS_NOT = frozenset({404, 405, 501})
_AREA = 1024 * 1024  # every picture's pixels, whatever the model
_OPENAI_HOST = "api.openai.com"
# OpenAI's own drawing models, by the start of their names.
_OPENAI_DRAWING_PREFIXES = ("gpt-image", "dall-e")
# OpenAI's own sizes for each shape, the nearest its gpt-image models take.
_OPENAI_SIZES = {
    DrawingAspect.SQUARE: "1024x1024",
    DrawingAspect.LANDSCAPE: "1536x1024",
    DrawingAspect.PORTRAIT: "1024x1536",
}
_ALWAYS_BASE64 = "gpt-image"  # OpenAI's models that answer base64 and refuse to be asked to


class GenericModels(OpenAIModels):
    """The listing, its drawing models told apart: by name at OpenAI, else
    every model where the server answers the images call — asked once,
    and again only until it gives an answer that says."""

    def __init__(self, config: ProviderConfig, auth: ProviderAuth, http: Http) -> None:
        super().__init__(config, auth, http)
        self._can_draw: bool | None = None  # None: not known yet

    def _list(self, http: Http) -> Listing:
        models = super()._list(http)
        if _is_openai(self._config.url):
            drawing = frozenset({ModelKind.DRAWING})
            return [
                replace(model, kinds=drawing)
                if model.name.startswith(_OPENAI_DRAWING_PREFIXES)
                else model
                for model in models
            ]
        if self._can_draw is None:
            self._can_draw = self._ask_can_draw(http)
        if not self._can_draw:
            return models
        return [
            replace(
                model,
                kinds=(model.kinds or frozenset({ModelKind.COMPLETION})) | {ModelKind.DRAWING},
            )
            for model in models
        ]

    def _ask_can_draw(self, http: Http) -> bool | None:
        """Whether the server answers OpenAI's images call, asked with an
        empty one, which draws nothing; None where its answer says
        neither, or none came."""
        try:
            http.post(f"{self._config.url}/images/generations", {})
        except StatusError as e:
            if e.status in _DRAWS:
                return True
            if e.status in _DRAWS_NOT:
                return False
            return None
        except ProviderError:
            return None
        return True


class GenericCompletion(OpenAICompletion):
    supported_params = PROTOCOL_PARAMS | SAMPLER_PARAMS  # permissive: see the module
    # The rung by name and as the template's variable, the template's
    # flag, and both budgets — the one off that holds on a template that
    # reads neither, behind llama.cpp's or omlx's url. Not OpenRouter's
    # object: it carries only on and a number, and a model the provider
    # cannot describe is offered neither.
    chat_reasoning_knobs: ClassVar[frozenset[str]] = frozenset(
        {
            BUDGET_KNOB,
            BUDGET_TOKENS_KNOB,
            EFFORT_KNOB,
            EFFORT_TEMPLATE_KNOB,
            SWITCH_TEMPLATE_KNOB,
        }
    )
    # On the text wire no template stands: the protocol's own field,
    # which KoboldCpp reads there, and the budgets, which are sampling.
    text_reasoning_knobs: ClassVar[frozenset[str]] = frozenset(
        {BUDGET_KNOB, BUDGET_TOKENS_KNOB, EFFORT_KNOB}
    )

    def _convert_params(self, params: dict[str, object]) -> dict[str, object]:
        # `repeat_penalty` beside `repetition_penalty`: llama.cpp and LM
        # Studio behind this url read only the former.
        if "repetition_penalty" not in params:
            return params
        return {**params, "repeat_penalty": params["repetition_penalty"]}


class GenericDrawing(Drawing):
    """The generations call OpenAI made, on the provider's url."""

    def describe(self, name: str) -> DrawingModelInfo:
        return DrawingModelInfo(
            name=name,
            label=name,
            references=0,
            can_take_negative_prompt=False,
            can_set_size=True,
            can_set_seed=False,
        )

    def draw(
        self,
        name: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        if _is_openai(self._config.url):
            size = _OPENAI_SIZES[request.aspect]
        else:
            width, height = request.aspect.size(_AREA)
            size = f"{width}x{height}"
        body: dict[str, Any] = {
            "model": name,
            "prompt": request.positive_prompt,
            "n": 1,
            "size": size,
        }
        if not name.startswith(_ALWAYS_BASE64):
            body["response_format"] = "b64_json"
        data, media_type = self._post_picture(
            f"{self._config.url}/images/generations",
            body,
            logged=body,
            cancelled=cancelled,
            find_picture=self._find_picture,
        )
        return DrawingResult(data, media_type, references=0)

    def _find_picture(self, answer: object) -> tuple[bytes, str] | None:
        """The first picture a generations answer holds, and its media type
        by its first bytes; None for none."""
        pictures = answer.get("data") if isinstance(answer, dict) else None
        first = pictures[0] if isinstance(pictures, list) and pictures else None
        data = decode(first.get("b64_json")) if isinstance(first, dict) else None
        return (data, sniff_media_type(data)) if data is not None else None


class GenericClient(OpenAIClient):
    id = "generic"
    label = "Generic OpenAI provider"
    env_key = "GENERIC_API_KEY"
    models_class = GenericModels
    completion_class = GenericCompletion
    drawing_class = GenericDrawing


def _is_openai(url: str) -> bool:
    """Whether `url` is OpenAI's own service."""
    return urlsplit(url).hostname == _OPENAI_HOST

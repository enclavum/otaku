"""Model servers, as clients: those behind the OpenAI wire protocol, and
the engines that draw.

One secret per module, in layers, each reading only those before it:
`errors` what can go wrong, named, and `logging` the seams to the app's
logs; `transport/` how a server is asked — `http`, the only home of
httpx, and the `websocket` a drawing is followed over; `base/` what every
protocol and engine builds on — the client of a provider whatever it
serves (`client`), the key it is asked with (`auth`), its listing and
what a model is (`models`), what a completion is asked with and yields
(`completion`, the thinking level's words among it), the drawing half
(`drawing`), and the language they speak (`templates`, `smoothing`);
the protocols, `openai/` — its client, listing, completion and
dictation, and how its requests are written and its answers read — and
`systemone/`, its one half `decision`; `clients/` one engine per module;
and `registry`, the lookup, the fan-out and the probe.

`ProviderConfig` lives in `settings.providers` (provider settings are
settings) and is re-exported here as part of this package's own
signatures; the request log arrives as a sink protocol, and no file is
ever read or written by this package.
"""

from otaku.providers.base import templates
from otaku.providers.base.auth import KeySource, ProviderAuth
from otaku.providers.base.client import Bounds, ProviderCapabilities, ProviderClient
from otaku.providers.base.completion import (
    ALL_EFFORT_LEVELS,
    EFFORT_LEVELS,
    SWITCH_LEVELS,
    Chunk,
    Image,
    PicturesRide,
    Reasoning,
    Reply,
    Text,
    WireMessage,
    budget_of,
    find_thinking_off_level,
    is_level,
)
from otaku.providers.base.drawing import (
    Drawing,
    DrawingAspect,
    DrawingModelInfo,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
)
from otaku.providers.base.models import (
    Locality,
    ModelCapabilities,
    ModelInfo,
    ModelKind,
    ModelState,
)
from otaku.providers.errors import (
    DeclinedError,
    ProviderError,
    StatusError,
    UnauthorizedError,
    UnreachableError,
)
from otaku.providers.logging import RequestSink, Stats
from otaku.providers.openai.client import OpenAIClient
from otaku.providers.openai.completion import OpenAICompletion
from otaku.providers.openai.dictation import OpenAIDictation
from otaku.providers.openai.models import OpenAIModels
from otaku.providers.registry import (
    ALL_CLIENTS,
    Probe,
    ProbeStatus,
    ProviderFailure,
    ProviderInfo,
    Registry,
    autoconfigure,
    probe,
)
from otaku.providers.systemone.decision import (
    DecisionAnswer,
    DecisionQuestion,
    DecisionQuestionType,
    Decisions,
    SystemOneDecision,
)
from otaku.settings.providers import ProviderConfig

__all__ = [
    "ALL_CLIENTS",
    "ALL_EFFORT_LEVELS",
    "EFFORT_LEVELS",
    "SWITCH_LEVELS",
    "Bounds",
    "Chunk",
    "DecisionAnswer",
    "DecisionQuestion",
    "DecisionQuestionType",
    "Decisions",
    "DeclinedError",
    "Drawing",
    "DrawingAspect",
    "DrawingModelInfo",
    "DrawingProgress",
    "DrawingReference",
    "DrawingRequest",
    "DrawingResult",
    "DrawingStoppedError",
    "Image",
    "KeySource",
    "Locality",
    "ModelCapabilities",
    "ModelInfo",
    "ModelKind",
    "ModelState",
    "OpenAIClient",
    "OpenAICompletion",
    "OpenAIDictation",
    "OpenAIModels",
    "PicturesRide",
    "Probe",
    "ProbeStatus",
    "ProviderAuth",
    "ProviderCapabilities",
    "ProviderClient",
    "ProviderConfig",
    "ProviderError",
    "ProviderFailure",
    "ProviderInfo",
    "Reasoning",
    "Registry",
    "Reply",
    "RequestSink",
    "Stats",
    "StatusError",
    "SystemOneDecision",
    "Text",
    "UnauthorizedError",
    "UnreachableError",
    "WireMessage",
    "autoconfigure",
    "budget_of",
    "find_thinking_off_level",
    "is_level",
    "probe",
    "templates",
]

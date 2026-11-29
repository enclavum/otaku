"""Model servers behind the OpenAI wire protocol.

One secret per module: `http` is the one transport and the only home
of httpx, `errors` what can go wrong, named, `openai/` the protocol
as a client — `models` the half about models (the listing, the one
model, its facts and state, load and unload), `completion` the half
that is the wire (the streams, the counts), `dictation` the half that
writes a recording down, and `client` the identity every engine
subclasses (the section name, the key and its account, the four
halves it owns) — `systemone/` the System One protocol the same servers
speak beside it, its one half `decision` answering typed questions with
probabilities — `registry` the lookup, the fan-out and the
probe, `smoothing` the jitter buffer, and `clients/` one engine per
module.

`ProviderConfig` lives in `settings.providers` (provider settings are
settings) and is re-exported here as part of this package's own
signatures; the request log arrives as a sink protocol, and no file is
ever read or written by this package.
"""

from otaku.providers.errors import (
    DeclinedError,
    ProviderError,
    StatusError,
    UnauthorizedError,
    UnreachableError,
)
from otaku.providers.openai import reasoning, templates
from otaku.providers.openai.auth import KeySource, OpenAIAuth
from otaku.providers.openai.client import OpenAIClient, ProviderCapabilities
from otaku.providers.openai.completion import (
    Bounds,
    Chunk,
    OpenAICompletion,
    PicturesRide,
    Reasoning,
    Reply,
    RequestSink,
    Stats,
    Text,
)
from otaku.providers.openai.dictation import OpenAIDictation
from otaku.providers.openai.models import (
    Locality,
    ModelCapabilities,
    ModelInfo,
    ModelKind,
    ModelState,
    OpenAIModels,
)
from otaku.providers.openai.requests import Image, WireMessage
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
    "Bounds",
    "Chunk",
    "DecisionAnswer",
    "DecisionQuestion",
    "DecisionQuestionType",
    "Decisions",
    "DeclinedError",
    "Image",
    "KeySource",
    "Locality",
    "ModelCapabilities",
    "ModelInfo",
    "ModelKind",
    "ModelState",
    "OpenAIAuth",
    "OpenAIClient",
    "OpenAICompletion",
    "OpenAIDictation",
    "OpenAIModels",
    "PicturesRide",
    "Probe",
    "ProbeStatus",
    "ProviderCapabilities",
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
    "probe",
    "reasoning",
    "templates",
]

"""THE INTERFACE — what both frontends call, transport-free and
REST-shaped, and the only part of the backend a frontend imports.

A frontend builds one `Api` over the App it is handed and calls its
resources: one per top-level path, a sub-resource an attribute of its
parent, so a call spells its URL — `api.stories.messages.create(5,
line=…)` is POST /stories/5/messages. A RESOURCE CLASS (`<Noun>Resource`)
holds the App and nothing else, no story and no cache, and its methods
are the five verbs — `list`, `get`, `create`, `update`, `delete` — the
ids first, in path order, the fields by keyword; an update changes the
fields given (`UNCHANGED` the default, so None can clear); a write
answers `Changed`, the thing as it now stands and the sentence; a stream
is a `create` whose answer arrives as events. What a resource answers is
a SCHEMA (`Schema`; a `Report` where it has a text form), frozen data
its folder's `schemas` define, every derived fact a field — so a client
calls the resources and nothing else. The one exception is `language`, the story's
language as a client applies it to text not stored yet. A resource is
thin: its folder's service called (`services`), then its schema built —
never the store, never an `app._` member.

Re-exported here: `Api`, a write's answer, the refusals and
`StoppingError`, the base classes, and the vocabulary several resources
share. A resource's own schemas are imported from its folder's
`schemas`.
"""

from otaku.agents.runner import AgentState, AgentStatus
from otaku.agents.supervisor.job import SupervisorMode
from otaku.backend.app.core.resources import AppResource
from otaku.backend.app.core.services import App
from otaku.backend.app.history.resources import HistoryResource
from otaku.backend.app.integrations.resources import IntegrationsResource
from otaku.backend.app.models.services import CompletionType
from otaku.backend.app.pictures.resources import PicturesResource
from otaku.backend.app.providers.resources import ProvidersResource
from otaku.backend.app.reports.resources import BalanceResource, InfoResource, UsageResource
from otaku.backend.app.settings.resources import SettingsResource
from otaku.backend.base import UNCHANGED, Changed, Report, Resource, Schema, Unchanged
from otaku.backend.errors import (
    NO_MODEL_HINT,
    NO_STORY_HINT,
    NO_SUCH_STORY,
    Conflict,
    HeadMoved,
    Invalid,
    NotFound,
    Refused,
    StoppingError,
    Unavailable,
)
from otaku.backend.library.cards.resources import CardsResource
from otaku.backend.story.language.resources import LanguageResource
from otaku.backend.story.messages.services import Actor
from otaku.backend.story.prompts.resources import (
    PromptsResource,
    SharedReminderResource,
    ToolsResource,
)
from otaku.backend.story.settings.services import Layout
from otaku.backend.story.state.resources import StateSchemaResource
from otaku.backend.story.stories.resources import StoriesResource
from otaku.backend.story.transfer.resources import ImportsResource
from otaku.context.injections import InjectionPosition
from otaku.context.prompt import JoinType
from otaku.providers import KeySource, Locality, ModelKind, ModelState
from otaku.settings.state import ModelRef, ModelRole
from otaku.store.pictures import Attachment
from otaku.store.story import StoryMode


class Api:
    """The interface over one opened app: a resource per top-level path,
    each built over the same App — what a frontend holds and calls. It
    holds the app and nothing else, so one may serve any number of
    clients."""

    def __init__(self, app: App) -> None:
        self.app = AppResource(app)
        self.settings = SettingsResource(app)
        self.tools = ToolsResource(app)
        self.prompts = PromptsResource(app)
        self.shared_reminder = SharedReminderResource(app)
        self.providers = ProvidersResource(app)
        self.cards = CardsResource(app)
        self.stories = StoriesResource(app)
        self.imports = ImportsResource(app)
        self.usage = UsageResource(app)
        self.info = InfoResource(app)
        self.balance = BalanceResource(app)
        self.pictures = PicturesResource(app)
        self.history = HistoryResource(app)
        self.integrations = IntegrationsResource(app)
        self.language = LanguageResource(app)
        self.state_schema = StateSchemaResource(app)


__all__ = [
    "NO_MODEL_HINT",
    "NO_STORY_HINT",
    "NO_SUCH_STORY",
    "UNCHANGED",
    "Actor",
    "AgentState",
    "AgentStatus",
    "Api",
    "App",
    "Attachment",
    "Changed",
    "CompletionType",
    "Conflict",
    "HeadMoved",
    "InjectionPosition",
    "Invalid",
    "JoinType",
    "KeySource",
    "Layout",
    "Locality",
    "ModelKind",
    "ModelRef",
    "ModelRole",
    "ModelState",
    "NotFound",
    "Refused",
    "Report",
    "Resource",
    "Schema",
    "StoppingError",
    "StoryMode",
    "SupervisorMode",
    "Unavailable",
    "Unchanged",
]

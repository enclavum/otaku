"""What the jobs of the agents' story completions — a review, the
illustrator's prompt job — share as they are built: the way one reads
the story (`choose_context_mode`), where one the reader asks for at a
message goes on from (`pack_story`), the model it asks and the
context it must fit (`choose_completion_model`), and the names the story
knows (`list_known_names`)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from otaku.agents.completion import AgentContextMode
from otaku.backend.app.core.services import App
from otaku.backend.app.models.services import CompletionType
from otaku.backend.library.cards import services as library_cards
from otaku.backend.story.settings.services import StorySettings
from otaku.context import assembler
from otaku.providers import Locality
from otaku.settings.state import ModelRef, ModelRole
from otaku.store.schema import Message


@dataclass(frozen=True)
class StoryPacked:
    """What an agent's story completion about a message reads, which its
    job is built from: the story's chain up to the message, the writing
    model (`model`) and the window its last turn was cut to (None while
    unknown), and the way it reads the story — each agent's builder
    composing the prompt it reads (`supervisor`, `illustrator`)."""

    chain: Sequence[Message]
    model: ModelRef
    context_window: int | None
    mode: AgentContextMode


def choose_context_mode(
    app: App, settings: StorySettings, own_model: ModelRef | None, model: ModelRef
) -> AgentContextMode:
    """How an agent's story completion about a story played on
    `model` reads it — a review, the illustrator's prompt job: its
    last messages (SHORT) where the agent has a model of its own in the
    story (`own_model`); where `model` is not served on this machine,
    since the whole story sent again is billed again or waits on the
    network, and a server that cannot say counts as remote; and on the
    text wire, whose one text has no message to put the prompt in. The
    whole story as the play sent it (FULL) otherwise."""
    if own_model is not None:
        return AgentContextMode.SHORT
    client = app._providers.get(model.provider)
    if client is None or client.locality_of(model.name) is not Locality.LOCAL:
        return AgentContextMode.SHORT
    completion_type = settings.layout.completion_type(app._model_facts().can_complete_text)
    return (
        AgentContextMode.FULL if completion_type is CompletionType.CHAT else AgentContextMode.SHORT
    )


def pack_story(
    app: App,
    story_id: int,
    message_id: int,
    settings: StorySettings,
    own_model: ModelRef | None,
    turn_windows: Mapping[ModelRef, int | None],
    mode: AgentContextMode | None = None,
) -> StoryPacked | None:
    """What an agent's story completion the reader asks for at a message
    on the story's chain goes on from: the chain up to the message, the
    turns' model and the window the last turn on it was cut to
    (`turn_windows`) — else the model's as last listed, never loaded to
    learn it; None while unknown — the way it reads the story, `mode`
    where given, else the agent's (`choose_context_mode`, `own_model` its
    model in the story) — the story's prompt left for the agent's builder
    to compose. None where the message is not on the chain, or the turns
    have no model."""
    chain = app._store.stories.get_messages(story_id)
    at = next((i for i, row in enumerate(chain) if row.id == message_id), None)
    writing = app._model(ModelRole.WRITING)
    if at is None or writing is None:
        return None
    up_to = chain[: at + 1]
    window = turn_windows.get(writing)
    if window is None and (row := app._model_facts().row) is not None:
        window = row.context_window
    mode = mode or choose_context_mode(app, settings, own_model, writing)
    return StoryPacked(up_to, writing, window, mode)


def choose_completion_model(
    app: App,
    mode: AgentContextMode,
    own_model: ModelRef | None,
    model: ModelRef,
    context_window: int | None,
) -> tuple[ModelRef, int | None]:
    """The model an agent's story completion asks, and the context in
    force it must fit: reading the whole story, the turns' model; reading
    its last messages, the agent's own (`own_model`), else the turns' —
    held to the turns' window on the turns' model alone (None elsewhere,
    and while the window is unknown)."""
    completion_model = model if mode is AgentContextMode.FULL else own_model or model
    if not context_window or completion_model != model:
        return completion_model, None
    return completion_model, assembler.context_in_force(context_window, app._config().context_limit)


def list_known_names(app: App, story_id: int, chain: Sequence[Message]) -> tuple[str, ...]:
    """The names a story knows by the end of `chain`, for a story
    completion to choose from: each card's character brought in on it,
    and the player the card was brought in for; and every character its
    lore has followed through a scene the chain has ended — one who left
    still known when they come back."""
    store = app._store
    brought = {row.speaker_id for row in chain if row.kind == "card"}
    followed = store.journals.get_current(story_id, [row.id for row in chain])
    names: list[str] = []
    for character in store.characters.list(story_id):
        if character.id in brought:
            profile = library_cards.story_profile(character)
            names += [character.name, profile.user if profile is not None else ""]
        elif character.id in followed:
            names.append(character.name)
    return tuple(dict.fromkeys(name for name in names if name))

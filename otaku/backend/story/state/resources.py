"""A story's state as a frontend reaches it: as it stands
(`StoryStateResource`), as it stood at a message (`MessageStateResource`,
held by the messages) and the author's edits of that one
(`StateOverridesResource`); the review that makes it, started, read until
done, given up (`ReviewResource`); and the state schema a state is
laid out by (`StateSchemaResource`). The work is the domain's
(`story.state.services`)."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from otaku.agents.base.job import AgentJobStatus
from otaku.agents.supervisor.job import SupervisorMode
from otaku.backend.app.core.services import App
from otaku.backend.base import Changed, Resource, any_thread
from otaku.backend.errors import NotFound
from otaku.backend.story.state import services as domain_state
from otaku.backend.story.state.schemas import Review, StateSchema, StoryState
from otaku.store.schema import State


class StoryStateResource(Resource):
    """/stories/{story}/state — a story's state as it stands."""

    def get(self, story_id: int) -> StoryState:
        """The state as the story stands: the message it stands at, the
        update reported there, its record with the author's edits laid on,
        the edits, the faces of who is on its stage, and when it was last
        written. Raises NotFound for a story that is not there, and where
        the supervisor has made no state yet."""
        return _story_state(self._app, story_id, _found(self._app, story_id))


class MessageStateResource(Resource):
    """/stories/{story}/messages/{message}/state — the state at a message,
    and the author's edits of it (`overrides`)."""

    def __init__(self, app: App) -> None:
        super().__init__(app)
        self.overrides = StateOverridesResource(app)

    def get(self, story_id: int, message_id: int) -> StoryState:
        """The state as the story stood at `message_id` — the newest on its
        chain up to it, its own `message_id` saying where it was made — as
        `StoryStateResource.get` answers it. Raises NotFound for a story
        that is not there, a message not on its chain, and where the
        supervisor had made no state by then."""
        return _story_state(self._app, story_id, _found(self._app, story_id, message_id))


class StateOverridesResource(Resource):
    """/stories/{story}/messages/{message}/state/overrides — the author's
    edits of the state at a message, the one `MessageStateResource.get`
    answers there."""

    def update(
        self, story_id: int, message_id: int, *, patch: Mapping[str, Any]
    ) -> Changed[StoryState]:
        """`patch` laid on the edits as a merge patch: an object's keys
        merged, a value — a list whole — set, `null` taking one edit back;
        the state as it now reads is answered. Moves no head. Raises
        NotFound as the state's read does, and Invalid for a patch that is
        no object."""
        state, said = domain_state.update_overrides(self._app, story_id, message_id, patch)
        return Changed(_story_state(self._app, story_id, state), said)

    def delete(self, story_id: int, message_id: int) -> Changed[StoryState]:
        """Every edit taken back, the state as the review left it
        answered. Raises NotFound as the state's read does."""
        state, said = domain_state.update_overrides(self._app, story_id, message_id, None)
        return Changed(_story_state(self._app, story_id, state), said)


class ReviewResource(Resource):
    """/stories/{story}/review — the story's newest review."""

    def create(
        self, story_id: int, *, message_id: int, mode: SupervisorMode | None = None
    ) -> Changed[Review]:
        """Run the supervisor at a message on the story's chain right now,
        its state there replaced — reading the whole story or its last
        messages as `mode` says, else as the story's reviews do — answered
        at once, running, for a client to read again until it is done.
        Raises NotFound for a story that is not there and a message not on
        its chain, Conflict where the supervisor is at work on the story
        already or cannot run there."""
        status, said = domain_state.create_review(self._app, story_id, message_id, mode)
        return Changed(_review(story_id, status), said)

    @any_thread
    def get(self, story_id: int) -> Review:
        """A story's newest review as it stands — waiting, running, or
        the last one. Safe from any thread: a review is read without
        the app's. Raises NotFound where the story had none this launch."""
        return _review(story_id, domain_state.get_review(self._app, story_id))

    def delete(self, story_id: int) -> Changed[None]:
        """Give up a story's newest review — nothing is stored.
        Refused where none is waiting or running."""
        return Changed(None, domain_state.delete_review(self._app, story_id))


class StateSchemaResource(Resource):
    """/state-schema — the state schema, as a reader lays a
    state out by it."""

    def get(self) -> StateSchema:
        """Its outline: the top-level keys in the schema's order, each
        section's own keys, none for a tracker, None for a key that is no
        section — the same for every story and every state."""
        return StateSchema(domain_state.get_outline())


def _found(app: App, story_id: int, message_id: int | None = None) -> State:
    """The stored state at `message_id`, or as the story stands; NotFound
    where none was made by then."""
    found = domain_state.get_state(app, story_id, message_id)
    if found is None:
        raise NotFound(domain_state.NO_STATE)
    return found


def _story_state(app: App, story_id: int, state: State) -> StoryState:
    """A stored state as a frontend reads it: its record as the author's
    edits leave it."""
    record = domain_state.get_record(state)
    return StoryState(
        state.message_id,
        state.update,
        record,
        state.overrides,
        domain_state.get_portraits(app, story_id, record),
        datetime.fromisoformat(state.updated_at),
    )


def _review(story_id: int, status: AgentJobStatus) -> Review:
    return Review(story_id=story_id, status=status.state.value, report=status.report)

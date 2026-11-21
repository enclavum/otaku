"""A story's state as a frontend reaches it (`StoryStateResource`), and the
review that makes it, started, read until done, given up
(`ReviewResource`). The work is the domain's
(`story.state.services`)."""

from datetime import datetime

from otaku.agents.base.job import AgentJobStatus
from otaku.agents.supervisor.job import SupervisorMode
from otaku.backend.base import Changed, Resource, any_thread
from otaku.backend.errors import NotFound
from otaku.backend.story.state import services as domain_state
from otaku.backend.story.state.schemas import Review, StoryState


class StoryStateResource(Resource):
    """/stories/{story}/state — a story's state as it stands."""

    def get(self, story_id: int, *, message_id: int | None = None) -> StoryState:
        """The state at `message_id`, or, for none, the newest on the
        story's chain: the message it stands at, the update reported
        there, its record and when it was made. Raises
        NotFound for a story that is not there, a message not one of its,
        and where the supervisor has made no state yet."""
        found = domain_state.get_state(self._app, story_id, message_id)
        if found is None:
            raise NotFound("The supervisor has made no state here yet.")
        made = datetime.fromisoformat(found.updated_at)
        return StoryState(found.message_id, found.update, found.record, made)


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


def _review(story_id: int, status: AgentJobStatus) -> Review:
    return Review(story_id=story_id, status=status.state.value, report=status.report)

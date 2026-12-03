"""The warm-up agent's job, built from the story as it stands
(`build_warm_up_job`). Whether one is sent is the orchestrator's rule
(`orchestrator.AgentOrchestrator._warm_up_decision`)."""

from collections.abc import Sequence

from otaku.agents.warm_up.job import WarmUpJob
from otaku.backend.app.core.services import App
from otaku.backend.story.request import assemble
from otaku.context import assembler
from otaku.settings.state import ModelRole
from otaku.store.schema import Message


def build_warm_up_job(
    app: App, story_id: int, context_window: int | None, chain: Sequence[Message] | None = None
) -> WarmUpJob | None:
    """The warm-up agent's job for a story as it stands — `chain` its rows
    where the caller holds them: the turns' model, the thinking level they
    are sent at, and the next request as the turn assembles it
    (`request.assemble`) up to the reader's line, cut to `context_window`.
    None without a model for the turns, for a story with no message, or
    one that does not fit the window."""
    model = app._model(ModelRole.WRITING)
    if model is None:
        return None
    rows = app._store.stories.get_messages(story_id) if chain is None else chain
    if not rows:
        return None
    # The reader's line, empty: it counts where the layout is decided by
    # count, and never reaches the wire, a piece with no words.
    rows = [*rows, Message(role="user", body="")]
    try:
        prompt = assemble(app, story_id, context_window, rows)
    except assembler.ContextOverflowError:
        return None
    return WarmUpJob(
        provider=model.provider,
        model=model.name,
        thinking_level=app._model_settings(model.name).level,
        story_id=story_id,
        prompt=prompt,
        context_window=context_window,
    )

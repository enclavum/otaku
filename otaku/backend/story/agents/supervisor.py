"""The supervisor agent's job, built from the story as it stands
(`build_supervisor_job`)."""

from otaku.agents.completion import AgentContextMode
from otaku.agents.supervisor.job import SupervisorJob
from otaku.backend.app.core.services import App
from otaku.backend.story.agents.completion import (
    StoryPacked,
    choose_completion_model,
    list_known_names,
)
from otaku.backend.story.request import assemble
from otaku.backend.story.settings.services import settings_of
from otaku.context import assembler
from otaku.context.prompt import AssembledPrompt


def build_supervisor_job(
    app: App,
    story_id: int,
    story_packed: StoryPacked,
    story_prompt: AssembledPrompt | None = None,
) -> SupervisorJob | None:
    """The supervisor's job over `story_packed`: the review at its newest
    message, reading the story as its context mode says — the whole of it
    over the story's prompt for that message, on the writing model: the
    one the turn sent (`story_prompt`, at a turn's end), else the story up
    to the message before it as it stands now; its last messages on the
    story's own model where it has one, else on the writing model — at
    that model's thinking level, held to the writing model's window on
    the writing model. Either carries the story's premise: the whole
    story's falls back to the last messages once it no longer fits
    (`SupervisorRun.run`). None where the
    story's supervisor is off, and for a review of the whole story whose
    prompt does not fit."""
    settings = settings_of(app, story_id)
    if not settings.supervisor.enabled:
        return None
    is_full_mode = story_packed.mode is AgentContextMode.FULL
    if is_full_mode and story_prompt is None:
        chain = story_packed.chain
        try:
            # A story's first message had no prompt before it.
            story_prompt = assemble(app, story_id, story_packed.context_window, chain[:-1] or chain)
        except assembler.ContextOverflowError:
            return None
    completion_model, context_in_force = choose_completion_model(
        app,
        story_packed.mode,
        settings.supervisor.model,
        story_packed.model,
        story_packed.context_window,
    )
    prompts = app._prompts()
    return SupervisorJob(
        provider=completion_model.provider,
        model=completion_model.name,
        thinking_level=app._model_settings(completion_model.name).level,
        story_id=story_id,
        messages=tuple(story_packed.chain),
        mode=story_packed.mode,
        full_template=prompts.supervisor_full_prompt,
        short_template=prompts.supervisor_short_prompt,
        past_prompt=story_prompt if is_full_mode else None,
        known_names=list_known_names(app, story_id, story_packed.chain),
        premise=app._store.stories.get_system(story_id),
        context_in_force=context_in_force,
        config=settings.supervisor.config,
    )

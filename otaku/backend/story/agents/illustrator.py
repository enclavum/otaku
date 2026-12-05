"""The illustrator agent's jobs, built from the story as it stands, and
the work around them: the prompt job (`build_prompt_job`); the
drawing its structured prompt describes (`build_draw_job`) and
one drawn again (`build_redraw_job`), each a drawing request with the
reference pictures the story holds; the preset a story draws by
(`choose_drawing_preset`) and why it cannot (`find_drawing_issue`); and
a drawing saved as an illustration (`save_illustration`)."""

import secrets
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from otaku.agents.completion import AgentContextMode
from otaku.agents.illustrator.job import (
    IllustratorDrawJob,
    IllustratorPromptJob,
    IllustratorSubject,
)
from otaku.agents.illustrator.prompt import IllustratorStructuredPrompt
from otaku.backend.app.core.services import App
from otaku.backend.app.pictures import services as pictures
from otaku.backend.story.agents.completion import (
    StoryPacked,
    choose_completion_model,
    list_known_names,
)
from otaku.backend.story.request import assemble
from otaku.backend.story.settings.services import StorySettings, settings_of
from otaku.context import assembler
from otaku.context.prompt import AssembledPrompt
from otaku.integrations import (
    DrawingAspect,
    DrawingHub,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
    IntegrationError,
)
from otaku.store.files import FileType
from otaku.store.pictures import Attachment
from otaku.store.schema import Character, Message
from otaku.templating import render

# The seeds a drawing is given: every engine takes one this large.
_SEED_LIMIT = 2**32
# The shape a scene's picture is drawn in, a redraw's too: wide, in the
# ratio the page sets it in (its plate's, `.otk-plate__pic`).
_ASPECT = DrawingAspect.LANDSCAPE


def build_prompt_job(
    app: App, story_id: int, story_packed: StoryPacked
) -> IllustratorPromptJob | None:
    """The illustrator's prompt job over `story_packed`, what to draw of
    the story as it stands at its newest message — reading the whole of
    it, the story's prompt as its next turn would send it after that
    message, as a warm-up warms it; else its last messages — on the model
    `supervisor.build_supervisor_job` would ask, at its thinking level,
    held to its window alike, with the premise and the names the story
    knows. None for a read of the whole story whose prompt does not fit."""
    settings = settings_of(app, story_id)
    is_full_mode = story_packed.mode is AgentContextMode.FULL
    story_prompt: AssembledPrompt | None = None
    if is_full_mode:
        # The reader's next line, empty, as a warm-up's is
        # (`warm_up.build_warm_up_job`): it never reaches the wire.
        rows = [*story_packed.chain, Message(role="user", body="")]
        try:
            story_prompt = assemble(app, story_id, story_packed.context_window, rows)
        except assembler.ContextOverflowError:
            return None
    completion_model, context_in_force = choose_completion_model(
        app,
        story_packed.mode,
        settings.illustrator.model,
        story_packed.model,
        story_packed.context_window,
    )
    prompts = app._prompts()
    return IllustratorPromptJob(
        provider=completion_model.provider,
        model=completion_model.name,
        thinking_level=app._model_settings(completion_model.name).level,
        story_id=story_id,
        messages=tuple(story_packed.chain),
        mode=story_packed.mode,
        full_template=prompts.illustrator_full_prompt,
        short_template=prompts.illustrator_short_prompt,
        past_prompt=story_prompt,
        known_names=list_known_names(app, story_id, story_packed.chain),
        premise=app._store.stories.get_system(story_id),
        context_in_force=context_in_force,
    )


def build_draw_job(
    app: App,
    story_id: int,
    message_id: int,
    structured_prompt: IllustratorStructuredPrompt,
    *,
    on_progress: Callable[[DrawingProgress], None],
) -> IllustratorDrawJob | None:
    """The message's picture as its structured prompt describes it, its
    positive prompt the message's template (`drawing_message_prompt`) over
    the picture in words and the story's addition after it, one line,
    sent with the references the story already holds, as many as the
    engine takes: each character in frame's card portrait, else their
    kept one. Told its progress (`on_progress`). None where the story's
    engine cannot draw."""
    settings = settings_of(app, story_id)
    drawing_preset = choose_drawing_preset(app, settings)
    if drawing_preset is None:
        return None
    budget = app._integrations.get(DrawingHub).describe(drawing_preset).references
    store = app._store
    references: list[tuple[str, str]] = []  # each its label and its file
    for name in structured_prompt.characters:
        row = _find_character(app, story_id, name)
        file = _find_portrait_file(app, story_id, row) if row is not None else None
        if file is not None:
            references.append((name, file))
    # Numbered as they are sent: a file gone is neither sent nor named.
    sent = [(label, file) for label, file in references if store.files.get_picture(file)]
    sent = sent[:budget]
    return _assemble_draw_job(
        app,
        story_id,
        IllustratorSubject(message_id=message_id),
        positive_prompt=render(
            app._prompts().drawing_message_prompt,
            prompt=" ".join(
                filter(None, (structured_prompt.prompt, settings.illustrator.prompt_addon))
            ),
            references=[
                {"number": number, "label": label}
                for number, (label, _) in enumerate(sent, start=1)
            ],
        ).strip(),
        reference_files=[file for _, file in sent],
        prompt_response=structured_prompt.to_json(),
        on_progress=on_progress,
    )


def build_redraw_job(
    app: App,
    story_id: int,
    illustration_id: int,
    prompt: str | None,
    *,
    on_progress: Callable[[DrawingProgress], None],
) -> tuple[IllustratorDrawJob, int] | None:
    """An illustration of the story drawn again: what was sent to draw it
    sent again as it was — `prompt` in place of its positive prompt where
    given — with a new seed, by the story's preset, with the same prompt
    response; and how many of the pictures it sent along are gone. Told
    its progress (`on_progress`). None where the story has no such
    illustration, or its engine cannot draw."""
    found = next(
        (i for i in app._store.illustrations.list(story_id) if i.id == illustration_id), None
    )
    if found is None:
        return None
    sent = found.drawing_request
    files = [name for name in sent.get("references", []) if isinstance(name, str)]
    positive = prompt.strip() if prompt is not None and prompt.strip() else None
    job = _assemble_draw_job(
        app,
        story_id,
        IllustratorSubject(found.message_id, found.character_id, found.place_name),
        positive_prompt=positive or str(sent.get("positive_prompt", "")),
        negative_prompt=str(sent.get("negative_prompt", "")),
        reference_files=files,
        prompt_response=found.prompt_response,
        on_progress=on_progress,
    )
    return None if job is None else (job, len(files) - len(job.reference_files))


def choose_drawing_preset(app: App, settings: StorySettings) -> str | None:
    """The preset the story's pictures are drawn by — its own, else the
    first — where it can draw; None where it cannot."""
    if find_drawing_issue(app, settings):
        return None
    return _story_preset(app, settings)


def find_drawing_issue(app: App, settings: StorySettings) -> str:
    """Why the story's preset — its own, else the first — cannot draw, as
    its engine says it; "" where it can. Read from the engine's settings
    and files, never from the service."""
    try:
        return app._integrations.get(DrawingHub).describe(_story_preset(app, settings)).issue
    except IntegrationError as e:
        return str(e)


def _story_preset(app: App, settings: StorySettings) -> str:
    """The preset the story draws by: its own, else the first."""
    first = next(iter(app._integrations.get(DrawingHub).presets()), "")
    return settings.illustrator.drawing_preset or first


def save_illustration(app: App, job: IllustratorDrawJob, drawing_result: DrawingResult) -> None:
    """A drawing saved as an illustration of its subject, selected: the
    picture taken in as every picture is (`pictures.read_picture`), its
    file the story's drawing (`FileType.DRAWING`), with what the prompt
    job returned for it and what was sent to draw it. Raises Refused for
    a picture the intake refuses, and sqlite3.IntegrityError for a subject
    gone meanwhile."""
    subject = job.subject
    picture = pictures.save(
        app._store.files,
        FileType.DRAWING,
        pictures.read_picture(pictures.RawFile(drawing_result.data)),
        job.story_id,
        Attachment,
    )
    app._store.illustrations.add(
        job.story_id,
        message_id=subject.message_id,
        character_id=subject.character_id,
        place_name=subject.place_name,
        prompt_response=job.prompt_response,
        drawing_request=job.drawing_request_json,
        picture=picture,
        provider=job.drawing_preset,
    )


def _assemble_draw_job(
    app: App,
    story_id: int,
    subject: IllustratorSubject,
    *,
    positive_prompt: str,
    negative_prompt: str | None = None,
    reference_files: Sequence[str] = (),
    prompt_response: Mapping[str, Any],
    on_progress: Callable[[DrawingProgress], None],
) -> IllustratorDrawJob | None:
    """One drawing of `subject` by the story's preset: the request sent —
    `positive_prompt` as given, `negative_prompt`, else the story's, wide
    (`_ASPECT`), a new seed, and the pictures of `reference_files` the
    files folder still holds, in order. None where the story's engine
    cannot draw."""
    settings = settings_of(app, story_id)
    drawing_preset = choose_drawing_preset(app, settings)
    if drawing_preset is None:
        return None
    pictures_sent: list[DrawingReference] = []
    files_sent: list[str] = []
    for file in reference_files:
        found = app._store.files.get_picture(file)
        if found is not None:
            pictures_sent.append(DrawingReference(*found))
            files_sent.append(file)
    return IllustratorDrawJob(
        story_id=story_id,
        provider="",  # a drawing asks no provider's engine
        model="",
        subject=subject,
        drawing_integration=app._integrations.get(DrawingHub),
        drawing_preset=drawing_preset,
        drawing_request=DrawingRequest(
            positive_prompt=positive_prompt,
            negative_prompt=(
                settings.illustrator.negative_prompt if negative_prompt is None else negative_prompt
            ),
            aspect=_ASPECT,
            seed=_generate_seed(),
            references=tuple(pictures_sent),
        ),
        reference_files=tuple(files_sent),
        prompt_response=prompt_response,
        on_progress=on_progress,
    )


def _find_character(app: App, story_id: int, name: str) -> Character | None:
    """The story's character the structured prompt names — by name or
    alias, case aside; None where the story has no row for them yet."""
    wanted = name.casefold()
    for character in app._store.characters.list(story_id):
        names = (character.name, *character.aliases)
        if any(each.casefold() == wanted for each in names):
            return character
    return None


def _find_portrait_file(app: App, story_id: int, character: Character) -> str | None:
    """The picture a character is sent along by: their card's main
    portrait, else the portrait the story keeps of them; None for
    neither."""
    store = app._store
    card = store.cards.get(character.card_id) if character.card_id is not None else None
    if card is not None and card.portraits:
        return card.portraits[0].file
    kept = store.illustrations.get_selected(story_id, character_id=character.id)
    return kept.picture.file if kept is not None else None


def _generate_seed() -> int:
    """A seed for a drawing, of otaku's own choosing."""
    return secrets.randbelow(_SEED_LIMIT)

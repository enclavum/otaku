"""The illustrator agent's jobs, built from the story as it stands, and
the work around them: the prompt job (`build_prompt_job`); the drawing
its structured prompt describes (`build_draw_job`), one drawn again
(`build_redraw_job`) and one that failed asked again (`build_retry_job`),
each a drawing request with the reference pictures the story holds; why
a story cannot draw with its drawing model — its own, else the one kept
for every story that names none (`find_drawing_issue`) — and the shape a
message's next picture is drawn in (`choose_aspect`); and a drawing
saved as an illustration (`save_illustration`)."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from otaku.agents.completion import AgentContextMode
from otaku.agents.illustrator.job import (
    IllustratorDrawJob,
    IllustratorPromptJob,
    IllustratorSubject,
    read_request_aspect,
)
from otaku.agents.illustrator.prompt import IllustratorStructuredPrompt
from otaku.backend.app.core.services import App
from otaku.backend.app.models import services as domain_models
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
from otaku.providers import (
    DrawingAspect,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
)
from otaku.settings.state import ModelRef, ModelRole
from otaku.store.files import FileType
from otaku.store.pictures import Attachment
from otaku.store.schema import Character, Message
from otaku.templating import render

# ---------- the jobs ----------


def build_prompt_job(
    app: App, story_id: int, story_packed: StoryPacked, *, aspect: DrawingAspect
) -> IllustratorPromptJob | None:
    """The illustrator's prompt job over `story_packed`, what to draw of
    the story as it stands at its newest message — reading the whole of
    it, the story's prompt as its next turn would send it after that
    message, as a warm-up warms it; else its last messages — on the model
    `supervisor.build_supervisor_job` would ask, at its thinking level,
    held to its window alike, with the premise and the names the story
    knows; its picture to be drawn in `aspect`. None for a read of the
    whole story whose prompt does not fit."""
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
        settings.illustrator.prompt_model,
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
        aspect=aspect,
    )


def build_draw_job(
    app: App,
    story_id: int,
    message_id: int,
    structured_prompt: IllustratorStructuredPrompt,
    *,
    aspect: DrawingAspect,
    on_progress: Callable[[DrawingProgress], None],
) -> IllustratorDrawJob | None:
    """The message's picture as its structured prompt describes it, its
    positive prompt the message's template (`drawing_message_prompt`) over
    the picture in words and the story's addition after it, one line,
    sent with the references the story already holds, as many as the
    model takes, its prompt naming those (`IllustratorDrawJob.compose_request`):
    each character in frame's card portrait, else their kept one — drawn
    in `aspect`. Told its progress (`on_progress`). None where the story
    cannot draw."""
    settings = settings_of(app, story_id)
    references: list[tuple[str, str]] = []  # each its label and its file
    for name in structured_prompt.characters:
        row = _find_character(app, story_id, name)
        file = _find_portrait_file(app, story_id, row) if row is not None else None
        if file is not None:
            references.append((name, file))
    template = app._prompts().drawing_message_prompt
    prompt = " ".join(filter(None, (structured_prompt.prompt, settings.illustrator.prompt_addon)))

    def compose(labels: Sequence[str]) -> str:
        # numbered as they are sent: a file gone is neither sent nor named
        named = [{"number": n, "label": label} for n, label in enumerate(labels, start=1)]
        return render(template, prompt=prompt, references=named).strip()

    return _assemble_draw_job(
        app,
        story_id,
        IllustratorSubject(message_id=message_id),
        positive_prompt=compose([label for label, _ in references]),
        references=references,
        compose_prompt=compose,
        prompt_response=structured_prompt.to_json(),
        aspect=aspect,
        on_progress=on_progress,
    )


def build_redraw_job(
    app: App,
    story_id: int,
    illustration_id: int,
    prompt: str | None,
    negative_prompt: str | None = None,
    *,
    on_progress: Callable[[DrawingProgress], None],
) -> tuple[IllustratorDrawJob, int] | None:
    """An illustration of the story drawn again: what was sent to draw it
    sent again as it was — `prompt` in place of its positive prompt and
    `negative_prompt` of its negative one where given, "" for none — in its
    own shape, with a new seed, with the story's drawing model, with the
    same prompt response; and how many of the pictures it sent along are
    gone. Told its progress (`on_progress`). None where the story has no
    such illustration, or cannot draw."""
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
        negative_prompt=(
            negative_prompt.strip()
            if negative_prompt is not None
            else str(sent.get("negative_prompt", ""))
        ),
        references=[("", file) for file in files],
        prompt_response=found.prompt_response,
        aspect=read_request_aspect(sent),
        on_progress=on_progress,
    )
    return None if job is None else (job, len(files) - len(job.reference_files))


def build_retry_job(
    app: App,
    job: IllustratorDrawJob,
    *,
    on_progress: Callable[[DrawingProgress], None],
) -> IllustratorDrawJob | None:
    """A drawing that failed, asked again: what was to be sent sent again
    — its prompts, its shape, the pictures it would send along, its prompt
    written for those it sends where it was — with a new seed, with the
    story's drawing model as it is now, with the same prompt response.
    Told its progress (`on_progress`). None where the story cannot draw."""
    request = job.drawing_request
    labels = job.reference_labels or ("",) * len(job.reference_files)
    return _assemble_draw_job(
        app,
        job.story_id,
        job.subject,
        positive_prompt=request.positive_prompt,
        negative_prompt=request.negative_prompt,
        references=list(zip(labels, job.reference_files, strict=True)),
        compose_prompt=job.compose_prompt,
        prompt_response=job.prompt_response,
        aspect=request.aspect,
        on_progress=on_progress,
    )


def _assemble_draw_job(
    app: App,
    story_id: int,
    subject: IllustratorSubject,
    *,
    positive_prompt: str,
    negative_prompt: str | None = None,
    references: Sequence[tuple[str, str]] = (),
    compose_prompt: Callable[[Sequence[str]], str] | None = None,
    prompt_response: Mapping[str, Any],
    aspect: DrawingAspect,
    on_progress: Callable[[DrawingProgress], None],
) -> IllustratorDrawJob | None:
    """One drawing of `subject` with the story's drawing model: the request
    sent — `positive_prompt` as given, else written for the pictures sent
    by `compose_prompt`; `negative_prompt`, else the story's; `aspect`; a
    new seed; and the pictures of `references` — each its label and its
    file — the files folder still holds, in order. None where the story
    cannot draw."""
    settings = settings_of(app, story_id)
    drawing_model = _find_drawing_model(app, settings)
    drawing_client, _ = domain_models.find_drawing_client(app, drawing_model)
    if drawing_client is None or drawing_model is None:
        return None
    pictures_sent: list[DrawingReference] = []
    kept: list[tuple[str, str]] = []
    for label, file in references:
        found = app._store.files.get_picture(file)
        if found is not None:
            pictures_sent.append(DrawingReference(*found))
            kept.append((label, file))
    return IllustratorDrawJob(
        story_id=story_id,
        provider="",  # a drawing asks no provider's engine
        model="",
        subject=subject,
        drawing_client=drawing_client,
        drawing_model=drawing_model.name,
        drawing_request=DrawingRequest(
            positive_prompt=positive_prompt,
            negative_prompt=(
                settings.illustrator.negative_prompt if negative_prompt is None else negative_prompt
            ),
            aspect=aspect,
            seed=domain_models.generate_seed(),
            references=tuple(pictures_sent),
        ),
        reference_files=tuple(file for _, file in kept),
        reference_labels=tuple(label for label, _ in kept) if compose_prompt else (),
        compose_prompt=compose_prompt,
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


# ---------- what a story draws with ----------


def choose_aspect(
    app: App, story_id: int, message_id: int, settings: StorySettings
) -> DrawingAspect:
    """The shape the message's next picture is drawn in: its pictures'
    where it has some — a message's pictures keep one shape — else the
    story's own (`illustrator.aspect`)."""
    kept = app._store.illustrations.get_selected(story_id, message_id=message_id)
    if kept is None:
        return settings.illustrator.aspect
    return read_request_aspect(kept.drawing_request)


def find_drawing_issue(app: App, settings: StorySettings) -> str:
    """Why the story's drawing model — its own, else the one kept for
    every story that names none — cannot draw as configured; "" where it
    may. Read from the settings alone, never from the engine."""
    return domain_models.find_drawing_client(app, _find_drawing_model(app, settings))[1]


def _find_drawing_model(app: App, settings: StorySettings) -> ModelRef | None:
    """The model the story draws with: its own, else the one kept for every
    story that names none; None for neither."""
    return ModelRef.parse(settings.illustrator.drawing_model) or app._model(ModelRole.ILLUSTRATION)


# ---------- a drawing kept ----------


def save_illustration(
    app: App,
    job: IllustratorDrawJob,
    drawing_result: DrawingResult,
    drawing_request: DrawingRequest,
) -> None:
    """A drawing saved as an illustration of its subject, selected: the
    picture taken in as every picture is (`pictures.read_picture`), its
    file the story's drawing (`FileType.DRAWING`), with what the prompt
    job returned for it, what was sent to draw it (`drawing_request`, the
    engine taking the first of its pictures) and the provider and model it
    was drawn with. Raises Refused for a picture the intake refuses, and
    sqlite3.IntegrityError for a subject gone meanwhile."""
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
        drawing_request=job.describe_request(drawing_request, drawing_result.references),
        picture=picture,
        provider=job.drawing_client.config.name,
        model=job.drawing_model,
    )

"""A story's illustrations as a frontend reaches them: the story's
illustrator, asked for a picture of a message, read as it stands until
it is done, its picture so far among it, stopped, and its last job, which
failed or was stopped, asked again (`IllustratorResource`, `IllustratorPreviewResource`,
`IllustratorRetriesResource`); and an
illustration read, selected, deleted (`IllustrationsResource`) and drawn
again (`RedrawsResource`). A message's illustrations ride the message
(`story.messages`). The work is the domain's
(`story.illustrations.services`)."""

from otaku.backend.app.core.services import App
from otaku.backend.app.pictures.schemas import ServedPicture
from otaku.backend.base import Changed, Resource
from otaku.backend.story.illustrations import services as domain_illustrations
from otaku.backend.story.illustrations.schemas import (
    Illustration,
    Illustrator,
    as_illustration,
    as_illustrator,
)


class IllustratorResource(Resource):
    """/stories/{story}/illustrator — the story's illustrator: the picture
    it is asked for, and its work as it stands."""

    def __init__(self, app: App) -> None:
        super().__init__(app)
        self.preview = IllustratorPreviewResource(app)
        self.retries = IllustratorRetriesResource(app)

    def create(self, story_id: int, *, message_id: int) -> Changed[Illustrator]:
        """Ask the illustrator for a picture of a message on the story's
        chain, now — whatever it was at work on stopped — answered at
        once, running, for a client to read again until it is done; the
        picture lands among the message's illustrations, selected. Raises
        NotFound for a story that is not there and a message not on its
        chain, Conflict where the story's illustrator is off, its engine
        cannot draw, or it cannot picture the message."""
        work, said = domain_illustrations.illustrate(self._app, story_id, message_id)
        return Changed(as_illustrator(story_id, work), said)

    def get(self, story_id: int) -> Illustrator:
        """The story's illustrator at work — writing what to draw, then
        drawing it, its step — or the work it last did. Raises NotFound
        where it did none this launch."""
        return as_illustrator(
            story_id, domain_illustrations.get_illustrator_work(self._app, story_id)
        )

    def delete(self, story_id: int) -> Changed[None]:
        """Stop the story's illustrator — nothing is kept, a picture its
        message showed before still shown. Refused where nothing is at
        work."""
        return Changed(None, domain_illustrations.stop_illustrator(self._app, story_id))


class IllustratorPreviewResource(Resource):
    """/stories/{story}/illustrator/preview — the picture so far of the
    story's drawing at work."""

    def get(self, story_id: int) -> ServedPicture:
        """The picture so far, as the engine last sent it, with its media
        type. Raises NotFound where it has sent none yet."""
        data, media_type = domain_illustrations.get_preview(self._app, story_id)
        return ServedPicture(data, media_type)


class IllustratorRetriesResource(Resource):
    """/stories/{story}/illustrator/retries — the illustrator's last job,
    which failed or was stopped, asked again."""

    def create(self, story_id: int) -> Changed[Illustrator]:
        """Ask the illustrator's last job on the story this launch, which
        failed or was stopped, again: what to draw written again for its message, or the
        drawing sent again with a new seed with the story's drawing model as it is
        now — answered at once, running, as `create` on the illustrator
        is. Raises NotFound for a story that is not there, Conflict where
        the story's illustrator is off, its engine cannot draw, or its last
        job neither failed nor was stopped, or cannot be asked again."""
        work, said = domain_illustrations.retry_illustrator(self._app, story_id)
        return Changed(as_illustrator(story_id, work), said)


class IllustrationsResource(Resource):
    """/stories/{story}/illustrations/{illustration} — one of a story's
    illustrations."""

    def __init__(self, app: App) -> None:
        super().__init__(app)
        self.redraws = RedrawsResource(app)

    def get(self, story_id: int, illustration_id: int) -> Illustration:
        """One illustration of the story. Raises NotFound for one not the
        story's."""
        return as_illustration(
            domain_illustrations.get_illustration(self._app, story_id, illustration_id)
        )

    def update(
        self, story_id: int, illustration_id: int, *, selected: bool
    ) -> Changed[Illustration]:
        """Select the illustration — what its message shows from now on,
        and after a reload. Moves no head. Raises NotFound for one not the
        story's, Invalid for `selected` false: another is selected in its
        place."""
        found, said = domain_illustrations.select_illustration(
            self._app, story_id, illustration_id, selected
        )
        return Changed(as_illustration(found), said)

    def delete(self, story_id: int, illustration_id: int) -> Changed[None]:
        """Delete the illustration — the undo of a redraw — the one before
        it, else after, shown where it was. Raises NotFound for one not
        the story's."""
        return Changed(
            None, domain_illustrations.delete_illustration(self._app, story_id, illustration_id)
        )


class RedrawsResource(Resource):
    """/stories/{story}/illustrations/{illustration}/redraws — an
    illustration drawn again."""

    def create(
        self,
        story_id: int,
        illustration_id: int,
        *,
        prompt: str | None = None,
        negative_prompt: str | None = None,
    ) -> Changed[Illustrator]:
        """Draw the illustration again: what was sent to draw it sent again
        with a new seed — `prompt` in place of its positive prompt and
        `negative_prompt` of its negative one where given, "" for none — no
        model asked, answered at once as the illustrator's work,
        running; the new picture lands beside it, selected. Raises
        NotFound for one not the story's, Conflict where the story's
        illustrator is off or its engine cannot draw."""
        work, said = domain_illustrations.redraw(
            self._app, story_id, illustration_id, prompt, negative_prompt
        )
        return Changed(as_illustrator(story_id, work), said)

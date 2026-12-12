"""A story's illustrations, as the page asks for and follows them: the
story's illustrator asked for a picture of a message, polled until it is
done — its picture so far among it, bytes the page shows in the plate's
well — stopped, and its last job, which failed or was stopped, asked
again; an
illustration read, selected, deleted and drawn again, polled the same
way. A message's illustrations ride the message."""

from typing import Any

from otaku.backend.api import Api
from otaku.web.api.request import Accepted, Ask, Blob, Route, changed, plain
from otaku.web.api.story.stories import tagged


def _illustrate(api: Api, ask: Ask) -> Accepted:
    """A picture of `message_id`, now: started, and polled where it lives
    until it is done."""
    story_id = ask.id("story")
    started = api.stories.illustrator.create(story_id, message_id=ask.integer("message_id"))
    return Accepted(changed(started), f"/api/stories/{story_id}/illustrator")


def _retry(api: Api, ask: Ask) -> Accepted:
    """The illustrator's last job, which failed or was stopped, asked
    again: started, and polled where it lives until it is done."""
    story_id = ask.id("story")
    started = api.stories.illustrator.retries.create(story_id)
    return Accepted(changed(started), f"/api/stories/{story_id}/illustrator")


def _preview(api: Api, ask: Ask) -> Blob:
    """The drawing's picture so far: a new one under the same path at
    every step."""
    picture = api.stories.illustrator.preview.get(ask.id("story"))
    return Blob(picture.data, picture.media_type)


def _select(api: Api, ask: Ask) -> Any:
    """The illustration selected: the body's `selected`, true."""
    return changed(
        api.stories.illustrations.update(
            ask.id("story"), ask.id("illustration"), selected=ask.flag("selected")
        )
    )


def _redraw(api: Api, ask: Ask) -> Accepted:
    """The illustration drawn again, `prompt` in place of the positive
    prompt and `negative_prompt` of the negative one where the body gives
    them: started, and polled where the illustrator's work lives until it
    is done."""
    story_id = ask.id("story")
    prompt = ask.need("prompt") if "prompt" in ask.body else None
    negative = ask.need("negative_prompt") if "negative_prompt" in ask.body else None
    started = api.stories.illustrations.redraws.create(
        story_id, ask.id("illustration"), prompt=prompt, negative_prompt=negative
    )
    return Accepted(changed(started), f"/api/stories/{story_id}/illustrator")


# ---------- the rows ----------


ROUTES: dict[tuple[str, str], Route] = {
    ("POST", "/api/stories/{story}/illustrator"): tagged(_illustrate),
    ("GET", "/api/stories/{story}/illustrator"): tagged(
        lambda api, ask: plain(api.stories.illustrator.get(ask.id("story")))
    ),
    ("DELETE", "/api/stories/{story}/illustrator"): tagged(
        lambda api, ask: changed(api.stories.illustrator.delete(ask.id("story")))
    ),
    ("GET", "/api/stories/{story}/illustrator/preview"): _preview,
    ("POST", "/api/stories/{story}/illustrator/retries"): tagged(_retry),
    ("GET", "/api/stories/{story}/illustrations/{illustration}"): tagged(
        lambda api, ask: plain(
            api.stories.illustrations.get(ask.id("story"), ask.id("illustration"))
        )
    ),
    ("PATCH", "/api/stories/{story}/illustrations/{illustration}"): tagged(_select),
    ("DELETE", "/api/stories/{story}/illustrations/{illustration}"): tagged(
        lambda api, ask: changed(
            api.stories.illustrations.delete(ask.id("story"), ask.id("illustration"))
        )
    ),
    ("POST", "/api/stories/{story}/illustrations/{illustration}/redraws"): tagged(_redraw),
}

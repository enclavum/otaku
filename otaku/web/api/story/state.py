"""A story's state, as the page reads and edits it — as it stands, as
it stood at a message, the author's edits laid on it, and those edits of
the one at a message — the review that makes it: run at a message now,
polled until it is done, given up — and the state schema a state
is laid out by."""

from typing import Any

from otaku.backend.api import AgentContextMode, Api
from otaku.web.api.request import Accepted, Ask, Route, changed, plain
from otaku.web.api.story.stories import tagged


def _update_overrides(api: Api, ask: Ask) -> Any:
    """The author's edits of the state at a message, the body a merge
    patch on the ones it had — `null` for one taking it back."""
    return changed(
        api.stories.messages.state.overrides.update(
            ask.id("story"), ask.id("message"), patch=ask.body
        )
    )


def _review(api: Api, ask: Ask) -> Accepted:
    """A review at `message_id`, now: reading the story as `mode` says
    ("full" or "short"), else as the story's reviews do — started, and
    polled where it lives until it is done. A mode of neither is a
    malformed request."""
    story_id = ask.id("story")
    mode = AgentContextMode(ask.body["mode"]) if ask.body.get("mode") is not None else None
    started = api.stories.review.create(story_id, message_id=ask.integer("message_id"), mode=mode)
    return Accepted(changed(started), f"/api/stories/{story_id}/review")


# ---------- the rows ----------


ROUTES: dict[tuple[str, str], Route] = {
    ("GET", "/api/stories/{story}/state"): tagged(
        lambda api, ask: plain(api.stories.state.get(ask.id("story")))
    ),
    ("GET", "/api/stories/{story}/messages/{message}/state"): tagged(
        lambda api, ask: plain(api.stories.messages.state.get(ask.id("story"), ask.id("message")))
    ),
    ("PATCH", "/api/stories/{story}/messages/{message}/state/overrides"): tagged(_update_overrides),
    ("DELETE", "/api/stories/{story}/messages/{message}/state/overrides"): tagged(
        lambda api, ask: changed(
            api.stories.messages.state.overrides.delete(ask.id("story"), ask.id("message"))
        )
    ),
    ("POST", "/api/stories/{story}/review"): tagged(_review),
    ("GET", "/api/stories/{story}/review"): tagged(
        lambda api, ask: plain(api.stories.review.get(ask.id("story")))
    ),
    ("DELETE", "/api/stories/{story}/review"): tagged(
        lambda api, ask: changed(api.stories.review.delete(ask.id("story")))
    ),
    ("GET", "/api/state-schema"): lambda api, ask: plain(api.state_schema.get()),
}

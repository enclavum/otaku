"""A story's settings, as the page reads and moves them: each switch and
its values by the name the story stores it under, the fields given laid
over it."""

from collections.abc import Mapping
from typing import Any

from otaku.backend.api import UNCHANGED, Api, Unchanged
from otaku.web.api.request import Ask, Route, changed, plain
from otaku.web.api.story.stories import tagged


def _update_setting(api: Api, ask: Ask) -> Any:
    """One setting of a story, what the body gives laid over it: its
    switch (`enabled`), and any of its values by name (`values`), each
    in its plain form; what each may take is the setting's to refuse. A
    switch that is no boolean, `values` that is no object and a value of
    the wrong shape are a malformed request."""
    values: Mapping[str, object] | Unchanged = UNCHANGED
    if "values" in ask.body:
        values = ask.body["values"]
        if not isinstance(values, dict):
            raise TypeError("values is not an object")
    return changed(
        api.stories.settings.update(
            ask.id("story"),
            ask.params["setting"],
            enabled=ask.flag("enabled") if "enabled" in ask.body else UNCHANGED,
            values=values,
        )
    )


# ---------- the rows ----------


ROUTES: dict[tuple[str, str], Route] = {
    ("GET", "/api/stories/{story}/settings"): tagged(
        lambda api, ask: {"items": plain(api.stories.settings.list(ask.id("story")))}
    ),
    ("GET", "/api/stories/{story}/settings/{setting}"): tagged(
        lambda api, ask: plain(api.stories.settings.get(ask.id("story"), ask.params["setting"]))
    ),
    ("PATCH", "/api/stories/{story}/settings/{setting}"): tagged(_update_setting),
}

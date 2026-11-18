"""What `story.settings.resources` answers: its schemas."""

from __future__ import annotations

from typing import Any

from otaku.backend.base import Schema
from otaku.backend.story.settings.services import StorySettingLayout, StorySettingSupervisor

# The layout setting: the name a story stores it under, and the layout a
# story is read in until it says otherwise — a story not made yet's too.
LAYOUT_SETTING = StorySettingLayout.name

DEFAULT_LAYOUT = StorySettingLayout.default_layout

# The supervisor's setting: the name a story stores it under.
SUPERVISOR_SETTING = StorySettingSupervisor.name


class StorySettingValue(Schema):
    """One value a setting takes beside its switch, as a frontend draws
    it: the name the story stores it under, which a write names it by,
    what to call it, the value as it stands, and what it is one of where
    it is a choice (empty for a flag or a text). A choice's value and its
    choices are positions or an enum's members, each naming itself (a
    position's `.text`)."""

    name: str
    label: str
    value: Any
    choices: tuple[Any, ...]


class StorySetting(Schema):
    """One setting of a story as a frontend draws it: the name the story
    stores it under and its label; the tool it switches on, by the tool's
    name (None for none); whether it is on; the text it injects as
    `/context` names it and the prompts.toml key of otaku's prompt it
    sends (None where it injects nothing, or the text is the reader's
    own); and the values it takes beside its switch, in the order its
    class declares them — where its text rides ("position"), the story's
    own reminder ("reminder_text"), whether the notes are shown
    ("display_notes"), the layout ("layout"), what the supervisor reads
    ("mode") and what of the state it follows — a setting holding only
    its own."""

    name: str
    label: str
    tool: str | None
    enabled: bool
    injection_label: str | None
    prompt_name: str | None
    values: tuple[StorySettingValue, ...]

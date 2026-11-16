"""A story's settings as its row's `settings` column records them
(`StorySettingDB`), and the mode a row is written in (`StoryMode`,
`messages.mode`)."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Self

# A setting's name as an older build stored it, and the name it is read
# under now: the story's next settings write stores it so.
_RENAMED = {
    "use_story_reminder": "story_reminder",
    "use_shared_reminder": "shared_reminder",
    "allow_questions": "questions",
    "allow_assistant_notes": "notes",
    "allow_system_info": "system_info",
    "allow_web_search": "web_search",
}


@dataclass(frozen=True)
class StorySettingDB:
    """One setting of a story, as the `settings` column records it: its
    switch, and its own values by the names it stores them under, each
    as JSON holds it — a flag, a text, a number, the plain form of a
    place or a layout. WHICH settings there are, what values each takes
    and what a story that says nothing has, is no business of the
    column's (`backend.story.settings.services`)."""

    name: str
    enabled: bool = False
    values: Mapping[str, object] = field(default_factory=dict)

    @classmethod
    def from_json(cls, text: str) -> tuple[Self, ...]:
        """The column read back: every setting it holds, in its order,
        with whatever values it holds. `enabled` that is not `true` is
        False, and a text that is no JSON object of objects holds none;
        what a value's word makes sense as is its setting's to say."""
        out = []
        for name, state in cls._parse(text).items():
            if not isinstance(state, dict):
                continue
            values = {key: value for key, value in state.items() if key != "enabled"}
            out.append(cls(name=name, enabled=state.get("enabled") is True, values=values))
        return tuple(out)

    @classmethod
    def to_json(cls, settings: Sequence[Self], current: str = "") -> str:
        """The column's text with these settings in it — a MERGE over
        `current`, never a rewrite: a JSON key bumps no schema version, so
        an older build can meet a newer one's keys and must hand them back
        whole. A setting's values are laid over the ones it holds: one
        not named stays as it is. Keys are sorted, the settings' and each
        setting's own, so the text never depends on the order of writes."""
        column = cls._parse(current)
        for setting in settings:
            state = column.get(setting.name)
            state = dict(state) if isinstance(state, dict) else {}
            state.update(setting.values)
            state["enabled"] = setting.enabled
            column[setting.name] = state
        return json.dumps(column, ensure_ascii=False, sort_keys=True)

    @staticmethod
    def _parse(text: str) -> dict[str, object]:
        """The column's text parsed: the JSON object it holds, or an empty
        dict for anything else — nothing, garbage, a list. A setting under
        a name it no longer has is read under its new one (`_RENAMED`)."""
        try:
            parsed = json.loads(text) if text else {}
        except ValueError:
            return {}
        if not isinstance(parsed, dict):
            return {}
        for old, new in _RENAMED.items():
            if old in parsed and new not in parsed:
                parsed[new] = parsed.pop(old)
        return parsed


class StoryMode(Enum):
    """The mode a story is written in: STORY one text, the reader's lines
    and the model's replies running on into each other; CHAT turns, each
    a paragraph of its own. A layout has one (`Layout.mode`), and
    `messages.mode` holds the one a row was written in — how it joins
    the text is decided off that (`context.assembler.get_join_type`)."""

    STORY = "story"
    CHAT = "chat"

    @classmethod
    def from_value(cls, value: object) -> "StoryMode":
        """The stored word; CHAT for anything this build does not know."""
        return next((each for each in cls if each.value == value), cls.CHAT)

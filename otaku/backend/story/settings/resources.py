"""A story's settings as a frontend reaches them (`StorySettingsResource`):
each switch and its values, by the name a story stores it under, read as
it stands — what the story stored laid over the defaults — and changed
one field at a time. The work is the domain's (`story.settings.services`)."""

from __future__ import annotations

from collections.abc import Mapping

from otaku.backend.base import UNCHANGED, Changed, Resource, Unchanged
from otaku.backend.story.settings import services as domain_settings
from otaku.backend.story.settings.schemas import StorySetting, StorySettingValue
from otaku.backend.story.settings.services import InjectingSetting
from otaku.backend.story.settings.services import StorySetting as DomainStorySetting


class StorySettingsResource(Resource):
    """/stories/{story}/settings — a story's settings, each by its name."""

    def list(self, story_id: int) -> list[StorySetting]:
        """Every setting of a story as it stands — what it stored laid
        over the defaults — in the order they are sent where they share a
        place. Raises NotFound for a story that is not there."""
        return [_setting(setting) for setting in domain_settings.list_settings(self._app, story_id)]

    def get(self, story_id: int, setting: str) -> StorySetting:
        """One setting of a story as it stands. Raises NotFound for a
        story or a setting that is not there."""
        return _setting(domain_settings.get_setting(self._app, story_id, setting))

    def update(
        self,
        story_id: int,
        setting: str,
        *,
        enabled: bool | Unchanged = UNCHANGED,
        values: Mapping[str, object] | Unchanged = UNCHANGED,
    ) -> Changed[StorySetting]:
        """Change one setting of a story: its switch, and any of its
        values by the name the setting holds it under (`StorySetting.values`),
        each as the setting holds it or in its plain form; what is not
        given stays. The notice is the setting's own confirmation. Raises
        NotFound for a story or a setting that is not there, Invalid for
        what the setting does not take, and TypeError for a value of the
        wrong shape."""
        said = domain_settings.update_setting(
            self._app,
            story_id,
            setting,
            enabled=None if isinstance(enabled, Unchanged) else enabled,
            values=None if isinstance(values, Unchanged) else values,
        )
        return Changed(self.get(story_id, setting), said)


def _setting(setting: DomainStorySetting) -> StorySetting:
    """A setting as a frontend draws it."""
    injecting = setting if isinstance(setting, InjectingSetting) else None
    return StorySetting(
        name=setting.name,
        label=setting.label,
        tool=setting.tool.name if setting.tool is not None else None,
        enabled=setting.enabled,
        injection_label=injecting.injection_label if injecting is not None else None,
        prompt_name=injecting.prompt_name if injecting is not None else None,
        values=tuple(
            StorySettingValue(
                name=value.name,
                label=value.label,
                value=setting.value(value.name),
                choices=value.choices,
            )
            for value in setting.values
        ),
    )

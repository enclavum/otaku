"""The settings, typed, carried out where a command does more than
call the door: the look a story is read in (`/set mode`, the twin of
`backend.story.settings`), the terminal's own word for its two looks,
written as the story's layout; what the supervisor reads of the story
(`/set supervisor`), written as the story's setting too; and the page
served beside the chat (`/set serve`, the terminal's slice of
`backend.app.settings`), the setting written and the serving started or
stopped with it."""

from otaku.terminal.api import LAYOUT_SETTING, SUPERVISOR_SETTING, Layout, SupervisorMode
from otaku.terminal.api import settings as api_settings
from otaku.terminal.chat.chat import Chat
from otaku.terminal.dispatch import messages
from otaku.terminal.tty import error_line

# The words /set mode takes and the layout each stores: the terminal draws
# a story as one text or as turns, so it names two of the four the story's
# layout setting holds (the page sets all four).
_MODES = {"story": Layout.CANVAS, "chat": Layout.MANUSCRIPT}
# The words /set supervisor takes: the setting's own.
_SUPERVISOR_MODES = {each.value: each for each in SupervisorMode}


def set_mode(chat: Chat, raw: str) -> None:
    """`/set mode` — the terminal's own word for its two looks, written as
    the story's layout setting (`api.stories.LAYOUT_SETTING`), so it forks and
    dies with the story; "" reports it: story for a layout drawn as one
    text, chat otherwise. A switch that changed the look shows the last
    turns in the new one, as `/last` does."""
    value = raw.strip().lower()
    before = chat.layout.mode
    if value:
        chosen = _MODES.get(value)
        if chosen is None:
            chat.say("Usage: /set mode chat|story")
            return
        if chat.story_id is None:
            chat.draft_layout = chosen
        else:
            chat.api.stories.settings.update(
                chat.story_id, LAYOUT_SETTING, values={"layout": chosen}
            )
            chat.refresh()
    chat.say(f"Mode: {chat.layout.mode.value}")
    if chat.layout.mode is not before and chat.messages():
        messages.last(chat, "")


def set_supervisor(chat: Chat, raw: str) -> None:
    """`/set supervisor` — what the supervisor reads of the story to track
    its state after each reply, written as the story's setting
    (`SUPERVISOR_SETTING`), so it forks and dies with the story — the
    story made for it where there is none yet, as a first line makes
    one; "" reports it, off while there is no story."""
    value = raw.strip().lower()
    chosen = _SUPERVISOR_MODES.get(value)
    if value and chosen is None:
        chat.say("Usage: /set supervisor off|full|tail")
        return
    if chosen is None or (chat.story_id is None and chosen is SupervisorMode.OFF):
        standing = SupervisorMode.OFF
        if chat.story_id is not None:
            setting = chat.api.stories.settings.get(chat.story_id, SUPERVISOR_SETTING)
            standing = setting.values["mode"].value
        chat.say(f"Supervisor: {standing.value}")
        return
    with chat.writing() as story_id:
        said = chat.api.stories.settings.update(
            story_id, SUPERVISOR_SETTING, values={"mode": chosen}
        ).notice
    chat.say(said)


def set_serve(chat: Chat, raw: str) -> None:
    """`/set serve [on|off]` — the setting written, then the page served
    or stopped to match it; a page that cannot be served is said, the
    setting standing. Bare reports where it stands."""
    chat.say(api_settings.set_serve(chat.api, raw))
    if not raw.strip():
        return
    if chat.api.settings.terminal.get().serve:
        failure = chat.serve()
        if failure is not None:
            chat.say(error_line(failure))
    else:
        chat.stop_serving()

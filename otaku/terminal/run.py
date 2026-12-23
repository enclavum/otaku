"""The terminal frontend's life, as `web.run` is the page's. `run` owns
the launch chrome (theme, notices, banner, resume echo, the agents
started with the repaint hook) and the prompt → submission loop with its spacing
contract; `submit` routes one line (a command dispatches through
`dispatch`, story syntax plays through the stream renderer,
Ctrl+R loops regenerate in place) and contains its crashes at the line
boundary via `app.record_crash`.

Every submission ends with one blank line before the next prompt — the
gap lives in the ledger, once, not at each print site. The typed line
counts as output (it stays on screen); a shortcut's erased prompt line
does not, so a picker cancelled without a word leaves the screen exactly
as it was.
"""

import contextlib
import functools
import re
import signal
import sys
import threading
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.application import Application
from prompt_toolkit.application.current import get_app_or_none
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples, to_formatted_text

from otaku.console import banner
from otaku.terminal.api import Api, App, NotFound, Refused
from otaku.terminal.chat import landing, stream
from otaku.terminal.chat.chat import RESUME_TURNS, Chat
from otaku.terminal.commands import FULL_SCREEN, SHORTCUTS, is_command
from otaku.terminal.dispatch import dispatch
from otaku.terminal.prompt import pictures
from otaku.terminal.prompt.answers import AnswerMenu
from otaku.terminal.prompt.keys import STATE_SCREEN
from otaku.terminal.prompt.lines import Carry, LineAssembler
from otaku.terminal.prompt.session import CHAT_PLACEHOLDER, build_prompt
from otaku.terminal.screens import models as screen_models
from otaku.terminal.screens import state as screen_state
from otaku.terminal.tty import (
    BOLD,
    CLOUD_PROMPT_PREFIX,
    CURSOR_BLINK_ON,
    MODIFY_OTHER_KEYS_OFF,
    MODIFY_OTHER_KEYS_ON,
    PROMPT_CONTINUATION,
    PROMPT_PREFIX,
    RESET,
    SHOW_CURSOR,
    error_line,
    shadow,
    theme,
    wrap,
)
from otaku.terminal.tty.cursor import measure, release_caret, terminal_width
from otaku.terminal.tty.render import last_turns
from otaku.terminal.tty.statusline import StatusLine


def run(app: App) -> None:
    """The whole terminal life over the app (`_run`), SIGTERM — a
    `docker stop`, a `kill` — quitting it as /quit does (`_terminate`)."""
    terminated = threading.Event()
    previous = signal.signal(signal.SIGTERM, functools.partial(_terminate, terminated))
    try:
        _run(app, terminated)
    except KeyboardInterrupt:
        if not terminated.is_set():
            raise
    finally:
        signal.signal(signal.SIGTERM, previous)
        # the caret given back to the shell shown, should it be held hidden
        # as the terminal ends (`tty.cursor.hold_caret`)
        sys.stdout.write(SHOW_CURSOR)
        sys.stdout.flush()


def _terminate(terminated: threading.Event, *_: object) -> None:
    """SIGTERM: the loop ends. A prompt or a screen up is closed as Ctrl+C
    closes it; anything else — a reply streaming above all — is cut as
    Ctrl+C cuts it, what streamed kept."""
    terminated.set()
    running = get_app_or_none()
    if running is not None and running.is_running and running.loop is not None:
        running.loop.call_soon_threadsafe(_interrupt, running)
    else:
        raise KeyboardInterrupt


def _interrupt(running: Application[Any]) -> None:
    with contextlib.suppress(Exception):  # already on its way out
        running.exit(exception=KeyboardInterrupt())


def _run(app: App, terminated: threading.Event) -> None:
    """The whole terminal life over the app, until /quit, EOF or SIGTERM: settle
    the theme (before anything draws — the background ask reads stdin,
    which belongs to prompt_toolkit from the first prompt on), serve the
    page beside the chat where the reader asked for it (`/set serve`),
    print what its launch had to say (`AppInfo.launch_facts`: the notices, the
    bold hint over the resumed scene), then the banner, open the model picker
    when the app arrived model-less (nothing remembered — the launch-time
    pick is THIS loop's, not the backend's), echo the resumed scene into
    the ledger, start the agents with the repaint hook, then prompt →
    submit; the serving stops with the chat. `app.close()` stays the
    caller's (cli's)."""
    # a copy of the screen kept from the first write on, for the state's
    # box to draw behind it (`tty.shadow`)
    shadow.record()
    api = Api(app)
    launch_facts = api.app.get().launch_facts
    looks = api.settings.terminal.get()
    theme.use(looks)
    wrap.set_mode(looks.wrap_mode)
    # Some terminals (Ghostty) need the explicit blink opt-in on top of
    # the DECSCUSR shape escape prompt_toolkit emits.
    sys.stdout.write(CURSOR_BLINK_ON)
    sys.stdout.flush()

    chat = Chat(app)
    # The story the last run landed in, resumed mid-scene.
    if (resumed := api.settings.get().last_story) is not None:
        chat.land(resumed)
    # The launch's reports — created files, stale settings, keys that
    # would not open — before anything else draws, one blank line after
    # the lot; the page served beside the chat where the reader asked for
    # it (`/set serve`), one that cannot be served said among them, the
    # setting standing.
    reports = list(launch_facts.notices)
    if looks.serve and (failure := chat.serve()) is not None:
        reports.append(failure)
    for report in reports:
        print(report)
    if reports:
        print()
    # The launch-time pick, before the banner names the model: the picker
    # runs only when nothing is remembered — Esc is not a cancel, the
    # app simply stays model-less (the same state /model's Esc
    # leaves behind).
    if api.app.get().model is None:
        screen_models.pick(api)
    # The status row reserved on the bottom row before the launch prints,
    # as a reply's is (`StatusLine.pinned`), what it reads worked out first:
    # the first prompt takes it over in place, where — opening on the
    # bottom row — it would scroll the whole screen a row to make room.
    chat.context_fill = _context_fill(chat)
    with chat.status_line.pinned():
        if looks.show_banner:
            # Each field the backend's; the no-model fallback is this
            # frontend's own wording.
            model = api.app.get().model
            print(
                banner.render_terminal(
                    banner.AppFacts(
                        model=model.name if model is not None else "(no model)",
                        provider=model.provider if model is not None else "",
                        context_window=model.context_window if model is not None else None,
                        newer_version=launch_facts.newer_version,
                    )
                )
            )
        carry = Carry()
        assembler = LineAssembler()
        prompt_session, answers, dictation = build_prompt(
            api,
            carry,
            assembler,
            story=lambda: chat.story_id,
            can_attach=lambda: chat.can_attach,
            shortcuts=SHORTCUTS,
            full_screen=FULL_SCREEN,
            status_line=chat.status_line,
        )

        if launch_facts.hint:
            # The one bold hint, above the resumed story: a story that ends on
            # a question runs straight on into its answers, with nothing
            # between the two.
            print(f"{BOLD}{launch_facts.hint}{RESET}")
            print()
        if chat.story is not None and chat.story.message_count:
            # A resumed story starts mid-scene: name what was resumed and
            # show its last turns, so the scene is on screen before the
            # prompt — and hand them to the ledger, so /undo and /regen can
            # take them back. The blank before the prompt is the prompt's own
            # when it opens on a question's answers (`AnswerMenu.top_row`).
            print(chat.story.landed_line())
            print()
            echoed = last_turns(
                chat.messages(),
                RESUME_TURNS,
                shown=chat.shown_tools,
                is_story_mode=chat.is_story_mode,
                posed=chat.posed,
            )
            print(echoed)
            chat.ledger.note_printed(echoed + "\n")  # printed past the ledger: the flow's tail
            answers.top_row = answers.posed
            if not answers.top_row:
                print()
                chat.ledger.note_printed("\n")  # the rows under the text's end, counted
            chat.restore_tail(RESUME_TURNS)

    # One status callback, two surfaces: the prompt's toolbar while the
    # prompt is up, the pinned bottom row while a reply streams. Each is
    # a no-op when it isn't the live one; `invalidate()` is
    # prompt_toolkit's thread-safe repaint trigger.
    def repaint() -> None:
        chat.status_line.refresh()
        if prompt_session.app.is_running:
            prompt_session.app.invalidate()

    # Typing is activity: every buffer change pushes a pending pass back
    # a full idle window, so it starts on REAL idle, not mid-composition.
    prompt_session.default_buffer.on_text_changed += lambda _buf: app.note_typing()
    app.start_agents(on_status=repaint)

    while not chat.quit and not terminated.is_set():
        # The story as it stands: played on, or deleted, elsewhere since
        # this terminal last drew it — the page served beside it above all.
        # What it printed ends as a submission's output does, the blank
        # before the prompt after it.
        if landing.catch_up(chat):
            answers.top_row = chat.ledger.gap(deferred=answers.posed)
        # How full the next request is, read again before every prompt —
        # so after a turn, a story switch, an undo, a switched model —
        # and drawn on the status row's right until the next one.
        chat.context_fill = _context_fill(chat)
        # The marker carries the cloud, not the hint: the hint goes at
        # the first keystroke, which is exactly when the text is being
        # written to leave the machine.
        is_story_mode = chat.is_story_mode
        if assembler.in_block:
            prefix = PROMPT_CONTINUATION
        elif is_story_mode and not carry.command_paragraph:
            prefix = ""  # PROTOTYPE: the canvas is one text, no prompt marker in it
        elif chat.story.is_on_cloud if chat.story is not None else api.app.get().on_cloud:
            # the story's own, its supervisor's model among its roles
            prefix = CLOUD_PROMPT_PREFIX
        else:
            prefix = PROMPT_PREFIX
        # chat mode's hint; story mode's empty line shows its caret instead
        # (`prompt.caret.Caret`) — "", as None would keep the last prompt's hint
        placeholder = "" if assembler.in_block or is_story_mode else CHAT_PLACEHOLDER
        # the answers to a pending question, as rows over the prefix
        message = functools.partial(answers.message, prefix)
        # PROTOTYPE: in the canvas the prompt stands in the story's own text
        # — its last line drawn again as the prompt's message, the join's
        # space after it — wherever the text is the last thing on screen
        in_text = (
            is_story_mode
            and not assembler.in_block
            and not answers.posed
            and not carry.command_paragraph
            and chat.ledger.can_type_in_text()
        )
        carry.in_text = in_text
        if not in_text and chat.ledger.at_text_end:
            # the reply left the text's row open (`ledger.hold_at_tail`): a
            # prompt under the text ends it, the blank under it as ever
            chat.ledger.below_text()
        # PROTOTYPE: the canvas's keys in every canvas prompt but a block's
        carry.canvas_keys = is_story_mode and not assembler.in_block
        seam = ""
        if in_text:
            tail = chat.ledger.tail
            # none after a full row where rows are broken: the line opens the
            # next one, and a space never does (`tty.wrap`)
            is_row_full = wrap.is_wrapping() and chat.ledger.tail_column >= terminal_width()
            seam = "" if is_row_full or _plain(tail)[-1:].isspace() else " "
            chat.ledger.lift_to_tail()
            message = functools.partial(_in_text_message, tail, seam)
        # PROTOTYPE: a prompt in the text ends leaving what it drew, the caret
        # back where its drawing began (`prompt.build_prompt`), and the ledger
        # writes the text's last line over itself and erases what follows
        # (`resume_tail`): no row is counted after it
        prompt_session.app.erase_when_done = in_text
        if carry.canvas_keys:
            # PROTOTYPE: Ctrl+Enter, the paragraph, told from Enter where it can be
            sys.stdout.write(MODIFY_OTHER_KEYS_ON)
            sys.stdout.flush()
        # a caret held hidden through a screen (`tty.cursor.hold_caret`) is
        # shown by this prompt's first frame, where it belongs
        release_caret(prompt_session.app.output)
        try:
            line = prompt_session.prompt(
                message,
                placeholder=dictation.placeholder(placeholder),
                default=carry.take_text(),
                pre_run=functools.partial(
                    _opening,
                    answers,
                    prompt_session,
                    chat.status_line,
                    command=carry.command_paragraph,
                ),
            )
        except EOFError:
            if in_text:
                # the text back as it stood, the cursor shown after it
                chat.ledger.resume_tail()
                chat.ledger.below_text()
            break
        except KeyboardInterrupt:
            if in_text:
                # PROTOTYPE: the line typed in the text goes; the text and
                # the layout under it stay, for the next prompt to stand in
                chat.ledger.resume_tail()
                chat.ledger.below_text()
                assembler.reset()
                chat.ledger.typed_gone()
                continue
            # ^C clears the line; inside a """ block it also drops the
            # buffer. The aborted prompt line stays on screen as a row
            # the ledger cannot measure, so erasing is off until the
            # next play — except while the story stands on a question,
            # where the abort erased the prompt, answers and all
            # (`prompt._answer_abort`), so the next prompt draws them in
            # place and the ledger has nothing new to count; a block's
            # collected lines above still stand. The prompt's own blank
            # (`top_row`) stays owed after an erased abort — the erase
            # took it too — and is on screen otherwise.
            erased = prompt_session.app.erase_when_done
            prompt_session.app.erase_when_done = False
            if assembler.in_block or not erased:
                chat.ledger.invalidate()
                answers.top_row = False
            assembler.reset()
            carry.end_walk()
            chat.ledger.typed_gone()
            continue
        finally:
            if in_text:
                prompt_session.app.erase_when_done = False
            if carry.canvas_keys:
                sys.stdout.write(MODIFY_OTHER_KEYS_OFF)
                sys.stdout.flush()
        # The prompt drew its blank, if it owed one; whatever follows
        # stands under the line it read.
        answers.top_row = False

        # PROTOTYPE: the command paragraph — opened from the text by `/`, it
        # is a prompt of its own under the text, the slash typed; left by
        # Esc or Backspace, its row goes and the text's prompt comes back,
        # the story typed so far with it
        if carry.to_command:
            carry.to_command = False
            if in_text:
                chat.ledger.resume_tail()
                chat.ledger.below_text()
            else:
                # the prompt erased its own row: nothing to put back
                prompt_session.app.erase_when_done = False
            carry.command_paragraph = True
            # the slash typed, or the command a history walk recalled
            carry.recalled = carry.recall is not None
            carry.text = carry.recall if carry.recall is not None else "/"
            carry.recall = None
            continue
        was_command = carry.command_paragraph
        carry.command_paragraph = False
        if carry.from_command:
            # the prompt erased what it drew (`erase_when_done`): the caret
            # stands where the command paragraph began, under the text
            carry.from_command = False
            prompt_session.app.erase_when_done = False
            if carry.recall is not None:
                # a history walk crossed back into the story's text
                carry.recalled = True
                carry.text, carry.recall = carry.recall, None
                carry.draft = ""
            else:
                carry.text, carry.draft = carry.draft, ""
            continue
        if was_command and carry.draft:
            # the story typed before the command waits at the next prompt
            carry.text, carry.draft = carry.draft, ""

        if carry.take_shortcut():
            # A shortcut key exited the prompt with its command as the
            # result; it is always a command — even mid-"""-block, where
            # feeding it to the assembler would paste "/regen" into the
            # user's text. The shown line is erased (its text returns at
            # the next prompt), so the submission occupies no screen
            # rows; an open block's collected lines above it are
            # composition the ledger cannot see past.
            submission = line
            if submission == STATE_SCREEN and not in_text:
                # The state's box on a screen of its own, the screen its key
                # kept drawn behind it. The prompt stands as it was, its last
                # frame kept off the screen (`keys.make_bindings`): the terminal
                # gives it back when the box closes, and the next prompt, drawn
                # from where it begins, replaces it in the one write its first
                # frame is, so nothing blinks.
                screen_state.show(shadow.held(), chat.api, chat.story_id)
                if carry.left_output is not None:
                    prompt_session.app.renderer.output = carry.left_output
                    carry.left_output = None
                up = f"\x1b[{carry.left_row}A" if carry.left_row else ""
                sys.stdout.write(f"{up}\r")
                sys.stdout.flush()
                continue
            chat.ledger.typed_gone()
            if assembler.in_block:
                chat.ledger.invalidate()
            if in_text:
                # PROTOTYPE: back to the text's end, the layout under it put back
                chat.ledger.resume_tail()
                chat.ledger.below_text()
            else:
                # The rows the aborted prompt read occupies — the prefix plus
                # the in-progress line, wrapping and embedded newlines
                # included — go back up and away.
                shown = measure(_lay_out_prompt(prefix, carry.text), terminal_width())
                sys.stdout.write(f"\x1b[{shown}A\r\x1b[J")
        else:
            if in_text:
                chat.ledger.resume_tail()
            else:
                chat.ledger.typed(_lay_out_prompt(prefix, line))
            # in the canvas the line plays as typed, the breaks at its edges
            # its paragraphs (`backend.story.play.submit_line`); every other line is trimmed
            result = assembler.feed(line, verbatim=is_story_mode)
            if result is None:
                if in_text:
                    chat.ledger.below_text(prefix + line)
                continue  # inside an open """ block — keep collecting lines
            submission = result
            if in_text and is_command(submission):
                # PROTOTYPE: a command shows under the text as a prompt there
                # would have
                chat.ledger.below_text(prefix + submission)
            if not submission.strip() and not is_story_mode:
                # An empty block sends nothing; its rows stay counted so
                # the next submission's erase takes them too (a bare Enter
                # never gets here, `keys.make_bindings`). In the canvas
                # an empty line is the continue: it plays.
                continue

        if submission == STATE_SCREEN:
            # in the story's text the prompt is put back as a shortcut's
            # is, then the state's box opens (`screens.state`)
            screen_state.show(shadow.held(), chat.api, chat.story_id)
            continue

        # the continue: the canvas's empty line, which the stream places
        # where the text ended rather than echoing (`stream.show`)
        carry.end_walk()
        chat.continuing = is_story_mode and not submission.strip()
        chat.replied = False
        chat.status_note = ""  # the last reply's, shown until a line is sent
        try:
            submit(chat, submission)
        except KeyboardInterrupt:
            # ^C during a picker or a wait: return to the prompt cleanly.
            # What it left mid-row is not the ledger's to count.
            print()
            chat.ledger.invalidate()
        finally:
            chat.continuing = False
        # The answers are offered after a reply alone: a command's output
        # stands between the question and where the rows would be.
        answers.offered = chat.replied
        # The systematic blank before the next prompt — the prompt's own
        # to draw when it opens on a question's answers, so the question's
        # block runs on into them.
        answers.top_row = chat.ledger.gap(deferred=answers.posed)
    chat.stop_serving()


def submit(chat: Chat, line: str) -> None:
    """One submitted line, whatever surface it came from: the user is
    active again, so queued background work is dropped; a slash command
    dispatches and anything else plays as story — the typed name
    settled, the turn echoed as the grey block, the reply streamed (a
    Ctrl+R loops regenerate in place).

    A crash is contained here, at the line boundary: the traceback goes
    to the error log, one short line says so, and the app lives on —
    every store write is transactional, so nothing is half-done. The
    error line prints past the screen ledger, so it invalidates it."""
    app = chat.app
    try:
        if dispatch(chat, line):
            return
        # The row pinned from the line's sending: the prompt's toolbar went
        # with it, and the stream's own pin comes only once the reply runs.
        with chat.status_line.pinned():
            # The terminal's own affordance, resolved on its side: an `@path`
            # naming a picture leaves the line and rides the turn as bytes.
            # Whether the model can see is the backend's to refuse.
            line, files = pictures.extract_pictures(line)
            to_drop = stream.question_to_drop(chat)
            try:
                # A first line makes the story it lands in, and one refused
                # leaves none behind (`Chat.writing`).
                with stream.waiting(), chat.writing() as story_id:
                    events = chat.api.stories.messages.create(
                        story_id, line=line, files=files, expected_head=chat.head
                    )
            except Refused as e:
                # Checked before it plays: invalid syntax leaves the story
                # untouched rather than half-playing a line nobody can read.
                chat.ledger.invalidate()
                chat.refuse(e)
                return
            # in story mode the question this line answers leaves the text
            # before the stream takes the terminal
            stream.drop_question(chat, to_drop)
            while stream.show(chat, events):
                # the take stopped for a fresh one is recorded as its stream
                # closes, unseen here: the fresh one goes from the head as it stands
                story_id = chat.ensure_story()
                standing = chat.api.stories.get(story_id).head
                with stream.waiting():
                    events = chat.api.stories.regens.create(story_id, expected_head=standing)
            chat.mark_drawn()
    except KeyboardInterrupt:
        raise  # ^C is the user speaking, not a crash — the loop handles it
    except Exception as e:
        chat.ledger.invalidate()
        path = app.record_crash(f"command {line.split(' ', 1)[0]!r}", e)
        where = f" — recorded in {path}" if path else ""
        chat.say(error_line(f"Command failed ({type(e).__name__}){where}"))


def _context_fill(chat: Chat) -> str:
    """How full the story's next request is, for the status row's right;
    "" with no story, or while the model's window is not known."""
    if chat.story_id is None:
        return ""
    try:
        return chat.api.stories.context.fill.get(chat.story_id).text()
    except NotFound:
        return ""


def _lay_out_prompt(prefix: str, text: str) -> str:
    """What a prompt left on screen, for its rows to be counted: `text`
    after its marker, laid out as the prompt lays it out (`prompt.wrap`),
    and at the end of each line the blank the caret stands on past it,
    which after a full row is a row of its own."""
    width = terminal_width()
    first, *others = text.split("\n")
    rows = [prefix + wrap.wrap_words(first, width, len(prefix))]
    rows += [wrap.wrap_words(line, width) for line in others]
    return "".join(f"{row} \n" for row in rows)


def _in_text_message(tail: str, seam: str) -> StyleAndTextTuples:
    """PROTOTYPE: the prompt's message in the story's text — its last line
    as printed, escapes and all, and the join's space after it."""
    return [*to_formatted_text(ANSI(tail)), ("", seam)]


_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _plain(text: str) -> str:
    return _ESCAPE.sub("", text)


def _opening(
    answers: AnswerMenu,
    prompt_session: PromptSession[str],
    status_line: StatusLine,
    *,
    command: bool,
) -> None:
    """As each prompt opens: the status row taken over from the reply or
    the command that held it, before the prompt draws; the question's
    answers read; and the command paragraph's menu shown at once, its
    slash typed (PROTOTYPE)."""
    status_line.hand_over()
    answers.open()
    if command:
        prompt_session.default_buffer.start_completion(select_first=False)

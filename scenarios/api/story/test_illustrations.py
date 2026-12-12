"""A story's illustrations through the interface: the illustrator asked
for a picture of a message, its work read while it writes and draws —
its step and its picture so far — and stopped; whether the story can
draw at all, whether it can be illustrated now and why not; and an
illustration riding its message, read, drawn again with its prompt
edited, selected and deleted.
"""

from pathlib import Path

import pytest

from otaku.backend.api import Conflict, Invalid, ModelRef, ModelRole, NotFound
from otaku.providers import DrawingAspect
from scenarios.api.story.test_agents import (
    PATIENCE,
    illustrated,
    illustrating,
    wait_for_picture,
    wait_until,
)
from scenarios.support import server as scripted
from scenarios.support.drawing import PREVIEW, STEPS, WORKFLOW, DrawingServer
from scenarios.support.harness import App, launch, set_config_provider, set_drawing_provider


class TestIllustrator:
    def test_asked_for_a_reply_it_runs_then_its_picture_rides_the_message(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            asked = app.api.stories.illustrator.create(story, message_id=reply.id)
            assert asked.notice == "The illustrator is picturing message 2…"
            assert (asked.value.message_id, asked.value.status) == (reply.id, "running")
            wait_for_picture(app, reply.id)
            wait_until(lambda: app.api.stories.illustrator.get(story).status == "done")
            assert app.api.stories.illustrator.get(story).report == "The picture is drawn."
            (shown,) = app.api.stories.messages.get(story, reply.id).illustrations
            assert (shown.caption, shown.prompt) == ("The stairs", "PICTURE Mara on the stairs.")
            assert shown.selected and shown.message_id == reply.id
        finally:
            app.close()

    def test_while_it_draws_its_step_and_its_picture_so_far_are_read(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            drawing.pause.set()
            app.api.stories.illustrator.create(story, message_id=reply.id)
            wait_until(lambda: app.api.stories.illustrator.get(story).can_preview)
            work = app.api.stories.illustrator.get(story)
            assert (work.status, work.is_drawing, work.step, work.total) == (
                "running",
                True,
                1,
                STEPS,
            )
            preview = app.api.stories.illustrator.preview.get(story)
            assert (preview.data, preview.media_type) == (PREVIEW, "image/jpeg")
            drawing.resume()
            wait_for_picture(app, reply.id)
        finally:
            app.close()

    def test_stopped_nothing_is_kept_and_nothing_at_work_is_refused(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            with pytest.raises(NotFound):
                app.api.stories.illustrator.get(story)  # never asked this launch
            drawing.hold.set()
            app.api.stories.illustrator.create(story, message_id=reply.id)
            assert drawing.queued.wait(PATIENCE)
            assert app.api.stories.illustrator.delete(story).notice == "The illustrator is stopped."
            wait_until(lambda: app.api.stories.illustrator.get(story).status == "cancelled")
            drawing.release()
            assert app.api.stories.messages.get(story, reply.id).illustrations == ()
            with pytest.raises(Conflict, match="not at work"):
                app.api.stories.illustrator.delete(story)
        finally:
            app.close()

    def test_a_message_off_the_chain_is_not_found(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            with pytest.raises(NotFound):
                app.api.stories.illustrator.create(story, message_id=9999)
        finally:
            app.close()

    def test_a_story_whose_illustrator_is_off_cannot_be_illustrated(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            assert app.api.stories.get(story).can_illustrate
            app.api.stories.settings.update(story, "illustrator", enabled=False)
            assert not app.api.stories.get(story).can_illustrate
            with pytest.raises(Conflict, match="The illustrator is off for this story"):
                app.api.stories.illustrator.create(story, message_id=app.messages[-1].id)
        finally:
            app.close()

    def test_only_a_reply_at_the_head_can_be_illustrated(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            told = app.api.stories.get(story)
            assert (told.can_draw, told.can_illustrate, told.illustrate_issue) == (True, True, "")
            app.play("/chapter The Tower")
            told = app.api.stories.get(story)
            # able to draw — a /draw line still can — it says why it waits:
            # the head is no reply
            assert told.can_draw and not told.can_illustrate and told.illustrate_issue
        finally:
            app.close()

    def test_a_story_whose_illustrator_is_off_can_draw_nothing_and_says_so(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            app.play("I climb the stairs.")
            app.api.stories.settings.update(story, "illustrator", enabled=False)
            told = app.api.stories.get(story)
            assert not (told.can_draw or told.can_illustrate)
            # the switch is said first, a reply at the head or not
            assert told.illustrate_issue
            app.play("/chapter The Tower")
            assert app.api.stories.get(story).illustrate_issue == told.illustrate_issue
        finally:
            app.close()

    def test_without_a_model_in_use_it_draws_but_cannot_picture_the_scene(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        root = tmp_path / "state"
        set_config_provider(root, server, name="llamacpp")
        set_drawing_provider(root, drawing.url)
        app = launch(root, server, spec=None)
        try:
            app.api.app.update(models={ModelRole.ILLUSTRATION: ModelRef("comfyui", WORKFLOW)})
            told = app.api.stories.get(app.ensure_story())
            # a /draw line asks no model: it can draw, and says why the scene waits
            assert told.can_draw and not told.can_illustrate and told.illustrate_issue
        finally:
            app.close()

    def test_its_work_and_its_picture_say_the_shape_it_is_drawn_in(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story = illustrating(app)
            square = {"aspect": DrawingAspect.SQUARE}
            app.api.stories.settings.update(story, "illustrator", values=square)
            app.play("I climb the stairs.")
            reply = app.messages[-1]
            asked = app.api.stories.illustrator.create(story, message_id=reply.id)
            assert asked.value.aspect is DrawingAspect.SQUARE
            wait_for_picture(app, reply.id)
            (shown,) = app.api.stories.messages.get(story, reply.id).illustrations
            assert shown.aspect is DrawingAspect.SQUARE
        finally:
            app.close()


class TestIllustrations:
    def test_drawn_again_with_its_prompt_edited_it_lands_beside_selected(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story, reply, first = pictured(app)
            asked = app.api.stories.illustrations.redraws.create(
                story, first.id, prompt="Mara at night."
            )
            assert asked.notice == "The illustrator is drawing the picture again…"
            again = wait_for_picture(app, reply, other_than=first.id)
            assert app.api.stories.illustrations.get(story, again.id).prompt == "Mara at night."
            shown = app.api.stories.messages.get(story, reply).illustrations
            assert [(each.id, each.selected) for each in shown] == [
                (first.id, False),
                (again.id, True),
            ]
        finally:
            app.close()

    def test_one_is_selected_and_none_is_deselected_alone(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story, reply, first = pictured(app)
            app.api.stories.illustrations.redraws.create(story, first.id)
            wait_for_picture(app, reply, other_than=first.id)
            chosen = app.api.stories.illustrations.update(story, first.id, selected=True)
            assert chosen.value.selected and chosen.notice == "The picture is shown."
            with pytest.raises(Invalid):
                app.api.stories.illustrations.update(story, first.id, selected=False)
        finally:
            app.close()

    def test_deleted_the_other_is_shown_in_its_place(
        self, server: scripted.ModelServer, drawing: DrawingServer, tmp_path: Path
    ) -> None:
        app = illustrated(server, drawing, tmp_path)
        try:
            story, reply, first = pictured(app)
            app.api.stories.illustrations.redraws.create(story, first.id)
            again = wait_for_picture(app, reply, other_than=first.id)
            deleted = app.api.stories.illustrations.delete(story, again.id)
            assert deleted.notice == "The picture is deleted."
            (left,) = app.api.stories.messages.get(story, reply).illustrations
            assert (left.id, left.selected) == (first.id, True)
            with pytest.raises(NotFound):
                app.api.stories.illustrations.get(story, again.id)
        finally:
            app.close()


def pictured(app: App) -> tuple[int, int, object]:
    """A story with a reply pictured once: its id, the reply's, and the
    picture."""
    story = illustrating(app)
    app.play("I climb the stairs.")
    reply = app.messages[-1].id
    app.api.stories.illustrator.create(story, message_id=reply)
    return story, reply, wait_for_picture(app, reply)

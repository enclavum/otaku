"""All characters: the library's cards — made by hand, from a card file or
a bare picture, or from a story's character; read, listed, corrected,
given pictures, written from them by the model in use, given a portrait
drawn from their text, exported as a card file, merged and deleted — and
the stories' characters no card claims.

A card is the library's own: a story's character links to one and holds a
copy of its fields, so nothing here changes what a story sends. The
fixtures are SillyTavern's own bundled Seraphina (a real PNG card, its
picture inside) and a minimal JSON one, Echo.
"""

import io
import json
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from otaku.backend.api import Conflict, Invalid, NotFound, Refused, Unavailable
from otaku.backend.formats.cards import pack_charx, read_assets, read_card
from otaku.backend.library.cards.schemas import RawFile
from otaku.backend.library.cards.services import NEW_CARD_NAME
from otaku.store.pictures import CardPictureKind
from otaku.store.schema import Message
from scenarios.support import server as scripted
from scenarios.support.drawing import WORKFLOW, DrawingServer, inputs_of, texts_of
from scenarios.support.harness import App, launch, set_config_provider, set_drawing_provider
from scenarios.support.server import ModelServer
from scenarios.support.site import Site, serving

FIXTURES = Path(__file__).parents[2] / "fixtures"
SERAPHINA = FIXTURES / "seraphina.png"
ECHO = FIXTURES / "spec_v2_minimal.json"
CAT = FIXTURES / "cat.jpg"
# What the scripted model writes a card from pictures as: a tagline over
# two lines, which the card keeps to one.
CARD = {
    "name": "Whiskers",
    "tagline": "A cat\nof few words",
    "description": "A grey cat.",
    "personality": "Aloof.",
    "scenario": "On a sill.",
    "greeting": "Mrrp.",
}
# The card typed by hand, its tagline one line: what a portrait is drawn from.
TYPED = {**CARD, "tagline": "A cat of few words"}


class TestCards:
    def test_a_card_made_by_hand_reads_back_whole(self, app: App) -> None:
        made = app.api.cards.create(
            name="Mira",
            aliases=("the thief", " ", "Mira", "the thief"),
            tagline="Steals what was never hers",
            description="A thief of maps.",
            examples=("Mira: hi", "Mira: bye"),
        )
        card = app.api.cards.get(made.value.id)
        assert (card.name, card.tagline, card.description) == (
            "Mira",
            "Steals what was never hers",
            "A thief of maps.",
        )
        # trimmed, the empty and the name itself left out, each once
        assert card.aliases == ("the thief",)
        assert card.examples == ("Mira: hi", "Mira: bye")
        assert (card.file_name, card.pictures, card.stories) == ("", (), ())
        (row,) = app.api.cards.list()
        assert (row.id, row.story_count, row.pictures) == (card.id, 0, ())

    def test_a_card_made_with_nothing_takes_the_name_kept_for_one(self, app: App) -> None:
        # the page makes one so, and opens it on its name to be typed over
        assert app.api.cards.create().value.name == NEW_CARD_NAME

    def test_a_name_is_needed_and_a_tagline_is_one_line(self, app: App) -> None:
        with pytest.raises(Refused):
            app.api.cards.create(name="  ")
        with pytest.raises(Refused):
            app.api.cards.create(name="Mira", tagline="one\ntwo")
        assert app.api.cards.list() == []

    def test_a_reminders_depth_is_a_whole_number_from_one(self, app: App) -> None:
        with pytest.raises(Refused):
            app.api.cards.create(name="Mira", reminder_depth=0)
        card = app.api.cards.create(name="Mira", reminder="r").value
        assert card.reminder_depth == 2
        with pytest.raises(Refused):
            app.api.cards.update(card.id, reminder_depth=0)
        assert app.api.cards.get(card.id).reminder_depth == 2

    def test_the_list_is_the_readers_order_and_answers_a_query(self, app: App) -> None:
        # a card made goes last
        app.api.cards.create(name="zed")
        app.api.cards.create(name="Alma", aliases=("the river",))
        app.api.cards.create(name="Bo", tagline="keeps the river clean")
        assert [card.name for card in app.api.cards.list()] == ["zed", "Alma", "Bo"]
        # a name, an alias or the tagline, cased as the reader likes
        assert [card.name for card in app.api.cards.list(query="RIVER")] == ["Alma", "Bo"]

    def test_a_correction_replaces_the_parts_given_and_leaves_the_rest(self, app: App) -> None:
        card = app.api.cards.create(
            name="Mira", aliases=("the thief",), description="old", scenario="a city"
        ).value
        changed = app.api.cards.update(card.id, description="new", tagline="a thief").value
        assert (changed.description, changed.tagline, changed.scenario) == (
            "new",
            "a thief",
            "a city",
        )
        # renamed to an alias: the alias goes, the name never stands twice
        renamed = app.api.cards.update(card.id, name="the thief").value
        assert (renamed.name, renamed.aliases) == ("the thief", ())
        with pytest.raises(Refused):
            app.api.cards.update(card.id)  # nothing to change
        with pytest.raises(Refused):
            app.api.cards.update(card.id, name=" ")

    def test_a_card_deleted_leaves_its_story_characters_unlinked(self, app: App) -> None:
        story = app.ensure_story()
        character = app.store.characters.add(story, "Mira")
        card = app.api.cards.create(name="Mira").value
        app.api.stories.characters.update(story, character, card_id=card.id)
        app.api.cards.delete(card.id)
        assert app.api.cards.list() == []
        (kept,) = app.store.characters.list(story)
        assert (kept.name, kept.card_id) == ("Mira", None)
        with pytest.raises(Refused):
            app.api.cards.get(card.id)


class TestOrder:
    """The reader's own order of the library: a card made goes last, and a
    card moves just before another, or last."""

    def test_a_card_goes_just_before_another_or_last(self, app: App) -> None:
        a, _, c = (app.api.cards.create(name=name).value.id for name in ("A", "B", "C"))
        app.api.cards.update(c, before=a)
        assert _names(app) == ["C", "A", "B"]
        app.api.cards.update(c, before=None)
        assert _names(app) == ["A", "B", "C"]
        app.api.cards.update(a, before=c)
        assert _names(app) == ["B", "A", "C"]

    def test_a_move_that_cannot_be_made_takes_the_correction_with_it(self, app: App) -> None:
        a = app.api.cards.create(name="A").value.id
        with pytest.raises(Refused):
            app.api.cards.update(a, tagline="first", before=a)  # before itself
        with pytest.raises(Refused):
            app.api.cards.update(a, tagline="first", before=999)  # no such card
        assert app.api.cards.get(a).tagline == ""

    def test_a_correction_and_a_move_land_together(self, app: App) -> None:
        a, b = (app.api.cards.create(name=name).value.id for name in ("A", "B"))
        app.api.cards.update(b, tagline="first", before=a)
        assert (_names(app), app.api.cards.get(b).tagline) == (["B", "A"], "first")

    def test_nothing_to_change_is_refused(self, app: App) -> None:
        a = app.api.cards.create(name="A").value.id
        with pytest.raises(Refused):
            app.api.cards.update(a)


class TestCardFiles:
    def test_a_png_card_becomes_a_card_with_its_portrait(self, app: App) -> None:
        imported = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="seraphina.png")
        assert imported.value.made
        card = imported.value.card
        assert (card.name, card.file_name) == ("Seraphina", "seraphina.png")
        assert card.description  # the card's own fields, macros as written
        (portrait,) = card.pictures
        assert portrait.file.startswith(f"crd-{card.id:04d}-")
        assert app.store.files.get_picture(portrait.file) is not None
        # what was the card file's text is not in the picture kept
        data, _ = app.store.files.get_picture(portrait.file)
        assert b"chara" not in data

    def test_the_same_file_again_makes_nothing(self, app: App) -> None:
        first = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="seraphina.png")
        again = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="sera-copy.png")
        assert not again.value.made
        assert again.value.card.id == first.value.card.id
        assert len(app.api.cards.list()) == 1

    def test_the_check_names_the_card_a_file_is_and_those_of_its_name(self, app: App) -> None:
        before = app.api.cards.create(
            data=SERAPHINA.read_bytes(), file_name="seraphina.png", validate_only=True
        )
        assert (before.name, before.has_picture, before.same_card, before.similar_cards) == (
            "Seraphina",
            True,
            None,
            (),
        )
        assert app.api.cards.list() == []  # vetted, nothing stored
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        after = app.api.cards.create(
            data=SERAPHINA.read_bytes(), file_name="s.png", validate_only=True
        )
        assert after.same_card is not None and after.same_card.id == card.id
        # another file under the same name: offered, never taken unasked
        other = app.api.cards.create(
            data=ECHO.read_bytes(), file_name="echo.json", name="Seraphina", validate_only=True
        )
        assert other.same_card is None
        assert [row.id for row in other.similar_cards] == [card.id]

    def test_reuse_says_which_card_a_file_is(self, app: App) -> None:
        card = app.api.cards.create(name="Echo").value
        kept = app.api.cards.create(data=ECHO.read_bytes(), file_name="echo.json", reuse=card.id)
        assert not kept.value.made and kept.value.card.id == card.id
        assert len(app.api.cards.list()) == 1
        # the file is that card from now on
        check = app.api.cards.create(
            data=ECHO.read_bytes(), file_name="echo.json", validate_only=True
        )
        assert check.same_card is not None and check.same_card.id == card.id

    def test_a_json_card_has_no_picture(self, app: App) -> None:
        card = app.api.cards.create(data=ECHO.read_bytes(), file_name="echo.json").value.card
        assert (card.name, card.pictures) == ("Echo", ())

    def test_a_file_that_is_no_card_is_refused(self, app: App) -> None:
        with pytest.raises(Refused):
            app.api.cards.create(data=b"not a card", file_name="x.json")
        assert app.api.cards.list() == []

    def test_a_bare_picture_becomes_a_blank_card_its_portrait(self, app: App) -> None:
        check = app.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg", validate_only=True)
        assert (check.name, check.has_picture, check.same_card, check.similar_cards) == (
            NEW_CARD_NAME,
            True,
            None,
            (),
        )
        assert app.api.cards.list() == []  # vetted, nothing stored
        made = app.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value
        assert made.made
        assert (made.card.name, made.card.description, len(made.card.pictures)) == (
            NEW_CARD_NAME,
            "",
            1,
        )

    def test_a_png_without_a_card_is_a_bare_picture_too(self, app: App) -> None:
        made = app.api.cards.create(data=_plain_png(), file_name="plain.png").value
        assert (made.card.name, len(made.card.pictures)) == (NEW_CARD_NAME, 1)

    def test_a_json_card_after_a_byte_order_mark_is_still_a_card(self, app: App) -> None:
        data = b"\xef\xbb\xbf" + ECHO.read_bytes()
        card = app.api.cards.create(data=data, file_name="echo.json").value.card
        assert (card.name, card.pictures) == ("Echo", ())

    def test_a_bare_picture_imported_again_is_the_card_it_made(self, app: App) -> None:
        first = app.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg", name=NEW_CARD_NAME)
        check = app.api.cards.create(
            data=CAT.read_bytes(), file_name="again.jpg", validate_only=True
        )
        assert check.same_card is not None and check.same_card.id == first.value.card.id
        again = app.api.cards.create(data=CAT.read_bytes(), file_name="again.jpg", name="Tom").value
        assert (again.made, again.card.id, again.card.name) == (
            False,
            first.value.card.id,
            NEW_CARD_NAME,
        )

    def test_a_file_whose_picture_a_card_holds_is_offered_beside_it(self, app: App) -> None:
        mira = app.api.cards.create(name="Mira").value
        app.api.cards.pictures.create(mira.id, file=RawFile(SERAPHINA.read_bytes(), "s.png"))
        check = app.api.cards.create(
            data=SERAPHINA.read_bytes(), file_name="s.png", validate_only=True
        )
        assert check.same_card is None
        assert [row.id for row in check.similar_cards] == [mira.id]
        assert check.similar_note  # what the import says of them

    def test_a_file_like_no_card_says_nothing_of_any(self, app: App) -> None:
        check = app.api.cards.create(
            data=ECHO.read_bytes(), file_name="echo.json", validate_only=True
        )
        assert (check.similar_cards, check.similar_note) == ((), "")

    def test_a_check_shows_the_files_picture_small(self, app: App) -> None:
        png = app.api.cards.create(
            data=SERAPHINA.read_bytes(), file_name="s.png", validate_only=True
        )
        assert png.thumbnail is not None and png.thumbnail.startswith(b"\xff\xd8")  # a JPEG
        json_card = app.api.cards.create(
            data=ECHO.read_bytes(), file_name="echo.json", validate_only=True
        )
        assert json_card.thumbnail is None

    def test_a_file_is_made_under_the_name_its_import_carries(self, app: App) -> None:
        check = app.api.cards.create(
            data=ECHO.read_bytes(), file_name="echo.json", name="Echo Two", validate_only=True
        )
        assert check.name == "Echo Two"
        with pytest.raises(Refused):
            app.api.cards.create(data=ECHO.read_bytes(), file_name="echo.json", name="  ")
        assert app.api.cards.list() == []
        made = app.api.cards.create(data=ECHO.read_bytes(), file_name="echo.json", name="Echo Two")
        assert made.value.card.name == "Echo Two"

    def test_a_card_made_takes_the_tagline_sent_and_one_held_keeps_its_own(self, app: App) -> None:
        body = {"data": ECHO.read_bytes(), "file_name": "echo.json", "name": "Echo"}
        made = app.api.cards.create(**body, tagline="A voice in the hills.").value.card
        assert made.tagline == "A voice in the hills."
        app.api.cards.update(made.id, tagline="Mine.")
        again = app.api.cards.create(**body, tagline="Another.").value
        assert (again.made, again.card.tagline) == (False, "Mine.")

    def test_a_charx_card_brings_its_main_icon_as_its_portrait(self, app: App) -> None:
        packed = pack_charx(ECHO.read_bytes(), CAT.read_bytes())
        card = app.api.cards.create(data=packed, file_name="echo.charx", name="Echo").value.card
        assert (card.name, len(card.pictures)) == ("Echo", 1)

    def test_a_card_file_is_kept_as_it_came_and_never_served_as_a_picture(self, app: App) -> None:
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        assert card.original_format == "png"
        kept = app.store.cards.get(card.id).original_file
        assert kept is not None
        assert app.store.files.get_file(kept) == SERAPHINA.read_bytes()
        with pytest.raises(NotFound):
            app.api.pictures.get(kept)

    def test_a_charx_card_keeps_each_picture_with_its_kind_and_name(self, app: App) -> None:
        card = app.api.cards.create(data=_charx(), file_name="ann.charx", name="Ann").value.card
        # what a card shows is its portraits; the rest are kept beside them
        assert [picture.kind for picture in card.pictures] == [CardPictureKind.PORTRAIT]
        stored = app.store.cards.get(card.id).pictures
        assert [(picture.kind, picture.name) for picture in stored] == [
            (CardPictureKind.PORTRAIT, ""),
            (CardPictureKind.EXPRESSION, "joy"),
            (CardPictureKind.BACKGROUND, "inn"),
        ]

    def test_a_card_deleted_takes_the_file_it_came_as_with_it(self, app: App) -> None:
        card = app.api.cards.create(data=_charx(), file_name="ann.charx", name="Ann").value.card
        kept = app.store.cards.get(card.id).original_file
        app.api.cards.delete(card.id)
        assert kept is not None and app.store.files.get_file(kept) is None

    def test_a_card_with_no_text_yet_says_so_until_written(self, app: App) -> None:
        bare = app.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg", name=NEW_CARD_NAME)
        card = bare.value.card
        assert card.is_blank and app.api.cards.list()[0].is_blank
        written = app.api.cards.update(card.id, description="A grey cat.").value
        assert not written.is_blank and not app.api.cards.list()[0].is_blank


class TestExport:
    def test_a_card_is_its_file_of_its_kind_unless_another_is_asked(self, app: App) -> None:
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        assert card.default_export_format == "png"
        assert card.available_export_formats == ("png", "json", "charx", "original")
        exported = app.api.cards.export.get(card.id, format="png")
        assert (exported.name, exported.media_type) == ("Seraphina.png", "image/png")
        # nothing changed: the file as it came
        assert exported.data == SERAPHINA.read_bytes()
        assert app.api.cards.export.get(card.id, format="original").data == exported.data

    def test_a_cards_edits_and_tagline_ride_its_file(self, app: App) -> None:
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        app.api.cards.update(card.id, description="A guardian, edited.", tagline="Keeps the glade.")
        for kind in ("png", "json", "charx"):
            data = app.api.cards.export.get(card.id, format=kind).data
            assert read_card(data)[0].description == "A guardian, edited.", kind
        text = json.loads(app.api.cards.export.get(card.id, format="json").data)
        assert text["data"]["extensions"]["otaku"]["tagline"] == "Keeps the glade."
        # the file it came as stays as it came
        assert app.api.cards.export.get(card.id, format="original").data == SERAPHINA.read_bytes()

    def test_a_charx_carries_every_picture_of_the_card_with_its_kind(self, app: App) -> None:
        card = app.api.cards.create(data=_charx(), file_name="ann.charx", name="Ann").value.card
        assert card.default_export_format == "charx"
        app.api.cards.update(card.id, personality="Stern.")
        data = app.api.cards.export.get(card.id, format="charx").data
        assert read_card(data)[0].personality == "Stern."
        assert [(asset.type, asset.name) for asset in read_assets(data)] == [
            ("emotion", "joy"),
            ("background", "inn"),
        ]

    def test_a_card_made_by_hand_is_json_or_charx(self, app: App) -> None:
        card = app.api.cards.create(name="Mira", description="A thief.").value
        assert (card.default_export_format, card.available_export_formats) == (
            "json",
            ("json", "charx"),
        )
        assert read_card(app.api.cards.export.get(card.id, format="json").data)[0].name == "Mira"
        with pytest.raises(Conflict):  # no picture to carry
            app.api.cards.export.get(card.id, format="png")
        with pytest.raises(Conflict):  # no file it came as
            app.api.cards.export.get(card.id, format="original")

    def test_a_format_that_is_none_of_them_is_refused(self, app: App) -> None:
        card = app.api.cards.create(name="Mira").value
        with pytest.raises(Invalid):
            app.api.cards.export.get(card.id, format="docx")


class TestPictures:
    def test_pictures_are_added_ordered_and_removed(self, app: App) -> None:
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        (portrait,) = card.pictures
        added = app.api.cards.pictures.create(card.id, file=RawFile(CAT.read_bytes(), "cat.jpg"))
        cat = added.value.pictures[1]  # after the others
        assert added.value.pictures[0] == portrait
        ordered = app.api.cards.update(card.id, pictures=(cat.file, portrait.file)).value
        assert [p.file for p in ordered.pictures] == [cat.file, portrait.file]
        # one removed by its name, and the folder lets it go
        kept = app.api.cards.pictures.delete(card.id, portrait.file).value
        assert kept.pictures == (cat,)
        assert app.store.files.get_picture(portrait.file) is None

    def test_an_order_names_every_picture_once(self, app: App) -> None:
        card = app.api.cards.create(data=SERAPHINA.read_bytes(), file_name="s.png").value.card
        (portrait,) = card.pictures
        cat = app.api.cards.pictures.create(
            card.id, file=RawFile(CAT.read_bytes(), "cat.jpg")
        ).value.pictures[1]
        for order in ((cat.file,), (cat.file, cat.file), (cat.file, portrait.file, cat.file)):
            with pytest.raises(Refused):
                app.api.cards.update(card.id, pictures=order)
        assert app.api.cards.get(card.id).pictures == (portrait, cat)
        assert app.store.files.get_picture(portrait.file) is not None

    def test_a_picture_the_card_lacks_cannot_be_removed(self, app: App) -> None:
        card = app.api.cards.create(name="Mira").value
        with pytest.raises(Refused):
            app.api.cards.pictures.delete(card.id, "crd-0001-20260101-deadbeef.jpg")

    def test_a_picture_not_the_cards_is_refused(self, app: App) -> None:
        card = app.api.cards.create(name="Mira").value
        with pytest.raises(Refused):
            app.api.cards.update(card.id, pictures=("crd-0001-20260101-deadbeef.jpg",))

    def test_the_same_picture_twice_is_refused(self, app: App) -> None:
        card = app.api.cards.create(name="Mira").value
        app.api.cards.pictures.create(card.id, file=RawFile(CAT.read_bytes(), "cat.jpg"))
        with pytest.raises(Refused):
            app.api.cards.pictures.create(card.id, file=RawFile(CAT.read_bytes(), "cat.jpg"))
        assert len(app.api.cards.get(card.id).pictures) == 1


class TestGeneration:
    """A card written from its pictures by the model in use: every picture
    rides the request; the tagline, description, personality, scenario
    and greeting are replaced, the name only while it is the
    placeholder; a card with no picture, a model that cannot see and an
    answer that is no card are refused, nothing written; a run is given
    up by its cancel."""

    @pytest.fixture
    def seeing(self, tmp_path) -> Iterator[App]:
        """The app over a llama.cpp whose model sees pictures, answering a
        request that carries any with a card."""
        server = ModelServer()
        server.window = 8192
        server.props = {"modalities": {"vision": True, "audio": False}}
        server.script = _card_answer
        set_config_provider(tmp_path / "state", server, name="llamacpp")
        app = launch(tmp_path / "state", server, spec="llamacpp/test-model")
        try:
            yield app
        finally:
            app.close()
            server.close()

    def test_every_picture_rides_and_the_card_is_written(self, seeing: App) -> None:
        card = seeing.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
        seeing.api.cards.pictures.create(card.id, file=RawFile(_plain_png(), "plain.png"))
        written = seeing.api.cards.generation.create(card.id).value
        assert _images(seeing.server.requests[-1]) == 2
        assert (
            written.name,
            written.tagline,
            written.description,
            written.personality,
            written.scenario,
            written.greeting,
        ) == ("Whiskers", "A cat of few words", "A grey cat.", "Aloof.", "On a sill.", "Mrrp.")
        assert seeing.api.cards.get(card.id).description == "A grey cat."
        assert [total.purpose for total in seeing.store.usage.get_totals()] == ["card"]

    def test_a_name_the_reader_gave_stands_and_the_model_is_told_it(self, seeing: App) -> None:
        card = seeing.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
        seeing.api.cards.update(card.id, name="Tom")
        written = seeing.api.cards.generation.create(card.id).value
        assert (written.name, written.description) == ("Tom", "A grey cat.")
        assert "Tom" in scripted.content_text(seeing.server.requests[-1]["messages"][-1])

    def test_the_card_is_written_in_the_language_asked(self, seeing: App) -> None:
        card = seeing.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
        seeing.api.cards.generation.create(card.id, language="German")
        assert "German" in _said(seeing.server.requests[-1])
        seeing.api.cards.generation.create(card.id)
        assert "English" in _said(seeing.server.requests[-1])

    def test_a_language_that_is_no_short_line_is_refused_and_nothing_asked(
        self, seeing: App
    ) -> None:
        card = seeing.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
        asked = len(seeing.server.requests)
        for language in ("", "two\nlines", "x" * 41):
            with pytest.raises(Refused):
                seeing.api.cards.generation.create(card.id, language=language)
        assert len(seeing.server.requests) == asked

    def test_a_card_with_no_picture_is_refused_and_nothing_asked(self, seeing: App) -> None:
        card = seeing.api.cards.create(name="Nobody").value
        asked = len(seeing.server.requests)
        with pytest.raises(Refused):
            seeing.api.cards.generation.create(card.id)
        assert len(seeing.server.requests) == asked

    def test_a_model_that_cannot_see_is_refused(self, app: App) -> None:
        # The generic provider says nothing of what its model sees.
        card = app.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
        with pytest.raises(Refused):
            app.api.cards.generation.create(card.id)
        assert app.api.cards.get(card.id).name == NEW_CARD_NAME

    def test_an_answer_that_is_no_card_is_refused_and_writes_nothing(self, seeing: App) -> None:
        seeing.server.script = lambda body: (
            "No card here." if _images(body) else scripted.default_script(body)
        )
        card = seeing.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
        with pytest.raises(Refused):
            seeing.api.cards.generation.create(card.id)
        assert seeing.api.cards.get(card.id).name == NEW_CARD_NAME

    def test_a_run_is_one_at_a_time_and_its_cancel_writes_nothing(self, seeing: App) -> None:
        card = seeing.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
        with pytest.raises(Refused):
            seeing.api.cards.generation.delete(card.id)  # none running
        seeing.server.chunk_delay = 0.3
        outcome: dict[str, Any] = {}

        def run() -> None:
            try:
                outcome["written"] = seeing.api.cards.generation.create(card.id)
            except Refused as e:
                outcome["refused"] = e

        running = threading.Thread(target=run)
        running.start()
        try:
            time.sleep(0.5)  # into the answer
            with pytest.raises(Refused):
                seeing.api.cards.generation.create(card.id)  # one at a time
            seeing.api.cards.generation.delete(card.id)
        finally:
            running.join(timeout=30)
        assert "refused" in outcome
        assert seeing.api.cards.get(card.id).name == NEW_CARD_NAME


# The scripted ComfyUI's Klein, as a portrait is asked to draw with it.
KLEIN = f"comfyui/{WORKFLOW}"


class TestPortrait:
    """A portrait drawn from a card's text: the model in use asked how the
    character looks, from its name, tagline, description and personality —
    never its scenario or its greeting — then the drawing model named asked
    to draw it upright; the picture added after the card's portraits. One
    at a time, given up by its cancel, nothing added; a card with none of
    that text, a spec that names no model and a provider that draws nothing
    refused, and a workflow ComfyUI has not saved failing, nothing added."""

    @pytest.fixture
    def drawn(self, server: ModelServer, drawing: DrawingServer, tmp_path: Path) -> Iterator[App]:
        """The app on the scripted server, drawing by the scripted ComfyUI."""
        root = tmp_path / "state"
        set_config_provider(root, server, name="llamacpp")
        set_drawing_provider(root, drawing.url)
        app = launch(root, server, spec="llamacpp/test-model")
        try:
            yield app
        finally:
            app.close()

    def test_its_look_is_asked_from_the_cards_text_then_drawn_upright(
        self, drawn: App, drawing: DrawingServer
    ) -> None:
        card = drawn.api.cards.create(**TYPED).value
        answer = drawn.api.cards.portrait.create(card.id, drawing_model=KLEIN)
        assert answer.notice == "Portrait drawn."
        asked = scripted.content_text(drawn.server.requests[-1]["messages"][-1])
        for read in ("Whiskers", "of few words", "Description: A grey cat.", "Personality: Aloof."):
            assert read in asked
        assert "On a sill." not in asked and "Mrrp." not in asked
        (queued,) = drawing.prompts
        assert scripted.CHAT_REPLY in texts_of(queued)
        for size in inputs_of(queued, "EmptyFlux2LatentImage"):
            assert (size["width"], size["height"]) == (864, 1152)
        assert [picture.kind for picture in answer.value.pictures] == [CardPictureKind.PORTRAIT]

    def test_one_is_added_after_the_portraits_the_card_has(self, drawn: App) -> None:
        # the scripted ComfyUI draws Seraphina: the card is another picture's
        card = drawn.api.cards.create(data=CAT.read_bytes(), file_name="cat.jpg").value.card
        before = [picture.file for picture in card.pictures]
        drawn.api.cards.update(card.id, description="A grey cat on a sill.")
        drawn_card = drawn.api.cards.portrait.create(card.id, drawing_model=KLEIN).value
        files = [picture.file for picture in drawn_card.pictures]
        assert files[: len(before)] == before and len(files) == len(before) + 1

    def test_a_card_with_no_text_and_a_model_that_cannot_draw_are_refused(
        self, drawn: App, drawing: DrawingServer
    ) -> None:
        bare = drawn.api.cards.create(name="Nobody").value
        with pytest.raises(Conflict, match="Nobody's card has nothing to draw from"):
            drawn.api.cards.portrait.create(bare.id, drawing_model=KLEIN)
        card = drawn.api.cards.create(**TYPED).value
        with pytest.raises(Invalid, match="nope is not a model: name it as provider/model"):
            drawn.api.cards.portrait.create(card.id, drawing_model="nope")
        with pytest.raises(Conflict, match=r"llama\.cpp draws nothing"):
            drawn.api.cards.portrait.create(card.id, drawing_model="llamacpp/test-model")
        with pytest.raises(Unavailable, match="ComfyUI has no saved workflow 'gone'"):
            drawn.api.cards.portrait.create(card.id, drawing_model="comfyui/gone.json")
        assert drawing.prompts == []
        assert drawn.api.cards.get(card.id).pictures == ()

    def test_one_at_a_time_and_its_cancel_adds_nothing(
        self, drawn: App, drawing: DrawingServer
    ) -> None:
        card = drawn.api.cards.create(**TYPED).value
        with pytest.raises(Conflict, match="No portrait is being drawn"):
            drawn.api.cards.portrait.delete(card.id)
        drawing.hold.set()
        outcome: dict[str, Any] = {}

        def run() -> None:
            try:
                outcome["drawn"] = drawn.api.cards.portrait.create(card.id, drawing_model=KLEIN)
            except Refused as e:
                outcome["refused"] = e

        running = threading.Thread(target=run)
        running.start()
        try:
            assert drawing.queued.wait(10)
            with pytest.raises(Conflict, match="being drawn already"):
                drawn.api.cards.portrait.create(card.id, drawing_model=KLEIN)
            assert drawn.api.cards.portrait.delete(card.id).notice == "Portrait cancelled."
        finally:
            running.join(timeout=30)
            drawing.release()
        assert str(outcome["refused"]) == "Portrait cancelled."
        assert drawn.api.cards.get(card.id).pictures == ()


class TestFetches:
    """A card fetched from a link — here a file's own, on a site of the
    test's — read and vetted as a dropped file is, nothing stored, the
    file answered for the import to send; or imported in one go. A web
    page, and a link to nothing, are refused."""

    @pytest.fixture
    def site(self) -> Iterator[Site]:
        with serving() as site:
            yield site

    def test_a_links_card_is_read_and_its_file_answered(self, app: App, site: Site) -> None:
        url = site.serve("/seraphina.png", SERAPHINA.read_bytes(), "image/png")
        check = app.api.cards.fetches.create(url=url, validate_only=True)
        assert (check.name, check.file_name, check.tagline) == ("Seraphina", "seraphina.png", "")
        assert check.data == SERAPHINA.read_bytes()
        assert app.api.cards.list() == []

    def test_a_link_imported_in_one_go_is_its_card(self, app: App, site: Site) -> None:
        url = site.serve("/echo.json", ECHO.read_bytes(), "application/json")
        made = app.api.cards.fetches.create(url=url).value
        assert (made.made, made.card.name, made.card.file_name) == (True, "Echo", "echo.json")

    def test_a_link_to_a_bare_picture_is_a_blank_card(self, app: App, site: Site) -> None:
        url = site.serve("/cat.jpg", CAT.read_bytes(), "image/jpeg")
        card = app.api.cards.fetches.create(url=url).value.card
        assert (card.name, card.is_blank, len(card.pictures)) == (NEW_CARD_NAME, True, 1)

    def test_a_web_page_and_a_link_to_nothing_are_refused(self, app: App, site: Site) -> None:
        page = site.serve("/page", b"<html><body>A card's page</body></html>", "text/html")
        for url in (page, site.url("/gone"), "not a link"):
            with pytest.raises(Refused):
                app.api.cards.fetches.create(url=url, validate_only=True)
        assert app.api.cards.list() == []


class TestMerges:
    def test_a_card_merged_brings_its_links_its_name_and_its_pictures(self, app: App) -> None:
        river = app.ensure_story()
        tour = app.api.stories.create(title="Tour").value.id
        a = app.api.cards.create(name="Merin", aliases=("the ferryman",)).value
        app.api.cards.pictures.create(a.id, file=RawFile(CAT.read_bytes(), "cat.jpg"))
        b = app.api.cards.create(name="Tallis").value
        in_river = app.store.characters.add(river, "Tallis")
        in_tour = app.store.characters.add(tour, "Merin")
        app.api.stories.characters.update(river, in_river, card_id=b.id)
        app.api.stories.characters.update(tour, in_tour, card_id=a.id)
        merged = app.api.cards.merges.create(a.id, into=b.id).value
        assert merged.aliases == ("Merin", "the ferryman")
        assert len(merged.pictures) == 1
        assert {(row.story_id, row.character_id) for row in merged.stories} == {
            (river, in_river),
            (tour, in_tour),
        }
        assert [card.id for card in app.api.cards.list()] == [b.id]

    def test_two_cards_one_story_holds_both_of_are_refused(self, app: App) -> None:
        story = app.ensure_story()
        a = app.api.cards.create(name="A").value
        b = app.api.cards.create(name="B").value
        for name, card in (("A", a), ("B", b)):
            app.api.stories.characters.update(
                story, app.store.characters.add(story, name), card_id=card.id
            )
        with pytest.raises(Refused):
            app.api.cards.merges.create(a.id, into=b.id)
        assert len(app.api.cards.list()) == 2

    def test_a_card_into_itself_is_refused(self, app: App) -> None:
        card = app.api.cards.create(name="A").value
        with pytest.raises(Refused):
            app.api.cards.merges.create(card.id, into=card.id)


class TestPromote:
    def test_a_story_character_becomes_a_card_linked_to_it(self, app: App) -> None:
        story = app.ensure_story()
        character = app.store.characters.add(
            story, "Keeper", aliases=("the warden",), description="keeps the gate"
        )
        card = app.api.cards.create(story_id=story, character_id=character).value
        assert (card.name, card.aliases, card.description) == (
            "Keeper",
            ("the warden",),
            "keeps the gate",
        )
        assert app.store.characters.list(story)[0].card_id == card.id
        with pytest.raises(Refused):
            app.api.cards.create(story_id=story, character_id=character)  # linked already

    def test_an_imported_character_brings_its_cards_fields_and_not_its_binding(
        self, app: App
    ) -> None:
        app.play(f"/card {SERAPHINA}")
        story = app.story_id
        (character,) = app.store.characters.list(story)
        app.api.stories.characters.update(story, character.id, card_id=None)
        card = app.api.cards.create(story_id=story, character_id=character.id).value
        assert card.name == "Seraphina" and card.description
        assert card.file_name == "seraphina.png"

    def test_a_character_not_in_the_story_is_refused(self, app: App) -> None:
        story = app.ensure_story()
        with pytest.raises(Refused):
            app.api.cards.create(story_id=story, character_id=999)

    def test_a_promotion_takes_the_copies_in_forked_stories_when_asked(self, app: App) -> None:
        story = app.ensure_story()
        app.store.stories.append(story, Message(role="user", body="I enter."), after=None)
        keeper = app.store.characters.add(story, "Keeper", description="keeps the gate")
        fork = app.api.stories.forks.create(story).value.id
        again = app.api.stories.forks.create(fork).value.id
        vetted = app.api.cards.create(story_id=story, character_id=keeper, validate_only=True)
        assert vetted.copies == 2
        assert app.api.cards.list() == []  # vetted, nothing made
        card = app.api.cards.create(story_id=story, character_id=keeper, with_copies=True).value
        linked = [app.store.characters.list(each)[0].card_id for each in (story, fork, again)]
        assert linked == [card.id] * 3

    def test_a_promotion_keeps_the_storys_persona_out_of_the_library(self, app: App) -> None:
        card = app.api.cards.create(name="Mira", description="the library's").value
        story = app.ensure_story()
        app.api.stories.cards.create(
            story, card_id=card.id, name=card.name, persona="Alex", expected_head=None
        )
        (character,) = app.store.characters.list(story)
        app.api.stories.characters.update(story, character.id, card_id=None)
        made = app.api.cards.create(story_id=story, character_id=character.id).value
        assert "Alex" not in app.store.cards.get(made.id).profile
        assert made.description == "the library's"


class TestUnlinked:
    def test_every_storys_unlinked_character_the_most_written_about_first(self, app: App) -> None:
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.play("/extract")  # the scripted analyst names the Keeper, journal and all
        story = app.story_id
        app.store.characters.add(story, "Bystander")
        linked = app.store.characters.add(story, "Mira")
        app.api.stories.characters.update(
            story, linked, card_id=app.api.cards.create(name="Mira").value.id
        )
        rows = app.api.cards.unlinked.list()
        assert [(row.name, row.journal_count) for row in rows] == [
            ("Keeper", 1),
            ("Bystander", 0),
        ]
        assert {row.story_id for row in rows} == {story}
        assert [row.name for row in app.api.cards.unlinked.list(query="BY")] == ["Bystander"]

    def test_the_query_searches_what_the_journals_hold(self, app: App) -> None:
        for i in range(3):
            app.play(f"Turn number {i}.")
        app.play("/extract")  # the Keeper: "I saw the guest.", "at the gate"
        app.store.characters.add(app.story_id, "Bystander")
        for query in ("SAW THE GUEST", "the gate"):
            found = app.api.cards.unlinked.list(query=query)
            assert [row.name for row in found] == ["Keeper"], query
        assert not app.api.cards.unlinked.list(query="the moon")


def _names(app: App) -> list[str]:
    return [card.name for card in app.api.cards.list()]


def _plain_png() -> bytes:
    """A PNG that holds no card: a picture alone."""
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 120, 40)).save(out, "PNG")
    return out.getvalue()


def _said(body: dict[str, Any]) -> str:
    """Every message of a chat request, as text."""
    return "\n".join(scripted.content_text(message) for message in body["messages"])


def _images(body: dict[str, Any]) -> int:
    """How many pictures a chat request's last message carries."""
    content = body["messages"][-1]["content"]
    if not isinstance(content, list):
        return 0
    return sum(1 for part in content if isinstance(part, dict) and part.get("type") == "image_url")


def _card_answer(body: dict[str, Any]) -> str:
    """A request carrying pictures answered with the card, fenced as a
    model may; any other the default way."""
    if _images(body):
        return "```json\n" + json.dumps(CARD) + "\n```"
    return scripted.default_script(body)


def _charx() -> bytes:
    """A V3 card in a CHARX: its main icon, an expression and a
    background — each a picture of its own — and a sound, no picture."""
    assets = [
        {"type": "icon", "name": "main", "uri": "embeded://assets/icon/main.png", "ext": "png"},
        {"type": "emotion", "name": "joy", "uri": "embeded://assets/emotion/joy.png", "ext": "png"},
        {"type": "background", "name": "inn", "uri": "embeded://assets/bg/inn.png", "ext": "png"},
        {"type": "x-risu-asset", "name": "song", "uri": "embeded://assets/song.mp3", "ext": "mp3"},
    ]
    text = {
        "spec": "chara_card_v3",
        "spec_version": "3.0",
        "data": {"name": "Ann", "assets": assets},
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("card.json", json.dumps(text))
        for path, color in (
            ("assets/icon/main.png", (200, 0, 0)),
            ("assets/emotion/joy.png", (0, 200, 0)),
            ("assets/bg/inn.png", (90, 90, 90)),
        ):
            archive.writestr(path, _png(color))
        archive.writestr("assets/song.mp3", b"ID3 no picture")
    return out.getvalue()


def _png(color: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(out, "PNG")
    return out.getvalue()

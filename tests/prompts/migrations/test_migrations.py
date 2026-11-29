"""The refreshed-template move: a superseded shipped default follows the
built-in; anything the user touched stays theirs. The names' move: a
template in the single braces of before has the names its key fills
moved to the double — a card's line naming one field kept by an `{{#if}}`
— everything else left as text, a current one left alone. Pure text in,
text out — the promise is convergence, so the cases parse the result
back and compare values, never the spelling."""

import re
import tomllib

from otaku.formatting import toml_string
from otaku.prompts import DEFAULTS
from otaku.prompts.migrations import PAST, refresh_template, rename_template, rewrite_names
from otaku.settings.migrations.surgery import apply_migrations

# The superseded shipped texts the cases start from, and the built-ins
# they follow.
EXTRACT_0_2_2 = PAST[("extract_prompt", "0.2.2")]
EXTRACT_0_3_0 = PAST[("extract_prompt", "0.3.0")]
HISTORY_0_3_0 = PAST[("journal_history_prompt", "0.3.0")]
STORY_SO_FAR_0_3_0 = PAST[("scene_history_prompt", "0.3.0")]
CARD_FRAMING_0_7_0 = PAST[("card_framing", "0.7.0")]
CARD_FRAMING_0_10_0 = PAST[("card_framing", "0.10.0")]
EXTRACT_DEFAULT = DEFAULTS["extract_prompt"]
SCENE_HISTORY_DEFAULT = DEFAULTS["scene_history_prompt"]
JOURNAL_HISTORY_DEFAULT = DEFAULTS["journal_history_prompt"]
CARD_FRAMING_DEFAULT = DEFAULTS["card_framing"]


class TestPast:
    def test_every_frozen_text_belongs_to_a_current_template(self) -> None:
        assert {key for key, _ in PAST} <= set(DEFAULTS)

    def test_no_frozen_text_is_its_template_s_current_one(self) -> None:
        # One would refresh nothing: frozen from the wrong tag, or never
        # superseded at all.
        assert [past for past, text in PAST.items() if text == DEFAULTS[past[0]]] == []


class TestRefreshTemplate:
    def test_a_stale_shipped_default_follows_the_built_in(self) -> None:
        text = stub("extract_prompt", EXTRACT_0_2_2)
        migrated = apply_migrations(text, [refresh()])
        assert tomllib.loads(migrated)["extract_prompt"] == EXTRACT_DEFAULT

    def test_an_edited_template_is_never_touched(self) -> None:
        edited = EXTRACT_0_2_2.replace("story analyst", "harsh critic")
        text = stub("extract_prompt", edited)
        assert apply_migrations(text, [refresh()]) == text

    def test_other_keys_ride_along_untouched(self) -> None:
        text = stub("me_framing", "((OOC: I am {name}.))") + stub("extract_prompt", EXTRACT_0_2_2)
        migrated = apply_migrations(text, [refresh()])
        parsed = tomllib.loads(migrated)
        assert parsed["me_framing"] == "((OOC: I am {name}.))"
        assert parsed["extract_prompt"] == EXTRACT_DEFAULT

    def test_a_file_without_the_key_is_untouched(self) -> None:
        text = stub("me_framing", "((OOC: I am {name}.))")
        assert apply_migrations(text, [refresh()]) == text

    def test_the_move_is_idempotent(self) -> None:
        once = apply_migrations(stub("extract_prompt", EXTRACT_0_2_2), [refresh()])
        assert apply_migrations(once, [refresh()]) == once


class TestRenameTemplate:
    def test_the_key_is_renamed_and_its_value_rides_along(self) -> None:
        text = stub("history_prompt", "my own words, with {name} and {entries}")
        parsed = tomllib.loads(apply_migrations(text, [rename()]))
        assert "history_prompt" not in parsed
        assert parsed["journal_history_prompt"] == "my own words, with {name} and {entries}"

    def test_a_body_line_spelling_the_key_is_not_renamed(self) -> None:
        body = "history_prompt = a decoy line\nreal prose with {name} and {entries}"
        migrated = apply_migrations(stub("history_prompt", body), [rename()])
        assert tomllib.loads(migrated)["journal_history_prompt"] == body

    def test_a_file_without_the_key_is_untouched(self) -> None:
        text = stub("me_framing", "((OOC: I am {name}.))")
        assert apply_migrations(text, [rename()]) == text

    def test_the_move_is_idempotent(self) -> None:
        once = apply_migrations(stub("history_prompt", HISTORY_0_3_0), [rename()])
        assert apply_migrations(once, [rename()]) == once

    def test_rename_then_refresh_carries_a_stale_default_to_the_built_in(self) -> None:
        text = stub("history_prompt", HISTORY_0_3_0)
        migrated = apply_migrations(text, [rename(), refresh_history()])
        assert tomllib.loads(migrated)["journal_history_prompt"] == JOURNAL_HISTORY_DEFAULT

    def test_rename_then_refresh_leaves_an_edited_value_theirs(self) -> None:
        edited = HISTORY_0_3_0.replace("300 words", "800 words")
        migrated = apply_migrations(stub("history_prompt", edited), [rename(), refresh_history()])
        assert tomllib.loads(migrated)["journal_history_prompt"] == edited


class TestLanguageRuleRefreshes:
    def test_a_stale_extract_default_follows_the_built_in(self) -> None:
        text = stub("extract_prompt", EXTRACT_0_3_0)
        migrated = apply_migrations(text, [refresh_extract_language()])
        assert tomllib.loads(migrated)["extract_prompt"] == EXTRACT_DEFAULT

    def test_a_scene_rollup_under_its_old_key_converges(self) -> None:
        text = stub("story_so_far_prompt", STORY_SO_FAR_0_3_0)
        moves = [rename_scene(), refresh_scene_language()]
        migrated = apply_migrations(text, moves)
        assert tomllib.loads(migrated)["scene_history_prompt"] == SCENE_HISTORY_DEFAULT

    def test_an_edited_scene_rollup_rides_the_rename_untouched(self) -> None:
        edited = STORY_SO_FAR_0_3_0.replace("4-8 sentences", "a dozen sentences")
        moves = [rename_scene(), refresh_scene_language()]
        migrated = apply_migrations(stub("story_so_far_prompt", edited), moves)
        assert tomllib.loads(migrated)["scene_history_prompt"] == edited


class TestCardFramingRefresh:
    def test_the_block_the_shipped_text_left_open_follows_the_built_in(self) -> None:
        migrated = apply_migrations(stub("card_framing", CARD_FRAMING_0_7_0), [refresh_card()])
        assert tomllib.loads(migrated)["card_framing"] == CARD_FRAMING_DEFAULT

    def test_an_edited_card_template_stays_theirs(self) -> None:
        edited = CARD_FRAMING_0_7_0.replace("to play them by", "to play them as written")
        text = stub("card_framing", edited)
        assert apply_migrations(text, [refresh_card()]) == text

    def test_the_single_braced_one_follows_the_built_in_with_its_ifs(self) -> None:
        refreshed = refresh_template("card_framing", CARD_FRAMING_0_10_0, CARD_FRAMING_DEFAULT)
        migrated = apply_migrations(stub("card_framing", CARD_FRAMING_0_10_0), [refreshed])
        assert tomllib.loads(migrated)["card_framing"] == CARD_FRAMING_DEFAULT


class TestRewriteNames:
    def test_a_built_in_shipped_in_single_braces_becomes_the_built_in(self) -> None:
        # every built-in of plain names alone — no block, partial or split
        # mark, which no file before 0.11.0 held: what shipped before was
        # the same text, its names in single braces
        for key, current in DEFAULTS.items():
            shipped = single_braced(current)
            if "{{" in shipped:
                continue
            migrated = apply_migrations(stub(key, shipped), [rewrite_names(key)])
            assert tomllib.loads(migrated)[key] == current, key

    def test_only_the_names_its_key_fills_move(self) -> None:
        value = '{cast}\n{"scene": {"title": "..."}}\n{journals}{chunk} {other}'
        migrated = rewrite("extract_prompt", value)
        assert migrated == '{{cast}}\n{"scene": {"title": "..."}}\n{{journals}}{{chunk}} {other}'

    def test_a_card_line_naming_one_field_is_kept_by_an_if_of_its_own(self) -> None:
        value = "((OOC: {name} is here.\nLooks: {description}\nMind: {personality} and {scenario}"
        assert rewrite("card_framing", value) == (
            "((OOC: {{name}} is here.\n"
            "{{#if description}}Looks: {{description}}{{/if}}\n"
            "Mind: {{personality}} and {{scenario}}"
        )

    def test_a_template_in_double_braces_is_current(self) -> None:
        text = stub("me_framing", "{{name}} says {body}")
        assert apply_migrations(text, [rewrite_names("me_framing")]) == text

    def test_the_move_is_idempotent(self) -> None:
        once = apply_migrations(stub("me_framing", "{name}: {body}"), [rewrite_names("me_framing")])
        assert apply_migrations(once, [rewrite_names("me_framing")]) == once

    def test_a_double_quoted_value_a_hand_wrote_is_rewritten_whole(self) -> None:
        text = 'me_framing = """((OOC: As {name}.))\n{body}"""\nyou_framing = "y"\n'
        migrated = tomllib.loads(apply_migrations(text, [rewrite_names("me_framing")]))
        assert migrated == {"me_framing": "((OOC: As {{name}}.))\n{{body}}", "you_framing": "y"}

    def test_a_file_that_does_not_parse_is_left_as_it_was(self) -> None:
        text = "me_framing = {name\n"
        assert apply_migrations(text, [rewrite_names("me_framing")]) == text


def refresh():
    return refresh_template("extract_prompt", EXTRACT_0_2_2, EXTRACT_DEFAULT)


def refresh_card():
    return refresh_template("card_framing", CARD_FRAMING_0_7_0, CARD_FRAMING_DEFAULT)


def rename():
    return rename_template("history_prompt", "journal_history_prompt")


def refresh_history():
    return refresh_template("journal_history_prompt", HISTORY_0_3_0, JOURNAL_HISTORY_DEFAULT)


def refresh_extract_language():
    return refresh_template("extract_prompt", EXTRACT_0_3_0, EXTRACT_DEFAULT)


def rename_scene():
    return rename_template("story_so_far_prompt", "scene_history_prompt")


def refresh_scene_language():
    return refresh_template("scene_history_prompt", STORY_SO_FAR_0_3_0, SCENE_HISTORY_DEFAULT)


def stub(key: str, value: str) -> str:
    """A prompts.toml block the way `write_stub` writes one."""
    return f"{key} = {toml_string(value)}\n\n"


def rewrite(key: str, value: str) -> str:
    """`key`'s value once its names are moved to the double braces."""
    return tomllib.loads(apply_migrations(stub(key, value), [rewrite_names(key)]))[key]


def single_braced(template: str) -> str:
    """A template of plain names written as before 0.11.0."""
    return re.sub(r"\{\{(\w+)\}\}", r"{\1}", template)

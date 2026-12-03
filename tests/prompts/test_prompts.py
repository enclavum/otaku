"""The templates: each built-in filed under its key with the type first
(`file_of`), read as its file holds it but for the one final newline an
editor leaves (`read_template`), and every one a field of `Prompts` —
well formed, holding every name its key requires and reading no name
its key does not fill (`PLACEHOLDERS`). A partial — a key of that kind —
is included by its name before its kind in every other template, so
what the code reads is whole, while the defaults hold the templates as
written; a partial includes none. And the in-app edit of one
prompt, its pure half: `with_prompt` is the file's text with the key's
value replaced whatever it holds — in either kind of triple quotes —
appended where the file lacks the key, dropped when emptied; every other
key rides along untouched, and a key spelled inside another value is not
the key. Text in, text out — the promise is what the file parses back
to, so the cases compare values, never the spelling."""

import tomllib
from dataclasses import fields
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import cast

from otaku.formatting import toml_string
from otaku.prompts import DEFAULTS, PLACEHOLDERS, Prompts, file_of, read_template, with_prompt
from otaku.templating import check, names, split_marks

QUESTIONS = "tool_questions_prompt"
FULL, SHORT = "supervisor_full_prompt", "supervisor_short_prompt"
RULES = read_template(files("otaku.prompts") / "templates" / "partial_supervisor_rules.hbs")


class TestFileOf:
    def test_the_type_comes_first(self) -> None:
        assert file_of("card_framing") == "framing_card"
        assert file_of("extract_prompt") == "prompt_extract"
        assert file_of("recap_header") == "header_recap"

    def test_a_name_of_several_words_keeps_them(self) -> None:
        assert file_of("tool_questions_prompt") == "prompt_tool_questions"

    def test_a_partial_is_filed_as_one(self) -> None:
        assert file_of("supervisor_rules_partial") == "partial_supervisor_rules"


class TestReadTemplate:
    def test_the_final_newline_an_editor_leaves_is_not_the_template_s(self) -> None:
        assert read_template(_file("Say it.\n")) == "Say it."
        assert read_template(_file("Say it.")) == "Say it."

    def test_a_newline_of_the_template_s_own_stays(self) -> None:
        assert read_template(_file("Say it.\n\n")) == "Say it.\n"
        assert read_template(_file("\nSay it.\n")) == "\nSay it."


class TestPrompts:
    def test_each_field_reads_its_own_template(self) -> None:
        # the key a field's text is read by is the field's own name
        assert [f.metadata["key"] for f in fields(Prompts)] == [f.name for f in fields(Prompts)]

    def test_a_built_in_holds_every_placeholder_its_template_requires(self) -> None:
        lacking = [
            (f.name, placeholder)
            for f in fields(Prompts)
            for placeholder in f.metadata["required"]
            if placeholder not in names(DEFAULTS[f.name])
        ]
        assert lacking == []

    def test_a_built_in_is_well_formed(self) -> None:
        assert {key: check(text) for key, text in DEFAULTS.items() if check(text)} == {}

    def test_a_built_in_reads_no_name_its_key_does_not_fill(self) -> None:
        unfilled = {
            key: names(text) - known
            for key, text in DEFAULTS.items()
            if (known := PLACEHOLDERS[key]) is not None and names(text) - known
        }
        assert unfilled == {}

    def test_the_defaults_are_the_fields_in_their_order(self) -> None:
        assert list(DEFAULTS) == [f.name for f in fields(Prompts)]


class TestPartials:
    def test_every_template_reads_with_its_partials_included(self) -> None:
        prompts = Prompts(supervisor_rules_partial="THE RULES {{response_json}}")
        for key in (FULL, SHORT):
            assert "{{> supervisor_rules}}" in DEFAULTS[key]
            read = getattr(prompts, key)
            assert "{{> supervisor_rules}}" not in read
            assert "THE RULES {{response_json}}" in read

    def test_a_template_of_the_files_includes_the_built_in_partial_too(self) -> None:
        prompts = Prompts(supervisor_full_prompt="ASK {{*new_messages}} {{> supervisor_rules}}")
        assert prompts.supervisor_full_prompt == f"ASK {{{{*new_messages}}}} {RULES}"

    def test_the_defaults_hold_every_template_as_written(self) -> None:
        assert DEFAULTS["supervisor_rules_partial"] == RULES
        assert Prompts().supervisor_rules_partial == RULES

    def test_a_partial_includes_none(self) -> None:
        prompts = Prompts(supervisor_rules_partial="again {{> supervisor_rules}}")
        assert prompts.supervisor_rules_partial == "again {{> supervisor_rules}}"
        assert "again again" not in prompts.supervisor_full_prompt

    def test_a_template_including_no_partial_is_read_as_written(self) -> None:
        assert Prompts(me_framing="{{name}}: {{body}}").me_framing == "{{name}}: {{body}}"

    def test_the_messages_a_supervisor_prompt_names_are_split_marks(self) -> None:
        assert split_marks(DEFAULTS[FULL]) == {"new_messages"}
        assert split_marks(DEFAULTS[SHORT]) == {"preceding_messages", "new_messages"}

    def test_the_messages_the_illustrators_short_prompt_names_are_a_split_mark(self) -> None:
        # its full prompt follows the story's own request: it names none
        assert split_marks(DEFAULTS["illustrator_full_prompt"]) == set()
        assert split_marks(DEFAULTS["illustrator_short_prompt"]) == {"last_messages"}


class TestWithPrompt:
    def test_the_value_is_replaced_whatever_the_file_holds(self) -> None:
        text = stub("extract_prompt", "You are a harsh critic.\nRead the scene.")
        edited = with_prompt(text, "extract_prompt", "NEW\nTEXT")
        assert tomllib.loads(edited)["extract_prompt"] == "NEW\nTEXT"
        assert edited.count("extract_prompt = ") == 1

    def test_a_one_line_value_is_replaced_too(self) -> None:
        edited = with_prompt(stub(QUESTIONS, "one line"), QUESTIONS, "It's new")
        assert tomllib.loads(edited)[QUESTIONS] == "It's new"

    def test_a_key_the_file_lacks_is_appended(self) -> None:
        text = stub("me_framing", "((OOC: I am {name}.))")
        edited = with_prompt(text, QUESTIONS, "Ask.")
        assert tomllib.loads(edited) == {"me_framing": "((OOC: I am {name}.))", QUESTIONS: "Ask."}

    def test_a_file_that_is_empty_takes_the_key(self) -> None:
        assert tomllib.loads(with_prompt("", QUESTIONS, "Ask.")) == {QUESTIONS: "Ask."}

    def test_an_empty_value_drops_the_key(self) -> None:
        text = stub("me_framing", "x") + stub(QUESTIONS, "Ask.\nTwice.")
        assert tomllib.loads(with_prompt(text, QUESTIONS, "")) == {"me_framing": "x"}

    def test_other_keys_ride_along_untouched(self) -> None:
        text = stub("me_framing", "x") + stub(QUESTIONS, "Ask.") + stub("you_framing", "y")
        assert tomllib.loads(with_prompt(text, QUESTIONS, "Z")) == {
            "me_framing": "x",
            QUESTIONS: "Z",
            "you_framing": "y",
        }

    def test_a_key_spelled_inside_another_value_is_not_the_key(self) -> None:
        inside = f"first line\n{QUESTIONS} = decoy\nlast line"
        text = stub("extract_prompt", inside) + stub(QUESTIONS, "Ask.")
        assert tomllib.loads(with_prompt(text, QUESTIONS, "Z")) == {
            "extract_prompt": inside,
            QUESTIONS: "Z",
        }

    def test_the_edit_is_idempotent(self) -> None:
        once = with_prompt(stub(QUESTIONS, "Ask."), QUESTIONS, "Z")
        assert with_prompt(once, QUESTIONS, "Z") == once

    def test_a_double_quoted_value_a_hand_wrote_is_replaced_whole(self) -> None:
        value = f"first\n{QUESTIONS} = decoy\nlast"
        text = f'{QUESTIONS} = """{value}"""\nme_framing = "x"\n'
        edited = with_prompt(text, QUESTIONS, "Z")
        assert tomllib.loads(edited) == {QUESTIONS: "Z", "me_framing": "x"}

    def test_one_kind_of_triple_quotes_inside_the_other_is_text(self) -> None:
        inside = "it says " + "'" * 3 + "\nme_framing = decoy"
        text = f'extract_prompt = """{inside}"""\n' + stub("me_framing", "x")
        assert tomllib.loads(with_prompt(text, "me_framing", "Z")) == {
            "extract_prompt": inside,
            "me_framing": "Z",
        }


def stub(key: str, value: str) -> str:
    """A prompts.toml block the way `write_stub` writes one."""
    return f"{key} = {toml_string(value)}\n\n"


class _File:
    """A template file as `read_template` reads one."""

    def __init__(self, text: str) -> None:
        self.text = text

    def read_text(self, encoding: str) -> str:
        return self.text


def _file(text: str) -> Traversable:
    return cast(Traversable, _File(text))

"""Templates, tested from the module's contract.

`{{name}}` is the value named, as it is, never escaped, and `{{{name}}}`
the same; `{{name.key}}` a mapping's key, key after key, none where one
is missing; a name given no value renders as nothing, a number as
written, a list or a mapping as nothing. `{{#if}}` keeps its part where the value
holds — a text with more than whitespace, a list with anything — its
`{{else}}` part otherwise; `{{#unless}}` the reverse; `{{else if}}`
chains a test, the chain closed once. A test compares with `==` — a
name's text to a quoted text or another name's — and chooses with `||`,
`==` taken first. `{{#each}}` repeats its part for every item of a list
or every entry of a mapping, in its order, its names read from the item,
then from the values, `{{this}}` the item, `{{@key}}` an entry's key, and
`{{@first}}` and `{{@last}}` holding on the first item and the last; its
`{{else}}` part for an empty one. The `@` names are never a value's,
never among the names a template reads. Comments are left out; `~` takes the
whitespace on its side out; a block's tag alone on its line takes the
line; a line of whole blocks that renders nothing takes its line and its
line end; a template's text ends where its last line does, whichever
lines render — a line end it renders at its end from its last line left
out. Single braces, a `}}`
closing nothing and a `{{` behind a backslash are text. One pass: a value
is never read for tags. A malformed template is told by `check` and
renders as its own text. `{{> name}}` includes a partial: `include`
puts its text in place as written, to be read with the template's own
values, one level — a partial not included renders as nothing, alone on
its line taking the line. `{{*name}}` is a split mark: `split` cuts the
rendered template there, a text first and last, and `render` renders it
as nothing — alone on its line it takes the line, inside a block it
stays or goes with the block's part. `names` are the names a template
reads of its values, a dotted one by its first, and its split marks';
`partials` and `split_marks` the names of each; `prefill` substitutes
some names and leaves every other tag; `migrate` reads a played turn's
framing recorded in single braces as the double.
"""

import pytest

from otaku.templating import (
    SplitMark,
    check,
    include,
    migrate,
    names,
    partials,
    prefill,
    render,
    split,
    split_marks,
)

# A mapping a template reads keys of.
STATE = {"place": "the crypt", "daytime": "night", "who": {"name": "Ilse"}}


class TestNames:
    def test_a_name_is_its_value_as_it_is(self) -> None:
        assert render("Hi {{who}} & <{{who}}>", who="A&B") == "Hi A&B & <A&B>"

    def test_three_braces_are_the_same(self) -> None:
        assert render("{{{who}}}", who="<b>") == "<b>"

    def test_spaces_inside_the_braces_are_allowed(self) -> None:
        assert render("{{ who }}", who="x") == "x"

    def test_a_name_given_no_value_renders_nothing(self) -> None:
        assert render("[{{missing}}]") == "[]"

    def test_a_number_renders_as_written_and_a_list_or_mapping_as_nothing(self) -> None:
        assert render("{{n}} {{xs}} {{m}}.", n=3, xs=["a"], m={"k": "v"}) == "3  ."


class TestDottedNames:
    def test_a_key_of_a_mapping_key_after_key(self) -> None:
        got = render("{{state.place}}, {{state.who.name}}", state=STATE)
        assert got == "the crypt, Ilse"

    def test_a_key_missing_or_past_a_text_reads_as_no_value(self) -> None:
        got = render("[{{state.gone}}] [{{state.place.x}}] [{{none.x}}]", state=STATE)
        assert got == "[] [] []"

    def test_in_a_test_and_a_list(self) -> None:
        template = '{{#if state.daytime == "night" || state.gone}}dark{{/if}}'
        assert render(template, state=STATE) == "dark"
        assert render("{{#if state.gone}}x{{else}}none{{/if}}", state=STATE) == "none"
        rooms = {"rooms": ["hall", "stair"]}
        assert render("{{#each map.rooms}}[{{this}}]{{/each}}", map=rooms) == "[hall][stair]"

    def test_this_reads_the_items_keys(self) -> None:
        assert render("{{#each ps}}{{this.q}};{{/each}}", ps=[{"q": "1"}, {"q": "2"}]) == "1;2;"

    @pytest.mark.parametrize("template", ["{{a.}}", "{{.a}}", "{{a..b}}"])
    def test_an_empty_part_is_malformed(self, template: str) -> None:
        assert check(template) is not None


class TestIf:
    def test_the_part_where_the_value_holds_and_the_else_where_not(self) -> None:
        template = "{{#if a}}yes{{else}}no{{/if}}"
        assert (render(template, a="x"), render(template, a=""), render(template)) == (
            "yes",
            "no",
            "no",
        )

    def test_a_text_of_whitespace_does_not_hold(self) -> None:
        assert render("{{#if a}}yes{{/if}}", a=" \n ") == ""

    def test_a_list_holds_where_it_has_anything(self) -> None:
        template = "{{#if xs}}some{{else}}none{{/if}}"
        assert (render(template, xs=["a"]), render(template, xs=[])) == ("some", "none")

    def test_unless_is_the_reverse(self) -> None:
        template = "{{#unless a}}none{{else}}some{{/unless}}"
        assert (render(template), render(template, a="x")) == ("none", "some")

    def test_else_if_chains_tests_closed_once(self) -> None:
        template = "{{#if a}}A{{else if b}}B{{else if c}}C{{else}}-{{/if}}"
        got = [render(template, **values) for values in ({"a": 1}, {"b": 1}, {"c": 1}, {})]
        assert got == ["A", "B", "C", "-"]

    def test_else_if_chains_from_unless_too(self) -> None:
        template = "{{#unless a}}no a{{else if b}}b{{/unless}}"
        got = [render(template, **v) for v in ({}, {"a": 1, "b": 1}, {"a": 1})]
        assert got == ["no a", "b", ""]

    def test_blocks_nest(self) -> None:
        template = "{{#if a}}{{#unless b}}a not b{{else}}a and b{{/unless}}{{/if}}"
        assert (render(template, a=1), render(template, a=1, b=1)) == ("a not b", "a and b")


class TestTests:
    def test_a_name_compared_to_a_quoted_text(self) -> None:
        template = '{{#if mood == "calm"}}C{{else}}N{{/if}}'
        assert (render(template, mood="calm"), render(template, mood="wary")) == ("C", "N")

    def test_single_quotes_and_no_spaces(self) -> None:
        assert render("{{#if mood=='calm'}}C{{/if}}", mood="calm") == "C"

    def test_two_names_compare_their_values(self) -> None:
        template = "{{#if a == b}}same{{else}}apart{{/if}}"
        assert (render(template, a="x", b="x"), render(template, a="x", b="y")) == (
            "same",
            "apart",
        )

    def test_either_alternative_holds(self) -> None:
        template = "{{#if a || b}}one{{else}}none{{/if}}"
        assert [render(template, **v) for v in ({"b": "1"}, {"a": "1"}, {})] == [
            "one",
            "one",
            "none",
        ]

    def test_a_comparison_is_taken_before_the_choice(self) -> None:
        template = '{{#if m == "x" || n}}T{{else}}F{{/if}}'
        assert [render(template, **v) for v in ({"m": "x"}, {"n": "1"}, {"m": "y"})] == [
            "T",
            "T",
            "F",
        ]

    def test_a_test_in_else_if_and_unless(self) -> None:
        assert render('{{#if a}}A{{else if m == "x"}}X{{/if}}', m="x") == "X"
        assert render('{{#unless m == "x" || n}}neither{{/unless}}', m="y") == "neither"


class TestEach:
    def test_the_part_for_every_item_this_the_item(self) -> None:
        assert render("{{#each xs}}[{{this}}]{{/each}}", xs=["a", "b"]) == "[a][b]"

    def test_an_items_names_first_then_the_values(self) -> None:
        template = "{{#each ps}}{{q}}={{a}} {{outer}};{{/each}}"
        got = render(template, ps=[{"q": "Q1", "a": "A1"}, {"q": "Q2", "a": "A2"}], outer="o")
        assert got == "Q1=A1 o;Q2=A2 o;"

    def test_the_else_part_for_an_empty_list_or_none(self) -> None:
        template = "{{#each xs}}[{{this}}]{{else}}empty{{/each}}"
        assert (render(template, xs=[]), render(template)) == ("empty", "empty")

    def test_a_text_is_no_list(self) -> None:
        assert render("{{#each xs}}[{{this}}]{{/each}}", xs="ab") == ""

    def test_a_mappings_entries_in_its_order_key_and_value(self) -> None:
        template = "{{#each facts}}{{@key}}={{this}};{{/each}}"
        assert render(template, facts={"place": "the crypt", "time": "night"}) == (
            "place=the crypt;time=night;"
        )

    def test_the_first_and_the_last_are_told_for_a_test_to_read(self) -> None:
        template = (
            "{{#each xs}}{{#if @first}}<{{/if}}{{this}}{{#unless @last}}, {{/unless}}{{/each}}."
        )
        assert render(template, xs=["a", "b", "c"]) == "<a, b, c."
        assert render(template, xs=["a"]) == "<a."

    def test_a_list_item_has_no_key(self) -> None:
        assert render("{{#each xs}}[{{@key}}]{{/each}}", xs=["a", "b"]) == "[][]"

    def test_an_empty_mapping_takes_the_else_part(self) -> None:
        template = "{{#each facts}}{{this}}{{else}}none{{/each}}"
        assert render(template, facts={}) == "none"

    def test_a_nested_mapping_its_own_keys_inside(self) -> None:
        template = "{{#each people}}{{@key}}: {{#each this}}{{@key}} {{this}}{{/each}}; {{/each}}"
        people = {"Ilse": {"health": "bruised"}, "Mara": {"mood": "wary"}}
        assert render(template, people=people) == "Ilse: health bruised; Mara: mood wary; "

    def test_nested_lists_read_the_innermost_item_first(self) -> None:
        template = "{{#each gs}}{{t}}: {{#each ms}}{{this}}@{{t}} {{/each}}| {{/each}}"
        groups = [{"t": "G1", "ms": ["m1", "m2"]}, {"t": "G2", "ms": ["m3"]}]
        assert render(template, gs=groups) == "G1: m1@G1 m2@G1 | G2: m3@G2 | "


class TestComments:
    def test_both_kinds_are_left_out(self) -> None:
        assert render("a{{! note }}b{{!-- has }} inside --}}c") == "abc"


class TestWhitespace:
    def test_a_tilde_takes_the_whitespace_on_its_side(self) -> None:
        assert render("x  \n {{~a~}} \n  y", a="-") == "x-y"

    def test_a_blocks_tag_alone_on_its_line_takes_the_line(self) -> None:
        template = "top\n  {{#if a}}\nkept\n  {{/if}}\nend"
        assert (render(template, a=1), render(template)) == ("top\nkept\nend", "top\nend")

    def test_a_comment_alone_on_its_line_takes_it(self) -> None:
        assert render("a\n{{! note }}\nb") == "a\nb"

    def test_a_name_alone_on_its_line_keeps_it(self) -> None:
        assert render("a\n{{x}}\nb") == "a\n\nb"

    def test_a_blocks_tag_on_the_last_line_takes_that_line_alone(self) -> None:
        template = "top\n{{#if a}}\nkept\n{{/if}}"
        assert (render(template, a=1), render(template)) == ("top\nkept\n", "top\n")


class TestLinesOfBlocks:
    def test_one_that_renders_nothing_takes_its_line_and_its_line_end(self) -> None:
        template = "A\n{{#if b}}B: {{b}}{{/if}}\nC"
        assert (render(template, b="x"), render(template)) == ("A\nB: x\nC", "A\nC")

    def test_its_indentation_and_trailing_spaces_go_with_it(self) -> None:
        template = "A\n  {{#if b}}B{{/if}}  \nC"
        assert (render(template), render(template, b=1)) == ("A\nC", "A\n  B  \nC")

    def test_the_last_line_takes_the_line_end_before_it(self) -> None:
        template = "A\n{{#if b}}B{{/if}}"
        assert (render(template), render(template, b=1)) == ("A", "A\nB")

    def test_the_last_two_lines_each_keep_their_own_line(self) -> None:
        template = "A\n{{#if b}}B{{/if}}\n{{#if c}}C{{/if}}"
        rendered = [
            render(template, **values) for values in ({}, {"b": 1}, {"c": 1}, {"b": 1, "c": 1})
        ]
        assert rendered == ["A", "A\nB", "A\nC", "A\nB\nC"]

    def test_the_first_line_and_a_template_of_one_line(self) -> None:
        assert render("{{#if b}}B{{/if}}\nC") == "C"
        assert render("{{#if b}}B{{/if}}") == ""

    def test_several_blocks_on_a_line_go_where_all_render_nothing(self) -> None:
        template = "A\n{{#if a}}1{{/if}} {{#if b}}2{{/if}}\nC"
        assert (render(template), render(template, b=1)) == ("A\nC", "A\n 2\nC")

    def test_two_such_lines_in_a_row(self) -> None:
        template = "A\n{{#if b}}B{{/if}}\n{{#if c}}C{{/if}}\nD"
        assert render(template, c=1) == "A\nC\nD"

    def test_every_kind_of_block(self) -> None:
        assert render("A\n{{#each xs}}[{{this}}]{{/each}}\nC", xs=[]) == "A\nC"
        assert render("A\n{{#unless b}}none{{/unless}}\nC", b=1) == "A\nC"

    def test_inside_a_block_on_lines_of_its_own(self) -> None:
        template = "A\n{{#if a}}\n{{#if b}}B{{/if}}\n{{/if}}\nC"
        assert (render(template, a=1), render(template, a=1, b=1)) == ("A\nC", "A\nB\nC")

    def test_a_line_with_text_beside_its_blocks_keeps_its_line(self) -> None:
        assert render("A\n{{#if a}}1{{/if}} tail\nC") == "A\n tail\nC"

    def test_blocks_spanning_their_lines_are_left_as_written(self) -> None:
        # the line end inside each block, the way Handlebars templates hold it
        template = "{{#if d}}D: {{d}}\n{{/if}}{{#if p}}P: {{p}}\n{{/if}}end"
        assert render(template, p=1) == "P: 1\nend"

    def test_a_tilde_on_its_tags_decides_the_line_itself(self) -> None:
        assert render("A\n{{~#if b}}B{{/if}}\nC") == "A\nC"


class TestText:
    def test_single_braces_and_json_are_text(self) -> None:
        template = 'Reply as {"scene": {"title": "{{t}}"}} {name}'
        assert render(template, t="x") == 'Reply as {"scene": {"title": "x"}} {name}'

    def test_a_double_brace_behind_a_backslash_is_text(self) -> None:
        assert render("\\{{literal}} {{x}}", x="y") == "{{literal}} y"

    def test_a_value_is_never_read_for_tags(self) -> None:
        assert render("{{a}} {{b}}", a="{{b}}", b="two") == "{{b}} two"

    def test_the_text_ends_where_the_template_does(self) -> None:
        assert (render("plain"), render("x\n"), render("")) == ("plain", "x\n", "")

    def test_a_values_own_line_end_at_the_end_stays(self) -> None:
        assert render("a {{v}}", v="x\n") == "a x\n"


class TestMalformed:
    @pytest.mark.parametrize(
        "template",
        [
            "{{#if a}}x",
            "{{/if}}",
            "{{else}}",
            "{{#if a}}{{else}}{{else}}{{/if}}",
            "{{#if a}}{{else}}{{else if b}}{{/if}}",
            "{{#with a}}{{/with}}",
            "{{a",
            "{{>}}",
            "{{> a.b}}",
            "{{*}}",
            "{{* a.b}}",
            "{{#if}}{{/if}}",
            "{{#if a ==}}{{/if}}",
            "{{#if a && b}}{{/if}}",
            "{{#each a || b}}{{/each}}",
            "{{#if a}}{{/unless}}",
            "{{!-- never closed",
        ],
    )
    def test_it_is_told_and_renders_as_its_own_text(self, template: str) -> None:
        assert check(template) is not None
        assert render(template, a="x", b="y") == template
        assert split(template, a="x") == [template]
        assert names(template) == frozenset()
        assert partials(template) == split_marks(template) == frozenset()
        assert include(template, {"a": "x"}) == template

    def test_a_well_formed_one_is_not(self) -> None:
        assert check('{{#if a == "x" || b}}{{#each c}}{{this}}{{/each}}{{/if}}') is None


class TestNamesRead:
    def test_an_each_blocks_own_names_are_never_a_values(self) -> None:
        template = (
            "{{#each xs}}{{@key}}{{#if @first}}{{this}}{{/if}}"
            "{{#unless @last}},{{/unless}}{{/each}}"
        )
        assert check(template) is None
        assert names(template) == frozenset({"xs"})

    def test_what_it_fills_tests_and_repeats_over(self) -> None:
        template = (
            '{{a}}{{#if b == "x" || c}}{{d}}{{else if e == f}}{{/if}}{{#each g}}{{h}}{{/each}}'
        )
        assert names(template) == {"a", "b", "c", "d", "e", "f", "g"}

    def test_the_lines_of_blocks_too(self) -> None:
        assert names("A\n{{#if b}}{{c}}{{/if}}\nD") == {"b", "c"}

    def test_a_dotted_one_by_its_first(self) -> None:
        template = "{{a.b}}{{#if c.d == e.f}}{{/if}}{{#each g.h}}{{i.j}}{{/each}}"
        assert names(template) == {"a", "c", "e", "g"}


class TestPartials:
    def test_include_puts_the_partials_text_in_place_as_written(self) -> None:
        template = include("A {{> rules}} B", {"rules": "R {{x}}"})
        assert template == "A R {{x}} B"
        assert render(template, x="1") == "A R 1 B"

    def test_a_partial_reads_the_templates_own_values_in_the_same_render(self) -> None:
        template = include(
            "{{#each xs}}{{> item}};{{/each}}", {"item": "[{{this}}{{#if mark}}!{{/if}}]"}
        )
        assert render(template, xs=["a", "b"], mark="y") == "[a!];[b!];"

    def test_one_level_a_partials_own_partials_left_as_written(self) -> None:
        template = include("{{> outer}}", {"outer": "o {{> inner}}", "inner": "i"})
        assert template == "o {{> inner}}"

    def test_a_partial_not_given_is_left_as_written(self) -> None:
        assert include("{{> rules}} {{x}}", {"other": "y"}) == "{{> rules}} {{x}}"

    def test_a_tilde_on_its_tag_takes_the_whitespace_beside_it(self) -> None:
        assert include("A \n{{~> rules~}}\n B", {"rules": "R"}) == "ARB"

    def test_one_not_included_renders_as_nothing_alone_on_its_line_taking_it(self) -> None:
        assert render("A {{> rules}} B") == "A  B"
        assert render("A\n{{> rules}}\nB") == "A\nB"

    def test_the_partials_a_template_includes(self) -> None:
        assert partials("{{> a}} {{#if x}}{{> b}}{{/if}} {{c}}") == {"a", "b"}

    def test_a_partials_name_is_no_name_the_template_reads(self) -> None:
        assert names("{{> rules}} {{x}}") == {"x"}

    def test_a_malformed_one_is_returned_as_it_is(self) -> None:
        assert include("{{#if a}}{{> r}}", {"r": "x"}) == "{{#if a}}{{> r}}"


class TestSplitMarks:
    def test_split_cuts_the_rendered_template_at_its_marks_a_text_first_and_last(
        self,
    ) -> None:
        parts = split("Ask {{who}}:\n{{*messages}}\nReply.", who="the model")
        assert parts == ["Ask the model:\n", SplitMark("messages"), "Reply."]

    def test_a_text_is_empty_where_nothing_stands_beside_a_mark(self) -> None:
        assert split("{{*a}}{{*b}}") == ["", SplitMark("a"), "", SplitMark("b"), ""]

    def test_a_template_with_no_mark_is_one_text(self) -> None:
        assert split("Only {{x}}.", x="this") == ["Only this."]

    def test_the_last_text_ends_where_render_ends_it(self) -> None:
        template = "{{*m}}\n{{#if b}}B{{/if}}\n{{#if c}}C{{/if}}"
        assert split(template, b=1, c=1) == ["", SplitMark("m"), "B\nC"]

    def test_render_renders_a_mark_as_nothing(self) -> None:
        assert render("A {{*m}} B") == "A  B"

    def test_a_mark_alone_on_its_line_takes_the_line(self) -> None:
        assert render("A\n{{*m}}\nB") == "A\nB"
        assert split("A\n{{*m}}\nB") == ["A\n", SplitMark("m"), "B"]

    def test_inside_a_block_it_stays_or_goes_with_the_blocks_part(self) -> None:
        template = "{{#if early}}Before:\n{{*early}}\n{{/if}}Now:\n{{*late}}"
        assert split(template, early=["one"]) == [
            "Before:\n",
            SplitMark("early"),
            "Now:\n",
            SplitMark("late"),
            "",
        ]
        assert split(template, early=[]) == ["Now:\n", SplitMark("late"), ""]

    def test_a_line_of_blocks_holding_a_mark_is_kept_though_it_renders_no_text(self) -> None:
        template = "A\n{{#if m}}{{*m}}{{/if}}\nB"
        assert split(template, m=["x"]) == ["A\n", SplitMark("m"), "\nB"]

    def test_the_value_a_mark_stands_for_is_read_by_the_tests_too(self) -> None:
        template = "{{#if m}}some{{else}}none{{/if}}{{*m}}"
        assert split(template, m=["x"])[0] == "some"
        assert split(template, m=[])[0] == "none"

    def test_its_marks_and_their_names_among_the_names_read(self) -> None:
        template = "{{*a}} {{#if x}}{{*b}}{{/if}} {{c}}"
        assert split_marks(template) == {"a", "b"}
        assert names(template) == {"a", "b", "x", "c"}

    def test_a_plain_tag_of_the_same_name_is_no_mark(self) -> None:
        assert split_marks("{{a}} {{> b}}") == frozenset()

    def test_prefill_leaves_a_mark_as_written(self) -> None:
        assert prefill("{{*a}} {{a}}", a="x") == "{{*a}} x"


class TestPrefill:
    def test_the_names_given_and_every_other_tag_as_written(self) -> None:
        template = "Roll {{dice}} then {{body}} {{#if body}}x{{/if}}{{! c }}"
        got = prefill(template, dice="1d6 = 4 (4)")
        assert got == "Roll 1d6 = 4 (4) then {{body}} {{#if body}}x{{/if}}{{! c }}"
        assert render(got, body="go") == "Roll 1d6 = 4 (4) then go x"

    def test_a_malformed_one_is_returned_as_it_is(self) -> None:
        assert prefill("{{#if a}}{{dice}}", dice="d") == "{{#if a}}{{dice}}"


class TestMigrate:
    def test_a_framing_recorded_in_single_braces_reads_in_the_double(self) -> None:
        assert migrate("((OOC: As {name}.))\n{body}") == "((OOC: As {{name}}.))\n{{body}}"

    def test_only_a_framings_names_move(self) -> None:
        assert migrate("{mood} {name}") == "{mood} {{name}}"

    def test_one_holding_a_double_brace_is_current(self) -> None:
        assert migrate("{name} {{body}}") == "{name} {{body}}"

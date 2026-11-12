"""A track's two texts as their columns keep them: a JSON object, read
back as written — and a text that is no JSON object read as an empty
one."""

import pytest

from otaku.store.ops.tracks import _dump, _load


class TestColumnText:
    def test_an_object_reads_back_as_it_was_written(self) -> None:
        state = {
            "scene": 3,
            "cast": ["Мара", "Ilse"],
            "place": {"name": "the gate", "indoors": False},
            "left": None,
        }
        assert _load(_dump(state)) == state

    @pytest.mark.parametrize(
        "text", ["", "not json", '{"scene": ', "[1, 2]", '"scene"', "3", "null"]
    )
    def test_a_text_that_is_no_json_object_reads_as_an_empty_one(self, text: str) -> None:
        assert _load(text) == {}

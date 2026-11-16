"""The one rule both frontends lay the preview out by (`separate`): a
helper line — the summary's header, the pinned messages' — opens
whatever follows it; a run reads as one — of messages, of the summary's history and scene
summaries, of the pinned messages one header heads; every other part
stands apart."""

from itertools import product

from otaku.backend.story.context.services import separate
from otaku.context.prompt import Provenance

HELPERS = (Provenance.HELPER,)
RUNS = {
    (Provenance.MESSAGE, Provenance.MESSAGE),
    (Provenance.HISTORY, Provenance.SCENE),
    (Provenance.SCENE, Provenance.SCENE),
    (Provenance.PINNED_MESSAGE, Provenance.PINNED_MESSAGE),
}


class TestSeparate:
    def test_a_helper_line_opens_whatever_follows_it(self) -> None:
        for helper, after in product(HELPERS, Provenance):
            assert not separate(helper, after), (helper, after)

    def test_a_run_reads_as_one(self) -> None:
        for previous, current in RUNS:
            assert not separate(previous, current), (previous, current)

    def test_every_other_part_stands_apart(self) -> None:
        for previous, current in product(Provenance, Provenance):
            if previous in HELPERS or (previous, current) in RUNS:
                continue
            assert separate(previous, current), (previous, current)

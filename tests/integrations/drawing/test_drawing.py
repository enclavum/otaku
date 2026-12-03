"""Drawing, whatever the engine, tested from its contract.

A picture's shape gives its size at about the area a workflow draws,
each side a multiple of 64, the long side four thirds of the short
(`DrawingAspect.size`). The drawing integration holds one engine per
subsection of its section, each bound to its own — the one it is
founded with where the file has none — and asks one by its name,
refusing a name no engine has. An engine reads a value of its
subsection as written, else its default.
"""

import math

import pytest

from otaku.integrations import Drawing, DrawingAspect, IntegrationConfig, IntegrationError


class TestSize:
    @pytest.mark.parametrize("aspect", list(DrawingAspect))
    @pytest.mark.parametrize("area", [1024 * 1024, 1_000_000, 512 * 512, 1_500_000])
    def test_each_side_is_a_multiple_of_64_near_the_area(
        self, aspect: DrawingAspect, area: int
    ) -> None:
        width, height = aspect.size(area)
        assert width % 64 == 0 and height % 64 == 0
        assert abs(width * height - area) / area < 0.15

    def test_a_square_is_square(self) -> None:
        assert DrawingAspect.SQUARE.size(1024 * 1024) == (1024, 1024)

    def test_a_portrait_stands_and_a_landscape_lies_four_thirds_long(self) -> None:
        width, height = DrawingAspect.PORTRAIT.size(1024 * 1024)
        assert height > width and math.isclose(height / width, 4 / 3, rel_tol=0.1)
        assert DrawingAspect.LANDSCAPE.size(1024 * 1024) == (height, width)

    def test_a_tiny_area_is_never_below_64(self) -> None:
        assert min(DrawingAspect.PORTRAIT.size(10)) >= 64


class TestEngines:
    def test_each_engine_is_founded_where_the_file_has_none(self) -> None:
        drawing = Drawing(Drawing.default_section())
        assert drawing.engines() == ("comfyui",)
        assert drawing.facts("comfyui").problem == ""  # its shipped workflow reads

    def test_an_engine_is_bound_to_its_subsection(self) -> None:
        drawing = Drawing(section(url="http://127.0.0.1:9999", workflow="qwen-fp8"))
        assert drawing.facts("comfyui").references == 3

    def test_a_value_the_subsection_leaves_out_is_its_default(self) -> None:
        assert Drawing(section(url="http://x")).facts("comfyui").references == 4  # klein's

    def test_a_workflow_that_cannot_be_read_says_why_and_draws_nothing(self) -> None:
        facts = Drawing(section(workflow="no-such-workflow.json")).facts("comfyui")
        assert "no-such-workflow.json" in facts.problem and facts.references == 0

    def test_a_name_no_engine_has_is_refused(self) -> None:
        drawing = Drawing(Drawing.default_section())
        with pytest.raises(IntegrationError):
            drawing.facts("drawthings")


def section(**values: str) -> IntegrationConfig:
    """The drawing section with ComfyUI's subsection holding `values` — its
    url among them where given."""
    url = values.pop("url", "")
    return IntegrationConfig(
        "drawing", "", subsections={"comfyui": IntegrationConfig("comfyui", url, values=values)}
    )

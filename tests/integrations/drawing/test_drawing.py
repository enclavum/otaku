"""Drawing, whatever the engine, tested from its contract.

A picture's shape gives its size in its exact ratio — a landscape 16:9,
a portrait 3:4, a square 1:1 — each side a multiple of 16, the size of
those nearest the area a workflow draws (`DrawingAspect.size`). The
drawing hub holds one engine per subsection of its section, each bound
to its own — the one it is founded with where the file has none — and
lists them (`engines`); each engine offers its presets, named by the
engine's id and its own name for one (`presets`), ComfyUI's its shipped
workflows and then the reader's own, named after its file, one the hub
says what it is and takes (`describe`), refusing a name no preset has.
A workflow that cannot be used is still a preset, which says why.
"""

import pytest

from otaku.integrations import DrawingAspect, DrawingHub, IntegrationConfig, IntegrationError

# ComfyUI's presets, its shipped workflows, in the order they are offered.
SHIPPED = ("comfyui/klein", "comfyui/qwen-fp8", "comfyui/qwen-gguf")


class TestSize:
    @pytest.mark.parametrize("area", [1024 * 1024, 1_000_000, 512 * 512, 1_500_000, 10])
    def test_each_shape_keeps_its_exact_ratio_on_sides_of_16(self, area: int) -> None:
        for aspect, (across, up) in [
            (DrawingAspect.LANDSCAPE, (16, 9)),
            (DrawingAspect.PORTRAIT, (3, 4)),
            (DrawingAspect.SQUARE, (1, 1)),
        ]:
            width, height = aspect.size(area)
            assert width % 16 == 0 and height % 16 == 0
            assert width * up == height * across

    def test_at_a_megapixel(self) -> None:
        sizes = [aspect.size(1024 * 1024) for aspect in DrawingAspect]
        assert sizes == [(1024, 1024), (864, 1152), (1280, 720)]

    def test_the_size_is_the_one_nearest_the_area(self) -> None:
        # 1280x720 is 0.92 MP and 1536x864 1.33: a megapixel is nearer the first
        assert DrawingAspect.LANDSCAPE.size(1536 * 1536) == (2048, 1152)
        assert DrawingAspect.PORTRAIT.size(1536 * 1536) == (1344, 1792)

    def test_a_tiny_area_is_the_smallest_size_of_the_ratio(self) -> None:
        assert DrawingAspect.LANDSCAPE.size(10) == (256, 144)
        assert DrawingAspect.PORTRAIT.size(10) == (48, 64)


class TestEngines:
    def test_each_engine_is_founded_where_the_file_has_none(self) -> None:
        assert DrawingHub(DrawingHub.default_section()).engines() == ("comfyui",)


class TestPresets:
    def test_comfyuis_are_its_shipped_workflows(self) -> None:
        assert DrawingHub(DrawingHub.default_section()).presets() == SHIPPED

    def test_one_says_what_it_is_and_takes(self) -> None:
        info = DrawingHub(DrawingHub.default_section()).describe("comfyui/klein")
        assert (info.label, info.engine, info.engine_label) == ("Klein 4B", "comfyui", "ComfyUI")
        assert (info.references, info.issue) == (4, "")

    def test_each_takes_what_its_workflow_does(self) -> None:
        hub = DrawingHub(section(url="http://127.0.0.1:9999"))
        assert hub.describe("comfyui/qwen-fp8").references == 3

    def test_a_shipped_ones_name_in_the_subsection_adds_none(self) -> None:
        assert DrawingHub(section(workflow="klein")).presets() == SHIPPED

    def test_a_workflow_that_cannot_be_read_is_one_more_saying_why(self) -> None:
        hub = DrawingHub(section(workflow="no-such-workflow.json"))
        assert hub.presets() == (*SHIPPED, "comfyui/no-such-workflow")
        info = hub.describe("comfyui/no-such-workflow")
        assert "no-such-workflow.json" in info.issue and info.references == 0

    @pytest.mark.parametrize("name", ["comfyui/nope", "drawthings/klein", "comfyui", ""])
    def test_a_name_no_preset_has_is_refused(self, name: str) -> None:
        with pytest.raises(IntegrationError):
            DrawingHub(DrawingHub.default_section()).describe(name)


def section(**values: str) -> IntegrationConfig:
    """The drawing section with ComfyUI's subsection holding `values` — its
    url among them where given."""
    url = values.pop("url", "")
    return IntegrationConfig(
        "drawing", "", subsections={"comfyui": IntegrationConfig("comfyui", url, values=values)}
    )

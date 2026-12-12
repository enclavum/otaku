"""A workflow its reader saved in ComfyUI, tested from the module's
contract.

A saved workflow is read in the API format as it is, or in the editor's
format turned into it over the node definitions — read only then — and
its slots found; one that cannot be drawn with says why, under its label,
the path without its extension. As a drawing model it takes as many
reference pictures as it has reference nodes, a negative prompt, a size
and a seed where it has their slots, and one that cannot be drawn with
takes nothing and says why.
"""

from typing import Any

from otaku.providers.clients.comfyui.workflow import Workflow, label_of

# The smallest workflow that draws: a checkpoint, two prompts, a size, a
# sampler with its seed, and the picture saved.
API: dict[str, Any] = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "m.safetensors"}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "a cat", "clip": ["1", 1]}},
    "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry", "clip": ["1", 1]}},
    "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512}},
    "5": {
        "class_type": "KSampler",
        "inputs": {
            "model": ["1", 0],
            "positive": ["2", 0],
            "negative": ["3", 0],
            "latent_image": ["4", 0],
            "seed": 1,
            "cfg": 7.0,
        },
    },
    "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
    "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0]}},
}
# One reference picture fed to the positive prompt.
WITH_REFERENCE: dict[str, Any] = {
    **API,
    "8": {"class_type": "LoadImage", "inputs": {"image": "old.png"}},
    "9": {"class_type": "VAEEncode", "inputs": {"pixels": ["8", 0], "vae": ["1", 2]}},
    "10": {
        "class_type": "ReferenceLatent",
        "inputs": {"conditioning": ["2", 0], "latent": ["9", 0]},
    },
    "5": {**API["5"], "inputs": {**API["5"]["inputs"], "positive": ["10", 0]}},
}


# A workflow of one node, and the definitions that carry it over.
_SAVES_ONLY: dict[str, Any] = {
    "nodes": [{"id": 1, "type": "SaveImage", "mode": 0, "widgets_values": ["otaku"]}],
    "links": [],
}
_SAVE_IMAGE: dict[str, Any] = {
    "SaveImage": {"input": {"required": {"filename_prefix": ["STRING"]}}}
}


class TestRead:
    def test_the_api_format_is_read_as_it_is_no_definitions_asked(self) -> None:
        workflow = Workflow.read("folder/cat.json", API, _never_asked)
        assert workflow.graph == API
        assert workflow.slots is not None and workflow.issue == ""
        assert workflow.slots.output == "7"

    def test_the_editors_format_is_turned_into_it_over_the_definitions(self) -> None:
        saved = {
            "nodes": [
                {"id": 1, "type": "SaveImage", "mode": 0, "widgets_values": ["otaku"]},
            ],
            "links": [],
        }
        asked: list[bool] = []

        def definitions(*, fresh: bool = False) -> dict[str, Any]:
            asked.append(fresh)
            return {"SaveImage": {"input": {"required": {"filename_prefix": ["STRING"]}}}}

        workflow = Workflow.read("cat.json", saved, definitions)
        # carried over by the kept definitions: none asked afresh
        assert asked == [False]
        # read and converted, but no sampler: it cannot be drawn with
        assert workflow.slots is None and workflow.issue.startswith("cat cannot be used: ")

    def test_a_node_comfyui_has_not_makes_it_unusable_saying_so(self) -> None:
        saved = {"nodes": [{"id": 3, "type": "Gone", "mode": 0}], "links": []}
        workflow = Workflow.read("cat.json", saved, _knowing())
        assert workflow.slots is None
        assert workflow.issue.startswith("cat cannot be used: ") and "'Gone'" in workflow.issue

    def test_a_node_the_kept_definitions_lack_is_looked_for_in_fresh_ones(self) -> None:
        asked: list[bool] = []

        def definitions(*, fresh: bool = False) -> dict[str, Any]:
            # the node installed, or its drive mounted, since the kept ones were read
            asked.append(fresh)
            return _SAVE_IMAGE if fresh else {}

        workflow = Workflow.read("cat.json", _SAVES_ONLY, definitions)
        assert asked == [False, True]
        # carried over this time — only the missing sampler stands in its way
        assert "'SaveImage'" not in workflow.issue

    def test_fresh_definitions_lacking_it_too_leave_it_unusable(self) -> None:
        workflow = Workflow.read("cat.json", _SAVES_ONLY, _knowing())
        assert workflow.slots is None and "'SaveImage'" in workflow.issue

    def test_what_is_no_workflow_cannot_be_used(self) -> None:
        for saved in ([], "text", None, {}):
            workflow = Workflow.read("x.json", saved, _never_asked)
            assert workflow.slots is None and workflow.issue.startswith("x cannot be used: ")


class TestLabel:
    def test_is_the_path_without_its_extension(self) -> None:
        assert label_of("portraits/klein.json") == "portraits/klein"
        assert Workflow.unusable("a.json", "why").label == "a"


class TestDescribe:
    def test_takes_what_its_slots_say(self) -> None:
        info = Workflow.read("cat.json", WITH_REFERENCE, _never_asked).describe()
        assert (info.name, info.label, info.issue) == ("cat.json", "cat", "")
        assert info.references == 1
        assert info.can_take_negative_prompt and info.can_set_size and info.can_set_seed

    def test_without_a_reference_node_it_takes_none(self) -> None:
        assert Workflow.read("cat.json", API, _never_asked).describe().references == 0

    def test_one_that_cannot_be_drawn_with_takes_nothing_and_says_why(self) -> None:
        info = Workflow.unusable("cat.json", "it is broken").describe()
        assert info.issue == "cat cannot be used: it is broken"
        assert info.references == 0
        assert not (info.can_take_negative_prompt or info.can_set_size or info.can_set_seed)


def _never_asked(*, fresh: bool = False) -> dict[str, Any]:
    raise AssertionError("the definitions are read only for the editor's format")


def _knowing(**definitions: Any) -> Any:
    """A definitions reader answering `definitions`, kept or fresh alike."""
    return lambda *, fresh=False: dict(definitions)

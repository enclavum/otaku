"""A ComfyUI workflow as otaku reads it, tested from the module's contract.

Any workflow in ComfyUI's API format has its slots found by structure
(`find_slots`) — the output, a SaveImage, else a PreviewImage; the sampler
feeding it, the first pass's where there are two; the positive and the
negative prompt, followed from the sampler's — or its guider's —
conditioning to the text encoder, a negative prompt zeroed or drawn at a
CFG of 1 counting as none; the size's nodes; the seed, the sampler's or
its noise node's; the model's loader; and the references, the LoadImage
nodes — a node titled with otaku's word overriding what structure finds.
One that is no API-format workflow, or has no output, sampler or positive
prompt, is refused with why. A workflow is filled for one picture on a
copy (`fill`), its size its first size node's (`area_of`), and the
reference branches it is not sent pruned (`prune`): an input linked to a
removed node dropped where its node takes it as optional, the node
removed where it is required — refused where the output or the sampler
would go. The shipped workflows are read as any other.
"""

import copy
import json
from importlib.resources import files
from typing import Any

import pytest

from otaku.integrations.drawing.comfyui.workflow import (
    Slot,
    WorkflowError,
    area_of,
    fill,
    find_slots,
    prune,
)

# A classic workflow: a checkpoint, two prompts, an empty latent, a
# KSampler, and a reference picture fed to the positive conditioning by an
# input its node takes as optional.
CLASSIC: dict[str, Any] = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "model.safetensors"}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "a cat", "clip": ["1", 1]}},
    "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry", "clip": ["1", 1]}},
    "4": {
        "class_type": "EmptyLatentImage",
        "inputs": {"width": 1024, "height": 1024, "batch_size": 1},
    },
    "5": {"class_type": "LoadImage", "inputs": {"image": "old.png"}},
    "6": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["1", 2]}},
    "7": {
        "class_type": "ReferenceLatent",
        "inputs": {"conditioning": ["2", 0], "latent": ["6", 0]},
    },
    "8": {
        "class_type": "KSampler",
        "inputs": {
            "model": ["1", 0],
            "positive": ["7", 0],
            "negative": ["3", 0],
            "latent_image": ["4", 0],
            "seed": 1,
            "cfg": 7.0,
        },
    },
    "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["1", 2]}},
    "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0]}},
}
# What a class takes as optional, as ComfyUI says.
OPTIONAL = {"ReferenceLatent": {"latent"}}
SHIPPED = files("otaku.integrations.drawing.comfyui") / "workflows"


class TestFindSlots:
    def test_the_structure_says_where_each_value_goes(self) -> None:
        slots = find_slots(CLASSIC)
        assert (slots.output, slots.sampler) == ("10", "8")
        assert slots.positive_prompt == Slot("2", ("text",))
        assert slots.negative_prompt == Slot("3", ("text",))
        assert slots.seed == Slot("8", ("seed",))
        assert slots.sizes == ("4",)
        assert slots.model == Slot("1", ("ckpt_name",))
        assert slots.references == ("5",)

    def test_a_preview_stands_for_a_missing_save(self) -> None:
        flow = copy.deepcopy(CLASSIC)
        flow["10"]["class_type"] = "PreviewImage"
        assert find_slots(flow).output == "10"

    def test_a_zeroed_negative_prompt_is_none(self) -> None:
        flow = copy.deepcopy(CLASSIC)
        flow["11"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["2", 0]}}
        flow["8"]["inputs"]["negative"] = ["11", 0]
        assert find_slots(flow).negative_prompt is None

    def test_a_negative_prompt_drawn_at_a_cfg_of_one_is_none(self) -> None:
        flow = copy.deepcopy(CLASSIC)
        flow["8"]["inputs"]["cfg"] = 1
        assert find_slots(flow).negative_prompt is None

    def test_a_guided_samplers_prompts_and_noise_seed_are_its_guiders_and_noise_nodes(
        self,
    ) -> None:
        flow = copy.deepcopy(CLASSIC)
        flow["11"] = {
            "class_type": "CFGGuider",
            "inputs": {"model": ["1", 0], "positive": ["7", 0], "negative": ["3", 0], "cfg": 4},
        }
        flow["12"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": 5}}
        flow["8"] = {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {"guider": ["11", 0], "noise": ["12", 0], "latent_image": ["4", 0]},
        }
        slots = find_slots(flow)
        assert slots.positive_prompt == Slot("2", ("text",))
        assert slots.negative_prompt == Slot("3", ("text",))
        assert slots.seed == Slot("12", ("noise_seed",))
        assert slots.model == Slot("1", ("ckpt_name",))

    def test_a_title_with_otakus_word_overrides_the_structure(self) -> None:
        flow = copy.deepcopy(CLASSIC)
        flow["13"] = {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": "", "clip": ["1", 1]},
            "_meta": {"title": "Otaku  Positive   Prompt"},
        }
        assert find_slots(flow).positive_prompt == Slot("13", ("text",))

    def test_references_titled_by_number_come_in_that_order(self) -> None:
        flow = copy.deepcopy(CLASSIC)
        flow["14"] = {"class_type": "LoadImage", "inputs": {"image": "b.png"}}
        flow["5"]["_meta"] = {"title": "otaku reference 2"}
        flow["14"]["_meta"] = {"title": "otaku reference 1"}
        assert find_slots(flow).references == ("14", "5")

    def test_untitled_references_are_every_load_image_in_order(self) -> None:
        flow = copy.deepcopy(CLASSIC)
        flow["14"] = {"class_type": "LoadImage", "inputs": {"image": "b.png"}}
        assert find_slots(flow).references == ("5", "14")

    @pytest.mark.parametrize(
        "workflow",
        [
            {},
            [],
            "text",
            {"1": {"inputs": {}}},
            {"1": {"class_type": "SaveImage", "inputs": "x"}},
        ],
    )
    def test_what_is_no_api_format_workflow_is_refused(self, workflow: object) -> None:
        with pytest.raises(WorkflowError):
            find_slots(workflow)

    def test_the_editors_format_is_refused_saying_how_to_export(self) -> None:
        with pytest.raises(WorkflowError, match="Export"):
            find_slots({"nodes": [], "links": []})

    def test_one_without_an_output_a_sampler_or_a_prompt_is_refused(self) -> None:
        no_output = {k: v for k, v in CLASSIC.items() if k != "10"}
        no_sampler = copy.deepcopy(CLASSIC)
        no_sampler["9"]["inputs"]["samples"] = ["4", 0]
        no_prompt = copy.deepcopy(CLASSIC)
        no_prompt["8"]["inputs"]["positive"] = ["1", 0]
        for workflow in (no_output, no_sampler, no_prompt):
            with pytest.raises(WorkflowError):
                find_slots(workflow)


class TestFill:
    def test_a_copy_is_filled_for_one_picture(self) -> None:
        before = copy.deepcopy(CLASSIC)
        flow = filled(CLASSIC)
        assert before == CLASSIC  # the workflow given is untouched
        assert flow["2"]["inputs"]["text"] == "Mara on the stairs."
        assert flow["3"]["inputs"]["text"] == "ugly"
        assert flow["8"]["inputs"]["seed"] == 42
        assert (flow["4"]["inputs"]["width"], flow["4"]["inputs"]["height"]) == (768, 1024)
        assert flow["1"]["inputs"]["ckpt_name"] == "other.safetensors"
        assert flow["5"]["inputs"]["image"] == "otaku-a.png"

    def test_what_is_not_given_keeps_the_workflows_own(self) -> None:
        flow = filled(CLASSIC, negative_prompt="", size=None, model="", references=())
        assert flow["3"]["inputs"]["text"] == "blurry"
        assert (flow["4"]["inputs"]["width"], flow["4"]["inputs"]["height"]) == (1024, 1024)
        assert flow["1"]["inputs"]["ckpt_name"] == "model.safetensors"
        assert flow["5"]["inputs"]["image"] == "old.png"

    def test_the_area_is_the_first_size_nodes(self) -> None:
        assert area_of(CLASSIC, find_slots(CLASSIC)) == 1024 * 1024
        flow = {k: v for k, v in CLASSIC.items() if k != "4"}
        flow["8"] = {**CLASSIC["8"], "inputs": {**CLASSIC["8"]["inputs"], "latent_image": ["6", 0]}}
        assert area_of(flow, find_slots(flow)) is None


class TestPrune:
    def test_a_reference_not_sent_takes_its_branch_and_an_optional_input_with_it(self) -> None:
        pruned = prune(CLASSIC, find_slots(CLASSIC), ("5",), is_optional)
        assert "5" not in pruned and "6" not in pruned  # the encoder requires its picture
        assert pruned["7"]["inputs"] == {"conditioning": ["2", 0]}  # the latent was optional
        assert "5" in CLASSIC and "latent" in CLASSIC["7"]["inputs"]  # a copy

    def test_a_required_input_takes_its_node_down_the_line(self) -> None:
        with pytest.raises(WorkflowError):
            prune(CLASSIC, find_slots(CLASSIC), ("5",), never_optional)  # the sampler would go

    def test_nothing_to_prune_is_the_workflow_as_it_was(self) -> None:
        assert prune(CLASSIC, find_slots(CLASSIC), (), is_optional) == CLASSIC


class TestShippedWorkflows:
    @pytest.mark.parametrize(
        ("name", "references"), [("klein", 4), ("qwen-fp8", 3), ("qwen-gguf", 3)]
    )
    def test_each_is_read_as_any_other(self, name: str, references: int) -> None:
        flow = json.loads((SHIPPED / f"{name}.json").read_text(encoding="utf-8"))
        slots = find_slots(flow)
        assert len(slots.references) == references
        assert slots.seed is not None and slots.sizes and slots.model is not None

    @pytest.mark.parametrize("name", ["klein", "qwen-fp8", "qwen-gguf"])
    def test_each_draws_with_no_reference_at_all(self, name: str) -> None:
        flow = json.loads((SHIPPED / f"{name}.json").read_text(encoding="utf-8"))
        slots = find_slots(flow)
        pruned = prune(flow, slots, slots.references, comfyui_optional)
        assert slots.output in pruned and slots.sampler in pruned
        assert not any(node["class_type"] == "LoadImage" for node in pruned.values())


def filled(workflow: dict[str, Any], **given: Any) -> dict[str, Any]:
    """`workflow` filled for one portrait picture, `given` laid over it."""
    values: dict[str, Any] = {
        "positive_prompt": "Mara on the stairs.",
        "negative_prompt": "ugly",
        "seed": 42,
        "size": (768, 1024),
        "model": "other.safetensors",
        "references": ("otaku-a.png",),
        **given,
    }
    return fill(workflow, find_slots(workflow), **values)


def is_optional(class_type: str, name: str) -> bool:
    return name in OPTIONAL.get(class_type, set())


def never_optional(class_type: str, name: str) -> bool:
    return False


def comfyui_optional(class_type: str, name: str) -> bool:
    """What ComfyUI takes as optional of the shipped workflows' classes."""
    taken = {
        "ReferenceLatent": {"latent"},
        "TextEncodeQwenImageEditPlus": {"image1", "image2", "image3", "vae"},
        "CLIPLoader": {"device"},
    }
    return name in taken.get(class_type, set())

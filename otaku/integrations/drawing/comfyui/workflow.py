"""A ComfyUI workflow as otaku reads it: any workflow in ComfyUI's API
format — node ids to `class_type`, `inputs` (a value, or a link
`[node id, output]`) and `_meta.title` — its slots found by STRUCTURE
(`find_slots`), a node's title overriding ("otaku positive prompt",
"otaku negative prompt", "otaku reference 2"), then filled for one
picture (`fill`) and the reference branches it is not sent pruned
(`prune`). Pure: no file, no network.

The structure read: the output, a SaveImage (else a PreviewImage); the
sampler feeding it; the positive and the negative prompt, followed from
the sampler's — or its guider's — `positive` and `negative` inputs
through conditioning nodes to the text encoder, a negative prompt zeroed
or drawn at a CFG of 1 counting as none; the size, the nodes with a
width and a height the sampler's latent and sigmas come from; the seed,
the sampler's or its noise node's; the model, the loader its model comes
from; and the references, the LoadImage nodes."""

import copy
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, TypeGuard

Workflow = dict[str, dict[str, Any]]

TITLE_WORD = "otaku"  # every title otaku reads begins with it
_SAMPLERS = ("KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced")
_OUTPUTS = ("SaveImage", "PreviewImage")
_REFERENCES = ("LoadImage",)
_ZEROING = ("ConditioningZeroOut",)
_TEXT_INPUTS = ("text", "prompt", "text_g", "text_l", "clip_l", "t5xxl")
_SEED_INPUTS = ("seed", "noise_seed")
_MODEL_INPUTS = ("unet_name", "ckpt_name")
# Inputs a conditioning is never followed through: what feeds an encoder
# or a reference, not the conditioning it passes on.
_NOT_CONDITIONING = ("clip", "vae", "model", "latent", "pixels", "image", "samples", "mask")
# Inputs a size is never followed through: a picture's own size is not
# the one drawn.
_NOT_SIZE = ("pixels", "image", "vae", "model", "clip")
_REFERENCE_TITLE = re.compile(rf"{TITLE_WORD} reference (\d+)")


class WorkflowError(ValueError):
    """The workflow cannot be read or drawn with; the message says why."""


@dataclass(frozen=True)
class Slot:
    """Where a value goes: a node and the inputs it fills."""

    node: str
    inputs: tuple[str, ...]


@dataclass(frozen=True)
class Slots:
    """A workflow's slots: the node whose picture is the answer, the
    sampler, the positive prompt, and — where the workflow has them —
    the negative prompt, the seed, the size's nodes, the model's file
    and the reference pictures' nodes, in the order pictures are
    given."""

    output: str
    sampler: str
    positive_prompt: Slot
    negative_prompt: Slot | None
    seed: Slot | None
    sizes: tuple[str, ...]
    model: Slot | None
    references: tuple[str, ...]


def find_slots(workflow: object) -> Slots:
    """The workflow's slots. Raises WorkflowError for a workflow that is
    not in the API format, or has no output, sampler or positive prompt
    found."""
    flow = _validate_workflow(workflow)
    titled = _index_titles(flow)
    output = titled.get(f"{TITLE_WORD} output") or _first(flow, _OUTPUTS)
    if output is None:
        raise WorkflowError("it saves no picture: it has no SaveImage node")
    sampler = _sampler(flow, output)
    if sampler is None:
        raise WorkflowError("no sampler is found before its SaveImage node")
    positive_link, negative_link = _conditionings(flow, sampler)
    positive_prompt = _text_slot(flow, titled.get(f"{TITLE_WORD} positive prompt")) or _encoder(
        flow, positive_link
    )
    if positive_prompt is None:
        raise WorkflowError(
            "where the positive prompt goes is not found: title its text node "
            f'"{TITLE_WORD} positive prompt"'
        )
    negative_prompt = _text_slot(flow, titled.get(f"{TITLE_WORD} negative prompt")) or _encoder(
        flow, negative_link
    )
    if negative_prompt is not None and (
        negative_prompt.node == positive_prompt.node or _is_unguided(flow, sampler)
    ):
        negative_prompt = None
    return Slots(
        output=output,
        sampler=sampler,
        positive_prompt=positive_prompt,
        negative_prompt=negative_prompt,
        seed=_input_slot(flow, titled.get(f"{TITLE_WORD} seed"), _SEED_INPUTS)
        or _seed(flow, sampler),
        sizes=_sizes(flow, sampler, titled.get(f"{TITLE_WORD} size")),
        model=_input_slot(flow, titled.get(f"{TITLE_WORD} model"), _MODEL_INPUTS)
        or _model(flow, sampler),
        references=_references(flow, titled),
    )


def area_of(workflow: Workflow, slots: Slots) -> int | None:
    """The pixels the workflow draws as written — its first size node's
    width by height; None where it has no size."""
    for node in slots.sizes:
        inputs = workflow[node]["inputs"]
        return int(inputs["width"]) * int(inputs["height"])
    return None


def fill(
    workflow: Workflow,
    slots: Slots,
    *,
    positive_prompt: str,
    negative_prompt: str,
    seed: int,
    size: tuple[int, int] | None,
    model: str,
    references: tuple[str, ...],
) -> Workflow:
    """A copy of `workflow` filled for one picture: the positive prompt;
    the negative prompt, where one is given (the workflow's own kept
    otherwise); the seed; the size, where given; the model's file, where
    one is named; and the reference nodes, the first ones each given a
    picture's name as ComfyUI keeps it. Pruning the rest is `prune`'s."""
    flow = copy.deepcopy(workflow)
    _set(flow, slots.positive_prompt, positive_prompt)
    if slots.negative_prompt is not None and negative_prompt:
        _set(flow, slots.negative_prompt, negative_prompt)
    if slots.seed is not None:
        _set(flow, slots.seed, seed)
    if size is not None:
        for node in slots.sizes:
            flow[node]["inputs"]["width"], flow[node]["inputs"]["height"] = size
    if slots.model is not None and model:
        _set(flow, slots.model, model)
    for node, name in zip(slots.references, references, strict=False):
        flow[node]["inputs"]["image"] = name
    return flow


def prune(
    workflow: Workflow,
    slots: Slots,
    unused: tuple[str, ...],
    is_optional: Callable[[str, str], bool],
) -> Workflow:
    """A copy of `workflow` without the reference nodes `unused`, nor what
    can no longer run without them: an input linked to a removed node is
    dropped where its node takes it as optional (`is_optional`, a class
    and an input), and its node removed where it is required. Raises
    WorkflowError where the output or the sampler would go."""
    flow = copy.deepcopy(workflow)
    removed = set(unused)
    changed = True
    while changed:
        changed = False
        for node_id, node in flow.items():
            if node_id in removed:
                continue
            for name, value in list(node["inputs"].items()):
                if not (_is_link(value) and str(value[0]) in removed):
                    continue
                if is_optional(node["class_type"], name):
                    del node["inputs"][name]
                else:
                    removed.add(node_id)
                    changed = True
                    break
    if slots.output in removed or slots.sampler in removed:
        raise WorkflowError(
            f"it takes exactly {len(slots.references)} reference pictures, "
            f"and {len(slots.references) - len(unused)} were given"
        )
    return {node_id: node for node_id, node in flow.items() if node_id not in removed}


# ---------- reading the structure ----------


def _validate_workflow(workflow: object) -> Workflow:
    """`workflow` as an API-format workflow. Raises WorkflowError."""
    if isinstance(workflow, dict) and "nodes" in workflow and "links" in workflow:
        raise WorkflowError(
            "it is in ComfyUI's editor format: save it from ComfyUI with Export (API)"
        )
    if not isinstance(workflow, dict) or not workflow:
        raise WorkflowError("it is not a ComfyUI workflow in the API format")
    for node in workflow.values():
        if not (
            isinstance(node, dict)
            and isinstance(node.get("class_type"), str)
            and isinstance(node.get("inputs"), dict)
        ):
            raise WorkflowError("it is not a ComfyUI workflow in the API format")
    return {str(node_id): node for node_id, node in workflow.items()}


def _index_titles(flow: Workflow) -> dict[str, str]:
    """The nodes titled with otaku's word, by their title in lower case
    and single-spaced."""
    titled: dict[str, str] = {}
    for node_id in _in_order(flow):
        meta = flow[node_id].get("_meta")
        title = meta.get("title") if isinstance(meta, dict) else None
        if isinstance(title, str):
            key = " ".join(title.lower().split())
            if key.startswith(f"{TITLE_WORD} "):
                titled.setdefault(key, node_id)
    return titled


def _first(flow: Workflow, classes: tuple[str, ...]) -> str | None:
    """The first node of the first class of `classes` the workflow has."""
    for class_type in classes:
        for node_id in _in_order(flow):
            if flow[node_id]["class_type"] == class_type:
                return node_id
    return None


def _sampler(flow: Workflow, output: str) -> str | None:
    """The sampler the output's picture comes from: of those before it,
    the one drawing from an empty latent — a first pass, where there are
    two — else the nearest."""
    samplers = [n for n in _upstream(flow, output) if flow[n]["class_type"] in _SAMPLERS]
    for sampler in samplers:
        if any(
            flow[n]["class_type"].startswith("Empty")
            for n in _upstream(flow, sampler, only=("latent_image",))
        ):
            return sampler
    return samplers[0] if samplers else None


def _conditionings(flow: Workflow, sampler: str) -> tuple[object, object]:
    """The links the sampler's `positive` and `negative` inputs come in by
    — through its guider, for a custom sampler; None for one it has
    not."""
    inputs = flow[sampler]["inputs"]
    guider = inputs.get("guider")
    if _is_link(guider):
        guider_inputs = flow[str(guider[0])]["inputs"]
        positive_link = guider_inputs.get("positive", guider_inputs.get("conditioning"))
        return positive_link, guider_inputs.get("negative")
    return inputs.get("positive"), inputs.get("negative")


def _is_unguided(flow: Workflow, sampler: str) -> bool:
    """Whether the sampler — or its guider — draws at a CFG of 1 or less,
    where the negative prompt is not read at all."""
    inputs = flow[sampler]["inputs"]
    guider = inputs.get("guider")
    if _is_link(guider):
        inputs = flow[str(guider[0])]["inputs"]
    cfg = inputs.get("cfg")
    return isinstance(cfg, int | float) and not isinstance(cfg, bool) and cfg <= 1.0


def _encoder(flow: Workflow, link: object, seen: frozenset[str] = frozenset()) -> Slot | None:
    """The text encoder a conditioning comes from: a node with text and a
    clip, reached through the conditioning's nodes; None where none is,
    or the conditioning is zeroed on the way."""
    if not _is_link(link):
        return None
    node_id = str(link[0])
    node = flow.get(node_id)
    if node is None or node_id in seen or node["class_type"] in _ZEROING:
        return None
    texts = tuple(name for name in _TEXT_INPUTS if isinstance(node["inputs"].get(name), str))
    if texts and "clip" in node["inputs"]:
        return Slot(node_id, texts)
    names = sorted(
        (n for n in node["inputs"] if n not in _NOT_CONDITIONING),
        key=lambda n: not n.startswith("conditioning"),
    )
    for name in names:
        found = _encoder(flow, node["inputs"][name], seen | {node_id})
        if found is not None:
            return found
    return None


def _seed(flow: Workflow, sampler: str) -> Slot | None:
    """The seed the sampler draws its noise with: its own, or its noise
    node's."""
    inputs = flow[sampler]["inputs"]
    noise = inputs.get("noise")
    node = str(noise[0]) if _is_link(noise) else sampler
    return _input_slot(flow, node, _SEED_INPUTS)


def _sizes(flow: Workflow, sampler: str, titled: str | None) -> tuple[str, ...]:
    """The nodes whose width and height are the picture's: the titled
    one, else those the sampler's latent and sigmas come from, never
    through a picture."""
    if titled is not None:
        return (titled,) if _has_size(flow[titled]) else ()
    found = _upstream(flow, sampler, only=("latent_image", "sigmas"), avoid=_NOT_SIZE)
    return tuple(n for n in found if _has_size(flow[n]))


def _model(flow: Workflow, sampler: str) -> Slot | None:
    """The diffusion model's file: the loader the sampler's model — or
    its guider's — comes from."""
    inputs = flow[sampler]["inputs"]
    start = sampler
    guider = inputs.get("guider")
    if "model" not in inputs and _is_link(guider):
        start = str(guider[0])
    for node in _upstream(flow, start, only=("model",), through=("model",)):
        slot = _input_slot(flow, node, _MODEL_INPUTS)
        if slot is not None:
            return slot
    return None


def _references(flow: Workflow, titled: Mapping[str, str]) -> tuple[str, ...]:
    """The reference pictures' nodes in the order pictures are given: the
    titled ones by their number where any is titled, else every
    LoadImage node."""
    numbered = sorted(
        (int(match.group(1)), node)
        for title, node in titled.items()
        if (match := _REFERENCE_TITLE.fullmatch(title))
    )
    if numbered:
        return tuple(node for _, node in numbered)
    return tuple(n for n in _in_order(flow) if flow[n]["class_type"] in _REFERENCES)


def _text_slot(flow: Workflow, node: str | None) -> Slot | None:
    """The text inputs of a titled node; None where it is not one, or has
    no text."""
    if node is None:
        return None
    texts = tuple(name for name in _TEXT_INPUTS if isinstance(flow[node]["inputs"].get(name), str))
    return Slot(node, texts) if texts else None


def _input_slot(flow: Workflow, node: str | None, names: tuple[str, ...]) -> Slot | None:
    """The first of `names` the node holds as a value, not a link."""
    if node is None:
        return None
    for name in names:
        if name in flow[node]["inputs"] and not _is_link(flow[node]["inputs"][name]):
            return Slot(node, (name,))
    return None


def _upstream(
    flow: Workflow,
    start: str,
    *,
    only: tuple[str, ...] = (),
    through: tuple[str, ...] = (),
    avoid: tuple[str, ...] = (),
) -> list[str]:
    """The nodes before `start`, nearest first: from `start` by its inputs
    `only` (every input where none), then by `through` (every input but
    `avoid` where none)."""
    found: list[str] = []
    queue: list[tuple[str, tuple[str, ...]]] = [(start, only)]
    seen = {start}
    while queue:
        node_id, names = queue.pop(0)
        for name, value in flow[node_id]["inputs"].items():
            if names and name not in names:
                continue
            if name in avoid or not _is_link(value):
                continue
            upstream = str(value[0])
            if upstream in flow and upstream not in seen:
                seen.add(upstream)
                found.append(upstream)
                queue.append((upstream, through))
    return found


def _has_size(node: dict[str, Any]) -> bool:
    inputs = node["inputs"]
    return isinstance(inputs.get("width"), int) and isinstance(inputs.get("height"), int)


def _set(flow: Workflow, slot: Slot, value: object) -> None:
    for name in slot.inputs:
        flow[slot.node]["inputs"][name] = value


def _is_link(value: object) -> TypeGuard[list[Any]]:
    """Whether an input's value is a link to another node's output."""
    return isinstance(value, list) and len(value) == 2 and isinstance(value[1], int)


def _in_order(flow: Workflow) -> Iterator[str]:
    """The node ids in their natural order: numbers by value, then the
    rest by name."""
    return iter(sorted(flow, key=lambda n: (0, int(n), "") if n.isdigit() else (1, 0, n)))

"""A ComfyUI workflow as its editor saves it, turned into the API format
`/prompt` takes (`convert_to_api`) — what the editor itself does when its
reader presses Run, which ComfyUI's server has no call for. Pure: the saved
workflow and the node definitions ComfyUI publishes (`/object_info`) in,
the API graph and what could not be carried over out.

The editor keeps a node's settings as a bare list (`widgets_values`) in the
order its definition lays its widget inputs out — a dynamic combo's chosen
option adding its own inputs after it, named `<combo>.<input>` — with values
of its own mixed in: what to do with a seed after a run (after every input
declaring `control_after_generate`, and every one named a seed) and an
upload button's (after a choice declaring one). A node an editor saved by
name as well (`widgets_values_named`) is read by name alone, as the editor
restores it: a widget not named there keeps its initial value. A list value
is wrapped so the API does not read it as a wire, a curve in the typed
wrapper the editor gives it; an empty one is not sent, nor a view the
editor keeps for itself (a camera angle's). A custom combo sends the
options its reader wrote and the chosen one's place among them. Wires are
listed apart (`links`) and turned into the API's `[node id, output]`,
followed through what the API has no node for: reroutes, primitives (whose
value becomes the literal) and bypassed nodes (passed through to their input
of the same type — a slot of several, `IMAGE,MASK`, matching any of them) —
a muted node's wire dropped, the widget's own value kept
where there is one. Notes are left out. Subgraphs are flattened first, their
nodes named `<instance>:<inner id>`, the values an instance promotes laid on
its inner nodes; a bypassed or muted instance is passed around whole.

Held against ComfyUI's own conversion by `scenarios/integrations` on its
latest release: every node type and every template it ships.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from typing import Any

from otaku.providers.clients.comfyui.graph import Graph

Link = tuple[Any, Any, Any, Any, Any]  # origin, its output, target, its input, the type

# Inputs set in the editor rather than wired, by their type.
_WIDGET_TYPES = frozenset({"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"})
_DYNAMIC_COMBO = "COMFY_DYNAMICCOMBO_V3"
# Inputs the editor fills itself as it queues — a 3D view, a webcam — which
# nothing outside it can.
_QUEUE_TIME = frozenset({"LOAD_3D", "LOAD_3D_ANIMATION", "WEBCAM", "PREVIEW_3D", "AUDIO_RECORD"})
# Views the editor sends as the same empty value whatever they show.
_VIEWS: dict[str, Any] = {"IMAGECOMPARE": ["", ""]}
# Views it saves and never sends, by the widget type an input declares.
_UNSENT = frozenset({"CAMERA_ANGLE_VIEW"})
# Values it sends in a typed wrapper, by their type.
_TYPED = frozenset({"CURVE"})
# The combo whose options its reader writes: the editor saves the choice,
# its place among them, then each option (`option1`…), and sends them all.
_CUSTOM_COMBO = "CustomCombo"
# Inputs the editor gives a seed's control whatever their definition says.
_SEEDS = frozenset({"seed", "noise_seed"})
_CONTROL = "control_after_generate"
_CONTROLS = frozenset({"fixed", "increment", "decrement", "randomize"})
_UPLOADS = ("image_upload", "video_upload", "audio_upload", "file_upload")
# What the editor's upload buttons save as their value.
_BUTTONS = frozenset(
    {"image", "video", "audio", "file", "upload", "upload3dmodel", "uploadExtraResources", "clear"}
)
# The editor's nodes the API has none of.
_VIRTUAL = frozenset({"Note", "MarkdownNote", "Reroute", "PrimitiveNode"})
_MUTED = 2
_BYPASSED = 4
# A subgraph's inner side of its inputs and outputs, as its links name them.
_SUBGRAPH_INPUT = -10
_SUBGRAPH_OUTPUT = -20
_NESTING = 16  # the deepest subgraphs are flattened
_MISSING = object()


class _Values:
    """A node's saved widget values, read in order."""

    def __init__(self, saved: list[Any]) -> None:
        self.saved = saved
        self.at = 0

    def take(self) -> Any:
        value = self.peek()
        self.at += 1
        return value

    def peek(self) -> Any:
        return self.saved[self.at] if self.at < len(self.saved) else _MISSING


def convert_to_api(
    workflow: dict[str, Any], object_info: dict[str, Any]
) -> tuple[Graph, list[str]]:
    """The API graph of `workflow`, saved by ComfyUI's editor, read with the
    node definitions `object_info` — and a sentence for each thing that
    could not be carried over: the kinds of node ComfyUI does not list,
    in one, first; a node only its editor can fill."""
    nodes, links = _flatten(workflow)
    by_id = {str(node["id"]): node for node in nodes}
    graph: Graph = {}
    problems: list[str] = []
    missing_types: dict[str, list[str]] = {}
    for node_id, node in by_id.items():
        class_type = node.get("type")
        if class_type in _VIRTUAL or node.get("mode") in (_MUTED, _BYPASSED):
            continue
        info = object_info.get(str(class_type))
        if info is None:
            missing_types.setdefault(str(class_type), []).append(node_id)
            continue
        inputs, queued = _read_widgets(node, info)
        if queued:
            problems.append(f"node {node_id} ({class_type}): only ComfyUI's editor fills {queued}")
        own_choice = inputs.get("choice")
        for slot in node.get("inputs") or []:
            link = slot.get("link")
            if link is None:
                continue
            source = _resolve(link, by_id, links)
            if source is _MISSING:
                # a wire from a muted node, or a dead end: a widget keeps its own value
                if slot.get("widget") is None:
                    inputs.pop(slot["name"], None)
                continue
            inputs[slot["name"]] = source
        if class_type == _CUSTOM_COMBO:
            # placed by the value a wire sets, else by its own: a node's output
            # is known only when it runs
            choice = inputs.get("choice")
            inputs["index"] = _find_place(own_choice if _is_wire(choice) else choice, inputs)
        title = node.get("title") or info.get("display_name") or class_type
        graph[node_id] = {"inputs": inputs, "class_type": class_type, "_meta": {"title": title}}
    # an input a subgraph's set input reaches without a widget of its own takes
    # the value of the widget that input is backed by
    for node_id, node in by_id.items():
        for name, (source, widget) in (node.get("_borrowed") or {}).items():
            value = graph.get(source, {}).get("inputs", {}).get(widget, _MISSING)
            if node_id in graph and value is not _MISSING and not isinstance(value, list):
                graph[node_id]["inputs"][name] = value
    return graph, [_describe_missing_types(missing_types), *problems] if missing_types else problems


def _describe_missing_types(missing_types: dict[str, list[str]]) -> str:
    """Why nodes of the kinds named cannot be carried over, each kind with
    its nodes: ComfyUI leaves out of its definitions a node it lacks, and
    one whose definition failed — a loader whose models folder it cannot
    read."""
    kinds = [
        f"{class_type!r} ({'node' if len(ids) == 1 else 'nodes'} {', '.join(ids)})"
        for class_type, ids in missing_types.items()
    ]
    if len(kinds) == 1:
        return (
            f"ComfyUI does not list {kinds[0]} — it is not installed, "
            "or ComfyUI could not read the models it loads"
        )
    named = f"{', '.join(kinds[:-1])} and {kinds[-1]}"
    return (
        f"ComfyUI does not list {named} — they are not installed, "
        "or ComfyUI could not read the models they load"
    )


# ---------- widgets ----------


def _read_widgets(node: dict[str, Any], info: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The node's widget values by input name — read off its saved list, or
    its saved names where it keeps them so — each missing one at the
    definition's initial value, then what a subgraph instance promoted onto
    it; and the inputs only the editor fills, "" for none."""
    saved = node.get("widgets_values")
    by_name = node.get("widgets_values_named")
    found: dict[str, Any] = {}
    queued: list[str] = []
    named = by_name if isinstance(by_name, dict) else saved if isinstance(saved, dict) else None
    values = _Values(saved if isinstance(saved, list) and named is None else [])
    specs = _list_specs(info)
    # a definition listing the seed's control as an input of its own reads it as one
    is_control_listed = any(name == _CONTROL for name, _ in specs)
    for name, spec in _walk(specs, values, named):
        kind = spec[0]
        value = named.get(name, _MISSING) if named is not None else values.take()
        if name == _CONTROL:
            continue  # the editor's, never sent
        if named is None and not is_control_listed:
            _skip_extras(name, spec, values)
        if isinstance(kind, str) and kind in _QUEUE_TIME:
            queued.append(name)
            found[name] = ""
            continue
        if isinstance(kind, str) and kind in _VIEWS:
            found[name] = _wrap(_VIEWS[kind])
            continue
        if _read_options(spec).get("widgetType") in _UNSENT:
            continue
        if value is _MISSING:
            value = _find_initial(spec)
        if value is None:
            continue  # a value the editor never had: it sends none
        found[name] = _wrap(value, kind)
    if node.get("type") == _CUSTOM_COMBO:
        found.update(_list_custom_options(values, named))
    found.update(node.get("_promoted") or {})
    return found, ", ".join(queued)


def _list_custom_options(values: _Values, named: dict[str, Any] | None) -> dict[str, Any]:
    """A custom combo's options by name, in order: the named ones, else what
    its saved list holds after the choice and its place."""
    if named is not None:
        numbered = [key for key in named if key.startswith("option") and key[6:].isdecimal()]
        return {key: named[key] for key in sorted(numbered, key=lambda key: int(key[6:]))}
    values.take()  # its place, worked out again from what reaches it
    options = []
    while (value := values.take()) is not _MISSING:
        options.append(value)
    return {f"option{index}": value for index, value in enumerate(options, start=1)}


def _find_place(choice: Any, inputs: dict[str, Any]) -> int:
    """A custom combo's choice's place among its options, -1 where it is
    none of them — as the editor works it out."""
    options = [value for key, value in inputs.items() if key.startswith("option")]
    return options.index(choice) if choice in options else -1


def _walk(
    specs: list[tuple[str, list[Any]]],
    values: _Values,
    named: dict[str, Any] | None,
    prefix: str = "",
) -> Iterator[tuple[str, list[Any]]]:
    """The widget inputs in the order the editor lays them out, each by its
    full name: a dynamic combo, then the inputs of its option chosen —
    known from its value, which the caller reads before the next step."""
    for name, spec in specs:
        if not _is_widget(spec):
            continue
        full = f"{prefix}{name}"
        if isinstance(spec[0], list) or spec[0] != _DYNAMIC_COMBO:
            yield full, spec
            continue
        chosen = named.get(full) if named is not None else values.peek()
        yield full, spec
        option = next(
            (
                each
                for each in _list_choices(spec)
                if isinstance(each, dict) and each.get("key") == chosen
            ),
            None,
        )
        if option is not None:
            option_specs = _list_specs({"input": option.get("inputs") or {}})
            yield from _walk(option_specs, values, named, f"{full}.")


def _list_specs(info: dict[str, Any]) -> list[tuple[str, list[Any]]]:
    """A definition's inputs in order: required, then optional, each as
    `input_order` gives it where it does."""
    order = info.get("input_order") or {}
    found: list[tuple[str, list[Any]]] = []
    for group in ("required", "optional"):
        specs = (info.get("input") or {}).get(group) or {}
        for name in order.get(group) or list(specs):
            if name in specs:
                found.append((name, specs[name]))
    return found


def _is_widget(spec: Any) -> bool:
    """Whether an input is set in the editor rather than wired: a choice, a
    plain value's type, a dynamic combo, one only the editor fills, or one
    declared a widget — never one forced to be an input."""
    if not isinstance(spec, list) or not spec:
        return False
    kind = spec[0]
    options = _read_options(spec)
    if options.get("forceInput"):
        return False
    if isinstance(kind, list):
        return True
    if kind in _WIDGET_TYPES or kind == _DYNAMIC_COMBO or kind in _QUEUE_TIME or kind in _VIEWS:
        return True
    return "socketless" in options or "widgetType" in options or "default" in options


def _skip_extras(name: str, spec: list[Any], values: _Values) -> None:
    """Step past what the editor saves after a widget for itself: the
    control of a seed — any input declaring one, and any named a seed — and
    the values of the upload buttons it adds after a choice."""
    options = _read_options(spec)
    is_seed = options.get("control_after_generate") or name.rsplit(".", 1)[-1] in _SEEDS
    if is_seed and _is_word(values.peek(), _CONTROLS):
        values.take()
    if any(options.get(each) for each in _UPLOADS):
        while _is_word(values.peek(), _BUTTONS):
            values.take()


def _find_initial(spec: list[Any]) -> Any:
    """What the editor starts a widget at: its declared default, else a
    choice's first option, else its type's empty value."""
    options = _read_options(spec)
    if "default" in options:
        return options["default"]
    choices = _list_choices(spec)
    if choices:
        first = choices[0]
        return first.get("key") if isinstance(first, dict) else first
    return {"INT": 0, "FLOAT": 0.0, "BOOLEAN": False, "STRING": ""}.get(spec[0])


def _wrap(value: Any, kind: Any = None) -> Any:
    """A widget value as the API takes it: a typed one in its wrapper, a
    list wrapped so it is not read as a wire; anything else as it is."""
    if isinstance(kind, str) and kind in _TYPED:
        return {"__type__": kind, "__value__": value}
    return {"__value__": value} if isinstance(value, list) else value


def _is_wire(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2


def _is_word(value: Any, words: frozenset[str]) -> bool:
    return isinstance(value, str) and value in words


def _read_options(spec: list[Any]) -> dict[str, Any]:
    return spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}


def _list_choices(spec: list[Any]) -> list[Any]:
    """A choice's options: the list that is its type, or its `options`."""
    if isinstance(spec[0], list):
        return spec[0]
    choices = _read_options(spec).get("options")
    return choices if isinstance(choices, list) else []


# ---------- wires ----------


def _resolve(link_id: Any, nodes: dict[str, dict[str, Any]], links: dict[Any, Link]) -> Any:
    """What a wire carries into an input: `[node id, output]`, a primitive's
    value, or `_MISSING` — followed through reroutes and bypassed nodes,
    stopped at a muted one."""
    seen: set[Any] = set()
    while link_id is not None and link_id not in seen:
        seen.add(link_id)
        link = links.get(link_id)
        if link is None:
            return _MISSING
        origin, origin_slot, _, _, wanted = link
        node = nodes.get(str(origin))
        if node is None or node.get("mode") == _MUTED:
            return _MISSING
        kind = node.get("type")
        if kind == "PrimitiveNode":
            values = node.get("widgets_values") or []
            return values[0] if values else _MISSING
        if kind == "Reroute":
            link_id = (node.get("inputs") or [{}])[0].get("link")
            continue
        if node.get("mode") == _BYPASSED:
            link_id = _find_bypass_link(node, origin_slot, wanted)
            continue
        return [str(origin), origin_slot]
    return _MISSING


def _find_bypass_link(node: dict[str, Any], output_slot: int, wanted: Any) -> Any:
    """The wire a bypassed node passes on for its output `output_slot` of
    type `wanted`: its input at the same place where the type matches, else
    its first input of that type; None where none has one."""
    inputs = node.get("inputs") or []
    at_place = inputs[output_slot] if output_slot < len(inputs) else {}
    if _is_same_type(at_place.get("type"), wanted) and at_place.get("link") is not None:
        return at_place["link"]
    for each in inputs:
        if _is_same_type(each.get("type"), wanted) and each.get("link") is not None:
            return each["link"]
    return None


def _is_same_type(a: Any, b: Any) -> bool:
    """Whether a slot of type `a` takes one of type `b`, as the editor
    matches them: either untyped or `*`, or a type both name — a slot of
    several types (`IMAGE,MASK`) taking any of them, in any case."""
    if not a or not b or "*" in (a, b):
        return True
    one, other = str(a).lower().split(","), str(b).lower().split(",")
    return any(each in other for each in one)


# ---------- subgraphs ----------


def _flatten(workflow: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[Any, Link]]:
    """The workflow's nodes and wires with every subgraph instance replaced
    by the subgraph's own nodes — a bypassed or muted one left whole, so
    what is wired around it passes it as a whole — and wires by id."""
    nodes = [copy.deepcopy(node) for node in workflow.get("nodes") or []]
    links = {_read_link_id(each): _read_link(each) for each in workflow.get("links") or []}
    definitions = workflow.get("definitions") or {}
    subgraphs = {each["id"]: each for each in definitions.get("subgraphs") or []}
    for _ in range(_NESTING):
        instances = [
            node
            for node in nodes
            if node.get("type") in subgraphs and node.get("mode") not in (_MUTED, _BYPASSED)
        ]
        if not instances:
            break
        for instance in instances:
            nodes, links = _expand(instance, subgraphs[instance["type"]], nodes, links)
    return nodes, links


def _expand(
    instance: dict[str, Any],
    subgraph: dict[str, Any],
    nodes: list[dict[str, Any]],
    links: dict[Any, Link],
) -> tuple[list[dict[str, Any]], dict[Any, Link]]:
    """One subgraph instance replaced by the subgraph's nodes, named
    `<instance>:<inner id>`. A subgraph input is fed by the instance's input
    of the same name where that is wired, else set: the value the instance
    holds for it, laid on the inner inputs it feeds, else the inner node's
    own. An output is what its own wire (`linkIds`) carries out. Only the
    wires the inner nodes' inputs name are followed: a subgraph may keep
    stale ones."""
    prefix = str(instance["id"])

    def inner_name(inner: Any) -> str:
        return f"{prefix}:{inner}"

    inner_nodes = []
    for inner in subgraph.get("nodes") or []:
        copied = copy.deepcopy(inner)
        copied["id"] = inner_name(inner["id"])
        inner_nodes.append(copied)
    sub_links = {_read_link_id(raw): _read_link(raw) for raw in subgraph.get("links") or []}
    sub_inputs = subgraph.get("inputs") or []
    by_name = {slot.get("name"): slot.get("link") for slot in instance.get("inputs") or []}
    fed = {
        index: by_name.get(each.get("name"), _find_feed_at(instance, index))
        for index, each in enumerate(sub_inputs)
    }
    promoted, inner_values = _list_promoted(instance, subgraph)
    for inner_id, widget, value in inner_values:
        target = next((node for node in inner_nodes if node["id"] == inner_name(inner_id)), None)
        if target is not None:
            target.setdefault("_promoted", {})[widget] = value
    backing = _find_backing(subgraph, inner_name)
    new_links = dict(links)
    for node in inner_nodes:
        for slot in node.get("inputs") or []:
            link_id = slot.get("link")
            raw = sub_links.get(link_id)
            if raw is None:
                slot["link"] = None
                continue
            origin, origin_slot, _, _, kind = raw
            key = f"{prefix}:{link_id}"
            if origin == _SUBGRAPH_INPUT:
                outer = links.get(fed.get(origin_slot))
                if outer is None:
                    # set rather than wired: the instance's value, else what the
                    # first widget the input reaches holds
                    slot["link"] = None
                    if origin_slot in promoted:
                        node.setdefault("_promoted", {})[slot["name"]] = promoted[origin_slot]
                    elif slot.get("widget") is None and origin_slot in backing:
                        node.setdefault("_borrowed", {})[slot["name"]] = backing[origin_slot]
                    continue
                new_links[key] = (outer[0], outer[1], node["id"], 0, kind)
            else:
                new_links[key] = (inner_name(origin), origin_slot, node["id"], 0, kind)
            slot["link"] = key
    # what the instance fed, fed now from inside: each output by its own wire
    outputs: dict[int, tuple[str, Any]] = {}
    for index, each in enumerate(subgraph.get("outputs") or []):
        for link_id in each.get("linkIds") or []:
            raw = sub_links.get(link_id)
            if raw is not None and raw[0] != _SUBGRAPH_INPUT:
                outputs[index] = (inner_name(raw[0]), raw[1])
                break
    for link_id, (origin, origin_slot, target, target_slot, kind) in list(new_links.items()):
        if str(origin) != prefix:
            continue
        if origin_slot in outputs:
            inner_origin, inner_slot = outputs[origin_slot]
            new_links[link_id] = (inner_origin, inner_slot, target, target_slot, kind)
        else:
            del new_links[link_id]
    rest = [node for node in nodes if node is not instance]
    return rest + inner_nodes, new_links


def _find_feed_at(instance: dict[str, Any], index: int) -> Any:
    """The wire into the instance's input at `index`, where its inputs are
    not named."""
    slots = instance.get("inputs") or []
    if index < len(slots) and not slots[index].get("name"):
        return slots[index].get("link")
    return None


def _list_promoted(
    instance: dict[str, Any], subgraph: dict[str, Any]
) -> tuple[dict[int, Any], list[tuple[Any, str, Any]]]:
    """The values an instance holds: for its subgraph's set inputs, by input
    index, and for the inner widgets it shows, each `(inner id, widget,
    value)` — its saved values matched in order to the widgets it promotes
    (`proxyWidgets`, `-1` for one of the subgraph's own inputs), an empty
    one leaving the value where it is. Without that list, its values saved
    by name, by the name of the input, else its saved values in order to
    the inputs that reach a widget inside — an empty one leaving its input
    where it is."""
    saved = instance.get("widgets_values")
    by_name = instance.get("widgets_values_named")
    sub_inputs = subgraph.get("inputs") or []
    index_of = {each.get("name"): index for index, each in enumerate(sub_inputs)}
    if isinstance(by_name, dict) and not (instance.get("properties") or {}).get("proxyWidgets"):
        return {
            index_of[name]: value
            for name, value in by_name.items()
            if name in index_of and value is not None
        }, []
    if not isinstance(saved, list):
        return {}, []
    proxies = (instance.get("properties") or {}).get("proxyWidgets")
    if isinstance(proxies, list) and proxies:
        own: dict[int, Any] = {}
        inner: list[tuple[Any, str, Any]] = []
        for entry, value in zip(proxies, saved, strict=False):
            if not (isinstance(entry, list) and len(entry) > 1) or value is None:
                continue
            if str(entry[0]) == "-1":
                if entry[1] in index_of:
                    own[index_of[entry[1]]] = value
            elif entry[1] != _CONTROL:
                inner.append((entry[0], entry[1], value))
        return own, inner
    widgets = _list_widget_inputs(subgraph)
    return {
        index: value for index, value in zip(widgets, saved, strict=False) if value is not None
    }, []


def _list_widget_inputs(subgraph: dict[str, Any]) -> list[int]:
    """The subgraph's inputs, by index in order, that reach a widget inside:
    the ones an instance holds a value for."""
    widget_links = {
        slot["link"]
        for node in subgraph.get("nodes") or []
        for slot in node.get("inputs") or []
        if slot.get("widget") is not None and slot.get("link") is not None
    }
    return [
        index
        for index, each in enumerate(subgraph.get("inputs") or [])
        if any(link_id in widget_links for link_id in each.get("linkIds") or [])
    ]


def _find_backing(
    subgraph: dict[str, Any], inner_name: Callable[[Any], str]
) -> dict[int, tuple[str, str]]:
    """For each subgraph input, the first inner widget it reaches, as
    `(inner node id, widget)`: the value it carries where nothing outside
    feeds it."""
    widget_of: dict[Any, tuple[str, str]] = {}
    for node in subgraph.get("nodes") or []:
        for slot in node.get("inputs") or []:
            if slot.get("widget") is not None and slot.get("link") is not None:
                widget = slot["widget"].get("name") or slot["name"]
                widget_of[slot["link"]] = (inner_name(node["id"]), widget)
    found: dict[int, tuple[str, str]] = {}
    for index, each in enumerate(subgraph.get("inputs") or []):
        for link_id in each.get("linkIds") or []:
            if link_id in widget_of:
                found[index] = widget_of[link_id]
                break
    return found


def _read_link_id(raw: Any) -> Any:
    return raw["id"] if isinstance(raw, dict) else raw[0]


def _read_link(raw: Any) -> Link:
    """A wire as `(origin, its output, target, its input, type)`, from the
    editor's list or its object."""
    if isinstance(raw, dict):
        return (
            raw["origin_id"],
            raw["origin_slot"],
            raw["target_id"],
            raw["target_slot"],
            raw.get("type"),
        )
    return (raw[1], raw[2], raw[3], raw[4], raw[5] if len(raw) > 5 else None)

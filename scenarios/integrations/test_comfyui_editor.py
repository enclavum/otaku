"""ComfyUI's editor format converted by otaku
(`providers.clients.comfyui.editor`), held against ComfyUI's own
conversion — what its editor sends when its reader presses Run — on the
ComfyUI serving at OTAKU_COMFYUI_URL (its local port where unset), its
page opened in a headless browser: every node type it has, each set away
from its defaults, and every template it ships, the same graph as ComfyUI
makes of it. The same graph is the same nodes, each its
class, the inputs its definition declares and their values, a wire by what
it comes from — up to the ids the editor renumbers, and, for a template,
only what leads to an output, which is all ComfyUI runs. A workflow otaku
refuses (a node ComfyUI lacks, one only its editor fills) is not compared.
Skipped where no ComfyUI answers, or Playwright is not installed: the
workflow's ComfyUI job installs both (`.github/workflows/integrations.yml`),
against ComfyUI's latest release, so a release that changes the format
shows there."""

import collections
import json
import os
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from otaku.providers.clients.comfyui.editor import convert_to_api

pytestmark = [pytest.mark.live, pytest.mark.integration]

URL = os.environ.get("OTAKU_COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
# Inputs that reach for the camera, the microphone or a 3D view as their node
# is made: such a node is never made here, and otaku refuses it anyway.
DEVICE_TYPES = frozenset({"WEBCAM", "AUDIO_RECORD", "LOAD_3D", "LOAD_3D_ANIMATION", "PREVIEW_3D"})
# Templates where ComfyUI's own editor departs from what the workflow wires,
# by the template's name, with why: otaku follows the wire.
EDITOR_QUIRKS = {
    "template_contact_sheet-step_3.app": (
        "a primitive wired through a reroute into a subgraph's input: the editor "
        "drops its value for the inner node's own"
    ),
    "api_google_gemini_omni_flash_i2v": (
        "an image wired into a growing input inside a dynamic combo: the editor "
        "rebuilds those slots as it loads and drops the wire"
    ),
    "image_p_h3_image_edit": (
        "a prompt wired after a node's growing inputs: the editor rebuilds them as "
        "it loads and the wire misses the slot it was saved to"
    ),
}

# Every node type named made alone in the editor, each widget set away from
# its default where it can be, saved and converted: `[{type, editor, api}]`.
_EVERY_NODE = """async (types) => {
  const app = window.app;
  const LG = window.LiteGraph || window.comfyAPI?.litegraph?.LiteGraph;
  const dynamic = (node, name) => ["required", "optional"].some(
    (group) => node.constructor?.nodeData?.input?.[group]?.[name]?.[0] === "COMFY_DYNAMICCOMBO_V3");
  const out = [];
  for (const type of types) {
    try {
      app.graph.clear();
      const node = LG.createNode(type);
      if (!node) continue;
      app.graph.add(node);
      (node.widgets || []).forEach((w, i) => {
        if (!w || w.type === "button" || w.name === "control_after_generate") return;
        const o = w.options || {};
        try {
          if (w.type === "number" || typeof w.value === "number") {
            const min = Number.isFinite(o.min) ? o.min : 0;
            const max = Number.isFinite(o.max) ? o.max : 1000;
            const moved = (Number(w.value) || 0) + (o.step2 || o.round || 1) * (i + 1);
            let v = Math.min(max, Math.max(min, moved));
            if (Number.isInteger(w.value) && !Number.isInteger(v)) v = Math.round(v);
            w.value = v;
          } else if (w.type === "toggle" || typeof w.value === "boolean") {
            w.value = !w.value;
          } else if (w.type === "combo" && Array.isArray(o.values) && o.values.length > 1) {
            if (!dynamic(node, w.name)) w.value = o.values[o.values.length - 1];
          } else if (typeof w.value === "string" && w.type !== "combo") {
            w.value = `s${i}-${w.name}`;
          }
        } catch (e) { /* left as it is */ }
      });
      const editor = app.graph.serialize();
      const { output } = await app.graphToPrompt();
      out.push({ type, editor, api: output });
    } catch (e) { /* a node the editor cannot make alone */ }
  }
  app.graph.clear();
  return JSON.stringify(out);
}"""

# Every template ComfyUI ships, loaded in the editor and converted:
# `[{name, editor, api}]`.
_TEMPLATES = """async () => {
  const app = window.app;
  const index = await (await fetch("/templates/index.json")).json();
  const names = [...new Set(index.flatMap((c) => (c.templates || []).map((t) => t.name)))];
  const out = [];
  for (const name of names) {
    try {
      const r = await fetch(`/templates/${name}.json`);
      if (!r.ok) continue;
      const editor = await r.json();
      await app.loadGraphData(structuredClone(editor), true, false);
      const { output } = await app.graphToPrompt();
      out.push({ name, editor, api: output });
    } catch (e) { /* a template the editor cannot load */ }
  }
  app.graph.clear();
  return JSON.stringify(out);
}"""


@pytest.fixture(scope="module")
def object_info() -> dict[str, Any]:
    """The node definitions of the ComfyUI at URL, where one answers."""
    try:
        reply = httpx.get(f"{URL}/object_info", timeout=30.0)
    except httpx.HTTPError:
        pytest.skip(f"no ComfyUI answers at {URL}")
    if not reply.is_success:
        pytest.skip(f"no ComfyUI answers at {URL}")
    return dict(reply.json())


@pytest.fixture(scope="module")
def page(object_info: dict[str, Any]) -> Iterator[Any]:
    """ComfyUI's page in a headless browser, its editor ready — no camera,
    no microphone."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(permissions=[])
        opened = context.new_page()
        opened.set_default_timeout(600_000)
        opened.goto(URL)
        opened.wait_for_function(
            "() => window.app?.graph && (window.LiteGraph || window.comfyAPI?.litegraph?.LiteGraph)"
        )
        try:
            yield opened
        finally:
            browser.close()


class TestEveryNodeType:
    def test_each_alone_converts_as_comfyuis_editor_does(
        self, page: Any, object_info: dict[str, Any]
    ) -> None:
        made = sorted(name for name, info in object_info.items() if not reaches_a_device(info))
        pairs = json.loads(page.evaluate(_EVERY_NODE, made))
        assert len(pairs) > len(made) * 0.9, "the editor made too few node types to judge"
        different = []
        for pair in pairs:
            mine, problems = convert_to_api(pair["editor"], object_info)
            if problems:
                continue
            if shape_of(mine, object_info) != shape_of(pair["api"], object_info):
                different.append(pair["type"])
        assert not different, f"{len(different)} node types convert otherwise: {different[:30]}"


class TestTemplates:
    def test_each_converts_as_comfyuis_editor_does(
        self, page: Any, object_info: dict[str, Any]
    ) -> None:
        pairs = json.loads(page.evaluate(_TEMPLATES))
        assert pairs, "ComfyUI shipped no template to judge by"
        different = []
        for pair in pairs:
            if pair["name"] in EDITOR_QUIRKS:
                continue
            mine, problems = convert_to_api(pair["editor"], object_info)
            if problems:
                continue
            theirs = leading_to_outputs(pair["api"], object_info)
            # an input ComfyUI's editor gives a value its definition does not
            # offer — a template saved against an older definition — is set aside
            aside = unoffered_inputs(theirs, object_info)
            mine_shape = shape_of(leading_to_outputs(mine, object_info), object_info, aside)
            if mine_shape != shape_of(theirs, object_info, aside):
                different.append(pair["name"])
        assert not different, f"{len(different)} templates convert otherwise: {different[:30]}"


def reaches_a_device(info: dict[str, Any]) -> bool:
    """Whether a node type has an input that reaches for a device as it is
    made."""
    inputs = info.get("input") or {}
    return any(
        isinstance(spec, list) and spec and isinstance(spec[0], str) and spec[0] in DEVICE_TYPES
        for group in ("required", "optional")
        for spec in (inputs.get(group) or {}).values()
    )


def leading_to_outputs(graph: dict[str, Any], object_info: dict[str, Any]) -> dict[str, Any]:
    """The nodes of `graph` that lead to one of its output nodes — all
    ComfyUI runs of it."""
    kept: set[str] = set()
    waiting = [
        node_id
        for node_id, node in graph.items()
        if (object_info.get(node.get("class_type")) or {}).get("output_node")
    ]
    while waiting:
        node_id = waiting.pop()
        if node_id in kept or node_id not in graph:
            continue
        kept.add(node_id)
        for value in graph[node_id].get("inputs", {}).values():
            if is_wire(value):
                waiting.append(value[0])
    return {node_id: graph[node_id] for node_id in kept}


def shape_of(
    graph: dict[str, Any],
    object_info: dict[str, Any],
    aside: frozenset[tuple[str, str]] = frozenset(),
) -> collections.Counter[Any]:
    """The graph as its nodes, ids aside: each its class, then the inputs
    its definition declares — but those set `aside`, by class and input — a
    value as ComfyUI's server reads it (a wrapped one as what it wraps:
    the editor wraps a curve or not by where it sits), a number as a
    number, and a wire as the shape of the node it comes from and which of
    its outputs."""
    graph = {
        node_id: node for node_id, node in graph.items() if node.get("class_type") in object_info
    }
    shapes: dict[str, Any] = {}

    def shape(node_id: str, depth: int = 0) -> Any:
        if node_id in shapes:
            return shapes[node_id]
        if depth > 80 or node_id not in graph:
            return ("?",)
        node = graph[node_id]
        info = object_info[node["class_type"]]
        declared = declared_inputs(info)
        parts = []
        for name, value in sorted(node.get("inputs", {}).items()):
            if name not in declared or (node["class_type"], name) in aside:
                continue  # an input only the editor knows of: ComfyUI passes it over
            if is_wire(value):
                parts.append((name, "wire", shape(value[0], depth + 1), value[1]))
            else:
                if isinstance(value, dict) and "__value__" in value:
                    value = value["__value__"]
                if isinstance(value, float) and value.is_integer():
                    value = int(value)
                parts.append((name, json.dumps(value, sort_keys=True)))
        shapes[node_id] = (node["class_type"], tuple(parts))
        return shapes[node_id]

    return collections.Counter(shape(node_id) for node_id in graph)


def unoffered_inputs(
    graph: dict[str, Any], object_info: dict[str, Any]
) -> frozenset[tuple[str, str]]:
    """The inputs, by class and name, `graph` gives a value its definition
    does not offer."""
    found = set()
    for node in graph.values():
        declared = declared_inputs(object_info.get(node.get("class_type")) or {})
        for name, value in node.get("inputs", {}).items():
            if name in declared and not is_wire(value) and not is_offered(value, declared[name]):
                found.add((node["class_type"], name))
    return frozenset(found)


def declared_inputs(info: dict[str, Any]) -> dict[str, list[Any]]:
    """The inputs a definition declares by their API names: its own, and
    those of a dynamic combo's options (`<combo>.<input>`) and of a growing
    input (`<input>.<name>`)."""
    found: dict[str, list[Any]] = {}

    def add(specs: dict[str, Any], prefix: str = "") -> None:
        for name, spec in (specs or {}).items():
            if not isinstance(spec, list) or not spec:
                continue
            found[prefix + name] = spec
            options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            for option in options.get("options") or []:
                if isinstance(option, dict):
                    for group in ("required", "optional"):
                        add((option.get("inputs") or {}).get(group) or {}, f"{prefix}{name}.")
            for grown in options.get("names") or []:
                found[f"{prefix}{name}.{grown}"] = ["*"]

    for group in ("required", "optional"):
        add((info.get("input") or {}).get(group) or {})
    return found


def is_offered(value: Any, spec: list[Any]) -> bool:
    """Whether a value is one its input could hold: for a choice, one of its
    options — ComfyUI's editor sometimes sends one its definition no longer
    offers."""
    choices = spec[0] if isinstance(spec[0], list) else None
    if choices is None and spec[0] == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
        choices = spec[1].get("options")
    if not isinstance(choices, list) or not choices or isinstance(value, dict):
        return True
    keys = [each.get("key") if isinstance(each, dict) else each for each in choices]
    return value in keys


def is_wire(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)

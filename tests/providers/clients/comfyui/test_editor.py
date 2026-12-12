"""A workflow as ComfyUI's editor saves it, turned into the API format,
tested from the module's contract.

A node's settings, saved as a bare list, are read in the order its
definition lays its widget inputs out — a seed's control after it never
sent — each missing one at the definition's initial value, a list value
wrapped so it is not read as a wire. Wires become `[node id, output]`,
followed through reroutes, a primitive's value becoming the literal, a
bypassed node passed through to its input of the same type; a muted
node's wire is dropped, a widget keeping its own value. Notes, muted and
bypassed nodes are left out. A node is titled by its own title, else its
definition's display name. A node ComfyUI does not have, and an input
only its editor can fill, are each told as a problem. A subgraph's
instance is flattened into its nodes, named `<instance>:<inner id>`, its
wires followed in and out.
"""

from typing import Any

from otaku.providers.clients.comfyui.editor import convert_to_api

# The node definitions, as ComfyUI publishes them (`/object_info`).
DEFINITIONS: dict[str, Any] = {
    "CheckpointLoaderSimple": {
        "input": {"required": {"ckpt_name": [["a.safetensors", "b.safetensors"]]}},
        "display_name": "Load Checkpoint",
    },
    "CLIPTextEncode": {
        "input": {"required": {"text": ["STRING", {"multiline": True}], "clip": ["CLIP"]}},
        "display_name": "CLIP Text Encode (Prompt)",
    },
    "KSampler": {
        "input": {
            "required": {
                "model": ["MODEL"],
                "seed": ["INT", {"default": 0, "control_after_generate": True}],
                "steps": ["INT", {"default": 20}],
                "cfg": ["FLOAT", {"default": 8.0}],
                "sampler_name": [["euler", "dpmpp_2m"]],
                "scheduler": [["normal", "karras"]],
                "positive": ["CONDITIONING"],
                "negative": ["CONDITIONING"],
                "latent_image": ["LATENT"],
                "denoise": ["FLOAT", {"default": 1.0}],
            }
        },
        "input_order": {
            "required": [
                "model",
                "seed",
                "steps",
                "cfg",
                "sampler_name",
                "scheduler",
                "positive",
                "negative",
                "latent_image",
                "denoise",
            ]
        },
        "display_name": "KSampler",
    },
    "ListTaker": {"input": {"required": {"sizes": ["INT", {"default": [1, 2]}]}}},
    "Webcam": {"input": {"required": {"image": ["WEBCAM"]}}},
}


class TestWidgets:
    def test_saved_values_are_read_in_the_definitions_order_the_seeds_control_never_sent(
        self,
    ) -> None:
        graph, problems = convert_to_api(
            editor([node(1, "KSampler", [42, "randomize", 30, 7.5, "euler", "karras", 0.9])]),
            DEFINITIONS,
        )
        assert graph["1"]["inputs"] == {
            "seed": 42,
            "steps": 30,
            "cfg": 7.5,
            "sampler_name": "euler",
            "scheduler": "karras",
            "denoise": 0.9,
        }
        assert problems == []

    def test_a_missing_value_is_the_definitions_initial_one(self) -> None:
        graph, _ = convert_to_api(
            editor([node(1, "KSampler", [42, "fixed"]), node(2, "CheckpointLoaderSimple", [])]),
            DEFINITIONS,
        )
        assert graph["1"]["inputs"]["steps"] == 20
        assert graph["1"]["inputs"]["sampler_name"] == "euler"  # a choice's first option
        assert graph["2"]["inputs"] == {"ckpt_name": "a.safetensors"}

    def test_a_list_value_is_wrapped_so_it_is_not_a_wire(self) -> None:
        graph, _ = convert_to_api(editor([node(1, "ListTaker", [[3, 4]])]), DEFINITIONS)
        assert graph["1"]["inputs"] == {"sizes": {"__value__": [3, 4]}}


class TestWires:
    def test_a_wire_is_its_origin_and_output(self) -> None:
        graph, _ = convert_to_api(
            editor(
                [
                    node(1, "CheckpointLoaderSimple", ["b.safetensors"]),
                    node(2, "CLIPTextEncode", ["a cat"], inputs=[wire("clip", 7)]),
                ],
                [link(7, 1, 1, 2, 0, "CLIP")],
            ),
            DEFINITIONS,
        )
        assert graph["2"]["inputs"] == {"text": "a cat", "clip": ["1", 1]}

    def test_a_reroute_is_followed_and_left_out(self) -> None:
        graph, _ = convert_to_api(
            editor(
                [
                    node(1, "CheckpointLoaderSimple", ["b.safetensors"]),
                    node(5, "Reroute", None, inputs=[wire("", 7)]),
                    node(2, "CLIPTextEncode", ["a cat"], inputs=[wire("clip", 8)]),
                ],
                [link(7, 1, 1, 5, 0, "CLIP"), link(8, 5, 0, 2, 0, "CLIP")],
            ),
            DEFINITIONS,
        )
        assert graph["2"]["inputs"]["clip"] == ["1", 1]
        assert "5" not in graph

    def test_a_primitives_value_becomes_the_literal(self) -> None:
        graph, _ = convert_to_api(
            editor(
                [
                    node(4, "PrimitiveNode", [1234]),
                    node(1, "KSampler", [42, "fixed"], inputs=[wire("seed", 9, widget=True)]),
                ],
                [link(9, 4, 0, 1, 1, "INT")],
            ),
            DEFINITIONS,
        )
        assert graph["1"]["inputs"]["seed"] == 1234
        assert "4" not in graph

    def test_a_bypassed_node_passes_its_input_of_the_same_type_through(self) -> None:
        bypassed = node(3, "CLIPTextEncode", ["unused"], inputs=[wire("clip", 7, kind="CLIP")])
        bypassed["mode"] = 4
        graph, _ = convert_to_api(
            editor(
                [
                    node(1, "CheckpointLoaderSimple", ["b.safetensors"]),
                    bypassed,
                    node(2, "CLIPTextEncode", ["a cat"], inputs=[wire("clip", 8)]),
                ],
                [link(7, 1, 1, 3, 0, "CLIP"), link(8, 3, 0, 2, 0, "CLIP")],
            ),
            DEFINITIONS,
        )
        assert graph["2"]["inputs"]["clip"] == ["1", 1]
        assert "3" not in graph

    def test_a_muted_nodes_wire_is_dropped_a_widget_keeping_its_value(self) -> None:
        muted = node(4, "PrimitiveNode", [1234])
        muted["mode"] = 2
        loader = node(1, "CheckpointLoaderSimple", ["b.safetensors"])
        loader["mode"] = 2
        graph, _ = convert_to_api(
            editor(
                [
                    muted,
                    loader,
                    node(
                        2,
                        "KSampler",
                        [42, "fixed"],
                        inputs=[wire("seed", 9, widget=True), wire("model", 10)],
                    ),
                ],
                [link(9, 4, 0, 2, 1, "INT"), link(10, 1, 0, 2, 0, "MODEL")],
            ),
            DEFINITIONS,
        )
        assert graph["2"]["inputs"]["seed"] == 42
        assert "model" not in graph["2"]["inputs"]
        assert set(graph) == {"2"}


class TestNodes:
    def test_notes_are_left_out(self) -> None:
        graph, problems = convert_to_api(
            editor([node(1, "Note", ["remember"]), node(2, "MarkdownNote", ["# hi"])]),
            DEFINITIONS,
        )
        assert graph == {} and problems == []

    def test_a_node_is_titled_by_its_own_title_else_its_display_name(self) -> None:
        titled = node(1, "CheckpointLoaderSimple", ["a.safetensors"])
        titled["title"] = "otaku model"
        graph, _ = convert_to_api(
            editor([titled, node(2, "CLIPTextEncode", ["a cat"])]), DEFINITIONS
        )
        assert graph["1"]["_meta"] == {"title": "otaku model"}
        assert graph["2"]["_meta"] == {"title": "CLIP Text Encode (Prompt)"}
        assert graph["2"]["class_type"] == "CLIPTextEncode"

    def test_a_node_comfyui_has_not_is_a_problem(self) -> None:
        graph, problems = convert_to_api(editor([node(5, "NoSuchNode", [])]), DEFINITIONS)
        assert graph == {}
        assert len(problems) == 1
        assert "'NoSuchNode'" in problems[0] and "5" in problems[0]

    def test_the_kinds_comfyui_has_not_are_one_problem_first_each_with_its_nodes(self) -> None:
        saved = editor(
            [
                node(4, "Gone", []),
                node(6, "Webcam", []),
                node(12, "Gone", []),
                node(7, "Missing", []),
            ]
        )
        _, problems = convert_to_api(saved, DEFINITIONS)
        assert len(problems) == 2
        missing, webcam = problems
        assert "'Gone' (nodes 4, 12)" in missing and "'Missing' (node 7)" in missing
        assert "Webcam" in webcam

    def test_an_input_only_the_editor_fills_is_a_problem(self) -> None:
        graph, problems = convert_to_api(editor([node(6, "Webcam", [])]), DEFINITIONS)
        assert graph["6"]["inputs"] == {"image": ""}
        assert problems == ["node 6 (Webcam): only ComfyUI's editor fills image"]


class TestSubgraphs:
    def test_an_instance_is_flattened_into_its_nodes_its_wires_followed_in_and_out(
        self,
    ) -> None:
        # The subgraph: one text encoder, its clip from the subgraph's
        # input 0, its conditioning out as the subgraph's output 0.
        subgraph = {
            "id": "sub-1",
            "inputs": [{"name": "clip", "type": "CLIP", "linkIds": [21]}],
            "outputs": [{"name": "CONDITIONING", "type": "CONDITIONING", "linkIds": [22]}],
            "nodes": [node(1, "CLIPTextEncode", ["inside"], inputs=[wire("clip", 21)])],
            "links": [
                {
                    "id": 21,
                    "origin_id": -10,
                    "origin_slot": 0,
                    "target_id": 1,
                    "target_slot": 0,
                    "type": "CLIP",
                },
                {
                    "id": 22,
                    "origin_id": 1,
                    "origin_slot": 0,
                    "target_id": -20,
                    "target_slot": 0,
                    "type": "CONDITIONING",
                },
            ],
        }
        workflow = editor(
            [
                node(1, "CheckpointLoaderSimple", ["b.safetensors"]),
                node(10, "sub-1", None, inputs=[wire("clip", 7)]),
                node(3, "KSampler", [42, "fixed"], inputs=[wire("positive", 8)]),
            ],
            [link(7, 1, 1, 10, 0, "CLIP"), link(8, 10, 0, 3, 6, "CONDITIONING")],
        )
        workflow["definitions"] = {"subgraphs": [subgraph]}
        graph, problems = convert_to_api(workflow, DEFINITIONS)
        assert problems == []
        assert set(graph) == {"1", "3", "10:1"}
        assert graph["10:1"]["inputs"] == {"text": "inside", "clip": ["1", 1]}
        assert graph["3"]["inputs"]["positive"] == ["10:1", 0]


def editor(nodes: list[dict[str, Any]], links: list[list[Any]] | None = None) -> dict[str, Any]:
    """A workflow as the editor saves it."""
    return {"nodes": nodes, "links": links or []}


def node(
    node_id: int,
    class_type: str,
    values: list[Any] | None,
    *,
    inputs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One node as the editor saves it: its widget values and its inputs."""
    saved: dict[str, Any] = {"id": node_id, "type": class_type, "mode": 0}
    if values is not None:
        saved["widgets_values"] = values
    if inputs is not None:
        saved["inputs"] = inputs
    return saved


def wire(name: str, link_id: int, *, widget: bool = False, kind: str = "") -> dict[str, Any]:
    """A node's input fed by the wire `link_id`, set in the editor where
    `widget`."""
    slot: dict[str, Any] = {"name": name, "link": link_id, "type": kind or name.upper()}
    if widget:
        slot["widget"] = {"name": name}
    return slot


def link(
    link_id: int, origin: int, origin_slot: int, target: int, target_slot: int, kind: str
) -> list[Any]:
    """A wire as the editor lists it."""
    return [link_id, origin, origin_slot, target, target_slot, kind]

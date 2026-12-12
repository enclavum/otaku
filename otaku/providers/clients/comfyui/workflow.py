"""A workflow its reader saved in ComfyUI, as the drawing half reads it
(`Workflow`): its path in ComfyUI's workflows folder, the label the
editor shows it under (`label_of`), its graph in the API format — what
ComfyUI's editor saves turned into it (`editor`), or one saved in that
format already — and the slots found in it (`graph`); or, where it
cannot be drawn with, why. And what it takes, as a drawing model
(`Workflow.describe`). Nothing here asks ComfyUI but through what it is
handed: the node definitions a conversion reads.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from otaku.providers.base.drawing import DrawingModelInfo
from otaku.providers.clients.comfyui.editor import convert_to_api
from otaku.providers.clients.comfyui.graph import Graph, Slots, WorkflowError, find_slots

EXTENSION = ".json"  # what a saved workflow's file is named with


class _DefinitionsReader(Protocol):
    """ComfyUI's node definitions as last read — or, `fresh`, asked now."""

    def __call__(self, *, fresh: bool = False) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Workflow:
    """A saved workflow: its path, its graph in the API format and the
    slots found in it — none where it cannot be drawn with, and why
    (`issue`)."""

    path: str
    graph: Graph
    slots: Slots | None
    issue: str = ""

    @classmethod
    def read(
        cls,
        path: str,
        saved: object,
        read_definitions: _DefinitionsReader,
    ) -> Workflow:
        """The workflow saved at `path` as `saved` — the editor's format,
        turned into the API's over the node definitions `read_definitions`
        answers, or the API's itself; one that cannot be drawn with says
        why (`issue`). Where those definitions cannot carry it over, it is
        tried once more over fresh ones: the ones kept may predate a drive
        mounted or a node installed. Raises the error family where the
        definitions cannot be read."""
        try:
            if isinstance(saved, dict) and isinstance(saved.get("nodes"), list):
                graph, problems = convert_to_api(saved, read_definitions())
                if problems:
                    graph, problems = convert_to_api(saved, read_definitions(fresh=True))
                if problems:
                    raise WorkflowError("; ".join(problems))
            elif isinstance(saved, dict):
                graph = saved
            else:
                raise WorkflowError("it is not a workflow")
            slots = find_slots(graph)
        except WorkflowError as e:
            return cls.unusable(path, str(e))
        return cls(path, graph, slots)

    @classmethod
    def unusable(cls, path: str, why: str) -> Workflow:
        """The workflow saved at `path`, which cannot be drawn with for
        `why`."""
        return cls(path, {}, None, f"{label_of(path)} cannot be used: {why}")

    @property
    def label(self) -> str:
        """What the editor shows it under."""
        return label_of(self.path)

    def describe(self) -> DrawingModelInfo:
        """The workflow as what ComfyUI draws with: what it takes, found in
        its slots, and why it cannot draw where it cannot."""
        slots = self.slots
        return DrawingModelInfo(
            name=self.path,
            label=self.label,
            references=len(slots.references) if slots is not None else 0,
            can_take_negative_prompt=slots is not None and slots.negative_prompt is not None,
            can_set_size=slots is not None and bool(slots.sizes),
            can_set_seed=slots is not None and slots.seed is not None,
            issue=self.issue,
        )


def label_of(path: str) -> str:
    """A workflow's path as ComfyUI's editor names it: without its
    extension."""
    return path.removesuffix(EXTENSION)

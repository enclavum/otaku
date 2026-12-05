"""What `app.integrations.resources` answers: its schemas, and the
builder that makes a drawing preset's from the integration's
description of it."""

from __future__ import annotations

from otaku.backend.base import Schema
from otaku.integrations import DrawingPresetInfo


class CardSite(Schema):
    """A site a card is fetched from by its page's link: its name, and
    the hosts its links name, the main one first."""

    name: str
    hosts: tuple[str, ...]


class DrawingPreset(Schema):
    """A drawing preset — a way an engine draws — as a frontend offers
    it: its name, the word it is chosen by (`comfyui/klein`); what to call
    it (`label`); the engine it draws on, by its id and what to call it
    (`engine`, `engine_label`); and why it cannot draw as configured, ""
    where it can (`issue`)."""

    name: str
    label: str
    engine: str
    engine_label: str
    issue: str


class WebSearch(Schema):
    """Where web search stands: whether it holds a key."""

    has_key: bool


def as_drawing_preset(name: str, info: DrawingPresetInfo) -> DrawingPreset:
    """The drawing preset named `name` as a frontend offers it, from what
    the drawing integration says it is and takes."""
    return DrawingPreset(name, info.label, info.engine, info.engine_label, info.issue)

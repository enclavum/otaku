"""The integrations: what otaku asks for something other than a
completion, one class each, all in the one registry (`ALL_INTEGRATIONS`)
— web search, whose one key its section of integrations.toml holds
(`WebSearch`); drawing, a subsection of its section per engine, the
engine named on every call (`DrawingHub`); otaku's own support desk
(`SupportDesk`); the sky's own facts (`Astronomy`); and the sites that
share character cards (`Cards`). The last three are not `configurable`:
the file gets no section for them. Every request one sends is written to
the integrations log the registry is bound with (`IntegrationSink`).

A new integration is a module, a subclass of `Integration` and its place
in the registry.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypeVar, cast

from otaku.integrations.astronomy import Astronomy
from otaku.integrations.base import Integration, IntegrationError, IntegrationSink
from otaku.integrations.cards import Cards, CardSourceError
from otaku.integrations.drawing import (
    DrawingAspect,
    DrawingHub,
    DrawingPresetInfo,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
)
from otaku.integrations.support import SupportDesk
from otaku.integrations.web_search import SearchResult, WebSearch
from otaku.settings.integrations import IntegrationConfig, IntegrationSettings

ALL_INTEGRATIONS: tuple[type[Integration], ...] = (
    Astronomy,
    Cards,
    DrawingHub,
    SupportDesk,
    WebSearch,
)

_T = TypeVar("_T", bound=Integration)

__all__ = [
    "ALL_INTEGRATIONS",
    "Astronomy",
    "CardSourceError",
    "Cards",
    "DrawingAspect",
    "DrawingHub",
    "DrawingPresetInfo",
    "DrawingProgress",
    "DrawingReference",
    "DrawingRequest",
    "DrawingResult",
    "DrawingStoppedError",
    "Integration",
    "IntegrationConfig",
    "IntegrationError",
    "Integrations",
    "SearchResult",
    "SupportDesk",
    "WebSearch",
    "default_sections",
]


@dataclass(frozen=True)
class Integrations:
    """Every integration as the app holds it, by id: each bound to its
    section of integrations.toml, or to the one it is founded with where
    the file has none, and to the integrations log their requests are
    written to (`integration_sink`). A key saved rebinds one
    (`backend.app.integrations`)."""

    by_id: Mapping[str, Integration]
    integration_sink: IntegrationSink | None = None

    @classmethod
    def bind(
        cls, settings: IntegrationSettings, *, integration_sink: IntegrationSink | None = None
    ) -> "Integrations":
        by_id: dict[str, Integration] = {}
        for kind in ALL_INTEGRATIONS:
            section = settings.integrations.get(kind.id) or kind.default_section()
            by_id[kind.id] = kind(section, integration_sink=integration_sink)
        return cls(by_id, integration_sink)

    def get(self, kind: type[_T]) -> _T:
        """The integration of class `kind`."""
        return cast(_T, self.by_id[kind.id])


def default_sections() -> dict[str, IntegrationConfig]:
    """Every configurable integration's section as founded — what first
    run writes, and what a later launch founds where missing, so the file
    shows where a key goes."""
    return {c.id: c.default_section() for c in ALL_INTEGRATIONS if c.configurable}

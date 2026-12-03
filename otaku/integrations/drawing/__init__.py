"""Drawing as an integration (`Drawing`): one section of
integrations.toml holding a subsection per engine — `[drawing.comfyui]`
— and every call naming the engine it asks, the story's choice, as web
search asks the engine its key belongs to. The engines all speak one
interface (`base`) — what a picture is asked with, what it answers, what
an engine can take — each a module of its own: ComfyUI (`comfyui`),
followed over a WebSocket client of otaku's own (`websocket`). No engine
is named outside this package but by the name a story chooses it by.
A new engine is a module here, a subclass of `DrawingEngine` and its
place in `_ENGINES`."""

import threading
from collections.abc import Callable

from otaku.integrations.base import Integration, IntegrationError, IntegrationSink
from otaku.integrations.drawing.base import (
    DrawingAspect,
    DrawingEngine,
    DrawingFacts,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
)
from otaku.integrations.drawing.comfyui import ComfyUI
from otaku.settings.integrations import IntegrationConfig

# Every engine, in the order a frontend offers them.
_ENGINES: tuple[type[DrawingEngine], ...] = (ComfyUI,)

__all__ = [
    "Drawing",
    "DrawingAspect",
    "DrawingFacts",
    "DrawingProgress",
    "DrawingReference",
    "DrawingRequest",
    "DrawingResult",
    "DrawingStoppedError",
]


class Drawing(Integration):
    """Drawing, bound to its section: each engine bound to its subsection
    (the one it is founded with where the file has none), and asked by
    its name on every call — what it takes (`facts`), a picture
    (`draw`), its memory given back (`release`)."""

    id = DrawingEngine.integration
    label = "Drawing"

    def __init__(
        self, config: IntegrationConfig, *, integration_sink: IntegrationSink | None = None
    ) -> None:
        super().__init__(config, integration_sink=integration_sink)
        self._engines = {
            engine.id: engine(
                config.subsections.get(engine.id) or engine.default_section(),
                integration_sink=integration_sink,
            )
            for engine in _ENGINES
        }

    @classmethod
    def default_section(cls) -> IntegrationConfig:
        """The section as founded: a subsection per engine, each its
        engine's founding."""
        return IntegrationConfig(
            name=cls.id,
            url="",
            subsections={engine.id: engine.default_section() for engine in _ENGINES},
        )

    def engines(self) -> tuple[str, ...]:
        """Every engine's name, the word a story chooses it by."""
        return tuple(self._engines)

    def facts(self, engine: str) -> DrawingFacts:
        """What the engine named `engine` takes. Raises IntegrationError
        for a name no engine has."""
        return self._engine(engine).facts()

    def draw(
        self,
        engine: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        """The picture `request` asks for, drawn by the engine named
        `engine`, `on_progress` told as it goes. Raises
        DrawingStoppedError once `cancelled` is set; IntegrationError for
        a name no engine has, and where the engine could not draw."""
        return self._engine(engine).draw(request, cancelled=cancelled, on_progress=on_progress)

    def release(self, engine: str) -> None:
        """Give back the memory the engine named `engine` holds between
        pictures, where it can. Raises IntegrationError."""
        self._engine(engine).release()

    def _engine(self, name: str) -> DrawingEngine:
        """The engine named `name`. Raises IntegrationError."""
        found = self._engines.get(name)
        if found is None:
            raise IntegrationError(
                f"there is no drawing engine {name!r}" if name else "no drawing engine is chosen"
            )
        return found

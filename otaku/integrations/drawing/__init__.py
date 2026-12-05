"""Drawing as an integration (`DrawingHub`): one section of
integrations.toml holding a subsection per ENGINE — `[drawing.comfyui]`,
how it is reached and what it reads of its own — and every call naming
the PRESET it draws by, a story's choice or a card portrait's. A preset
is a way an engine draws, which the engine offers and understands as it
needs — ComfyUI's are its workflows — named by the engine's id and the
engine's own name for it (`comfyui/klein`); the file names none. The
engines all speak one interface (`base`) — what a picture is asked
with, what it answers, what a preset can take — each a module of its
own: ComfyUI (`comfyui`), followed over a WebSocket client of otaku's
own (`websocket`). No engine is named outside this package but in the
name of a preset. A new engine is a module here, a subclass of
`DrawingEngine` and its place in `_ENGINES`."""

import threading
from collections.abc import Callable

from otaku.integrations.base import Integration, IntegrationError, IntegrationSink
from otaku.integrations.drawing.base import (
    DrawingAspect,
    DrawingEngine,
    DrawingPresetInfo,
    DrawingProgress,
    DrawingReference,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
)
from otaku.integrations.drawing.comfyui import ComfyUI
from otaku.settings.integrations import IntegrationConfig

# Every engine, in the order a frontend offers their presets.
_ENGINES: tuple[type[DrawingEngine], ...] = (ComfyUI,)

__all__ = [
    "DrawingAspect",
    "DrawingHub",
    "DrawingPresetInfo",
    "DrawingProgress",
    "DrawingReference",
    "DrawingRequest",
    "DrawingResult",
    "DrawingStoppedError",
]


class DrawingHub(Integration):
    """Drawing, bound to its section: each engine bound to its subsection
    (the one it is founded with where the file has none); the presets
    they offer (`presets`), and the engine offering the preset named on
    every call asked — what the preset is and takes (`describe`), a
    picture drawn by it (`draw`), the engine's memory given back
    (`release`)."""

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

    def engines(self) -> tuple[str, ...]:
        """Every engine's id, its subsection's name, in the order a
        frontend offers their presets."""
        return tuple(self._engines)

    @classmethod
    def default_section(cls) -> IntegrationConfig:
        """The section as founded: a subsection per engine, each its
        engine's founding."""
        return IntegrationConfig(
            name=cls.id,
            url="",
            subsections={engine.id: engine.default_section() for engine in _ENGINES},
        )

    def presets(self) -> tuple[str, ...]:
        """Every engine's presets by name, engine after engine, each in the
        order its engine offers them — the order a frontend offers them
        in."""
        return tuple(
            f"{engine.id}/{own}" for engine in self._engines.values() for own in engine.presets()
        )

    def describe(self, preset: str) -> DrawingPresetInfo:
        """What the preset named `preset` is and takes. Raises
        IntegrationError for a name no preset has."""
        engine, own = self._engine_of(preset)
        return engine.describe(own)

    def draw(
        self,
        preset: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        """The picture `request` asks for, drawn by the preset named
        `preset`, `on_progress` told as it goes. Raises
        DrawingStoppedError once `cancelled` is set; IntegrationError for
        a name no preset has, and where its engine could not draw."""
        engine, own = self._engine_of(preset)
        return engine.draw(own, request, cancelled=cancelled, on_progress=on_progress)

    def release(self, preset: str) -> None:
        """Give back the memory the preset's engine holds between
        pictures, where it can. Raises IntegrationError."""
        engine, _ = self._engine_of(preset)
        engine.release()

    def _engine_of(self, preset: str) -> tuple[DrawingEngine, str]:
        """The engine offering the preset named `preset`, and its own name
        for it. Raises IntegrationError for a name no preset has."""
        engine_id, _, own = preset.partition("/")
        engine = self._engines.get(engine_id)
        if engine is None or own not in engine.presets():
            raise IntegrationError(
                f"there is no drawing preset {preset!r}"
                if preset
                else "no drawing preset is chosen"
            )
        return engine, own

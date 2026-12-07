"""The Stable Diffusion WebUI API — AUTOMATIC1111, Forge, SD.Next,
stable-diffusion.cpp, llama-swap in front of one — an engine that only
draws. Everything about how a model draws — its sampler, steps, CFG — is
the server's, set up there: otaku sends the prompts, the size, the seed
and the reference pictures (`extra_images`, which stable-diffusion.cpp
reads and the rest pass over). Its listing is the checkpoints the server
lists (`/sdapi/v1/sd-models`) — llama-swap lists none there, so what it
serves instead (`/v1/models`) — each a drawing model sent by its name
twice: as the checkpoint to draw with, which AUTOMATIC1111 and Forge
switch to and keep (a name they have not, they pass over), and as the
model, which llama-swap starts a server by and the rest pass over.

One picture is one POST that answers with it (`/sdapi/v1/txt2img`).
While it runs, its progress and the picture so far are read
(`/sdapi/v1/progress` — through llama-swap, at the model's own address,
`/upstream/<model>/…`); a stop cuts it and interrupts it
(`/sdapi/v1/interrupt`).
"""

from __future__ import annotations

import base64
import threading
import uuid
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlencode

from otaku.providers.base.client import ProviderClient
from otaku.providers.base.drawing import (
    Drawing,
    DrawingModelInfo,
    DrawingProgress,
    DrawingRequest,
    DrawingResult,
    DrawingStoppedError,
    decode,
    sniff_media_type,
)
from otaku.providers.base.models import Listing, Locality, ModelInfo, ModelKind, ProviderModels
from otaku.providers.clients import local_engines_host
from otaku.providers.errors import ProviderError
from otaku.providers.transport.http import Http
from otaku.settings.providers import ProviderConfig

_MAX_REFERENCES = 4  # the most reference pictures sent along
_AREA = 1024 * 1024  # every picture's pixels, whatever the model
_CALL_TIMEOUT = 5.0  # a progress read or a stop late is given up
_CHECKPOINTS = "/sdapi/v1/sd-models"
_SERVED = "/v1/models"  # llama-swap's, where it stands in front
_TXT2IMG = "/sdapi/v1/txt2img"
_PROGRESS = "/sdapi/v1/progress"
_INTERRUPT = "/sdapi/v1/interrupt"


class SDWebUIModels(ProviderModels):
    """The checkpoints the server lists, each a drawing model — else, behind
    llama-swap, the models it serves."""

    def _list(self, http: Http) -> Listing:
        url = self._config.url
        try:
            answer = http.get(f"{url}{_CHECKPOINTS}")
            key = "title"
        except ProviderError as e:
            try:
                served = http.get(f"{url}{_SERVED}")
            except ProviderError:
                raise e from None
            answer = served.get("data") if isinstance(served, dict) else None
            key = "id"
        names = [
            each[key]
            for each in (answer if isinstance(answer, list) else ())
            if isinstance(each, dict) and isinstance(each.get(key), str)
        ]
        drawing = frozenset({ModelKind.DRAWING})
        return [ModelInfo(name, kinds=drawing) for name in dict.fromkeys(names)]


class SDWebUIDrawing(Drawing):
    """The WebUI API's txt2img, the checkpoint named with every picture."""

    def describe(self, name: str) -> DrawingModelInfo:
        return DrawingModelInfo(
            name=name,
            label=name,
            references=_MAX_REFERENCES,
            can_take_negative_prompt=True,
            can_set_size=True,
            can_set_seed=True,
        )

    def draw(
        self,
        name: str,
        request: DrawingRequest,
        *,
        cancelled: threading.Event,
        on_progress: Callable[[DrawingProgress], None],
    ) -> DrawingResult:
        sent = request.references[:_MAX_REFERENCES]
        task = f"otaku-{uuid.uuid4().hex}"
        width, height = request.aspect.size(_AREA)
        body: dict[str, Any] = {
            "prompt": request.positive_prompt,
            "negative_prompt": request.negative_prompt,
            "width": width,
            "height": height,
            "seed": request.seed,
            "batch_size": 1,
            "n_iter": 1,
            "save_images": False,
            "send_images": True,
            "id_task": task,  # stable-diffusion.cpp's progress tells this drawing's by it
            "model": name,
            "override_settings": {"sd_model_checkpoint": name},
            # kept loaded: a switch back after every picture would load twice
            "override_settings_restore_afterwards": False,
        }
        logged = dict(body)
        if sent:
            body["extra_images"] = [base64.b64encode(each.data).decode("ascii") for each in sent]
            logged["extra_images"] = [each.elided_data_uri for each in sent]
        paths = self._list_paths(_PROGRESS, name)
        last = DrawingProgress(0, 0)

        def read_progress() -> None:
            nonlocal paths, last
            paths, progress = self._read_progress(paths, task)
            if progress is not None and progress != last and (progress.total or progress.preview):
                last = progress
                on_progress(progress)

        try:
            data, media_type = self._post_picture(
                f"{self._config.url}{_TXT2IMG}",
                body,
                logged=logged,
                cancelled=cancelled,
                find_picture=self._find_picture,
                meanwhile=read_progress,
            )
        except DrawingStoppedError:
            self._interrupt(name)
            raise
        return DrawingResult(data, media_type, references=len(sent))

    def _find_picture(self, answer: object) -> tuple[bytes, str] | None:
        """The first picture a txt2img answer holds, and its media type by
        its first bytes; None for none."""
        images = answer.get("images") if isinstance(answer, dict) else None
        data = decode(images[0]) if isinstance(images, list) and images else None
        return (data, sniff_media_type(data)) if data is not None else None

    def _list_paths(self, path: str, model: str) -> tuple[str, ...]:
        """Where a call beside the drawing is asked: the server's own
        `path`, then — behind llama-swap, which passes on only the
        drawing — the model's own address."""
        return (path, f"/upstream/{quote(model, safe='/')}{path}")

    def _read_progress(
        self, paths: tuple[str, ...], task: str
    ) -> tuple[tuple[str, ...], DrawingProgress | None]:
        """The drawing's progress as the first of `paths` that serves it
        reads it, and the paths to read it at from now on: that one alone
        once one has served it; all of them, tried again next time, until
        one does. Each read quiet: one that fails is passed over."""
        query = urlencode({"id_task": task})
        for path in paths:
            answer = self._http.get(
                f"{self._config.url}{path}?{query}", quiet=True, timeout=_CALL_TIMEOUT
            )
            state = answer.get("state") if isinstance(answer, dict) else None
            if isinstance(answer, dict) and isinstance(state, dict):
                step, total = state.get("sampling_step"), state.get("sampling_steps")
                return (path,), DrawingProgress(
                    step if isinstance(step, int) else 0,
                    total if isinstance(total, int) else 0,
                    decode(answer.get("current_image")),
                )
        return paths, None

    def _interrupt(self, model: str) -> None:
        """Interrupt the drawing where it runs — best-effort: the stop
        stands whatever the server answers."""
        for path in self._list_paths(_INTERRUPT, model):
            answer = self._http.post(
                f"{self._config.url}{path}", {}, quiet=True, timeout=_CALL_TIMEOUT
            )
            if answer is not None:
                return


class SDWebUIClient(ProviderClient):
    id = "sdwebui"
    label = "SD WebUI"
    locality = Locality.LOCAL
    models_class = SDWebUIModels
    drawing_class = SDWebUIDrawing

    @classmethod
    def autoconfigure(cls) -> ProviderConfig:
        # The port AUTOMATIC1111, Forge and SD.Next listen on.
        return ProviderConfig(name=cls.id, url=f"http://{local_engines_host()}:7860")

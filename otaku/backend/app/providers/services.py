"""The providers as the app holds them: the model pinned for each role —
the writing one, the model in use, switched — by name; every provider
in a scope asked for its models; a provider's own section — its url and
key — and the models it loads.

A provider's edits write providers.toml surgically, seal an api key
first (encryption's sealing plane), and update the running registry in
the same call, so an edit is live at once; an edit the file would not
take is refused, and nothing changed.
"""

import contextlib
from dataclasses import dataclass, replace
from typing import Literal

from otaku.backend.app.core.services import App
from otaku.backend.errors import Invalid, NotFound, Unavailable
from otaku.encryption import SealedError, seal
from otaku.formatting import toml_key, toml_scalar
from otaku.providers import (
    ALL_CLIENTS,
    Locality,
    ModelInfo,
    ModelKind,
    OpenAIClient,
    ProviderConfig,
    ProviderFailure,
    ProviderInfo,
)
from otaku.settings.migrations import PROMPT_CACHE_ROW, surgery
from otaku.settings.state import ModelRef, ModelRole

# The two fields of a section a panel edits.
ProviderField = Literal["url", "api_key"]


@dataclass(frozen=True)
class _ModelPin:
    """What a role's pin takes and says: the kind of model it asks, and
    the sentences for a model pinned, pinned already, and none pinned,
    now or already — the writing one never unpinned, refused instead.
    `{spec}` is the model's."""

    kind: ModelKind
    pinned: str
    pinned_already: str
    unpinned: str
    unpinned_already: str


_MODEL_PINS = {
    ModelRole.WRITING: _ModelPin(
        ModelKind.COMPLETION,
        "Switched to {spec}.",
        "Already using {spec}.",
        "",
        "A story always has a model: choose another one instead.",
    ),
    ModelRole.EXTRACTION: _ModelPin(
        ModelKind.COMPLETION,
        "Lore extraction uses {spec}.",
        "Lore extraction already uses {spec}.",
        "Lore extraction uses the model you play with.",
        "Lore extraction already uses the model you play with.",
    ),
    ModelRole.DICTATION: _ModelPin(
        ModelKind.DICTATION,
        "Dictation now uses {spec}.",
        "Dictation already uses {spec}.",
        "Dictation model unset.",
        "No dictation model is set.",
    ),
    ModelRole.DECISION: _ModelPin(
        ModelKind.DECISION,
        "Decisions now use {spec}.",
        "Decisions already use {spec}.",
        "Decision model unset.",
        "No decision model is set.",
    ),
    ModelRole.ILLUSTRATION: _ModelPin(
        ModelKind.DRAWING,
        "The illustrator now uses {spec}.",
        "The illustrator already uses {spec}.",
        "Illustration model unset.",
        "No illustration model is chosen.",
    ),
    ModelRole.PORTRAITS: _ModelPin(
        ModelKind.DRAWING,
        "Card portraits are now drawn with {spec}.",
        "Card portraits are already drawn with {spec}.",
        "Card portraits are drawn with the illustration model.",
        "Card portraits already use the illustration model.",
    ),
}
# What a model of the wrong kind is told, by the kind it is not.
_NOT_OF_KIND = {
    ModelKind.COMPLETION: "{spec} is not a chat model.",
    ModelKind.DICTATION: "{spec} does not take dictation.",
    ModelKind.DECISION: "{spec} is not a decision model.",
    ModelKind.DRAWING: "{spec} does not draw.",
}


@dataclass(frozen=True)
class Listing:
    """Every provider in a scope asked: the panel's order — the supported
    providers in their own, then any other configured by name — which
    are configured, which were asked, the answers of those that answered
    and, for each asked that could not, the package's sentence for why —
    a dead server, a rejected key, an error status."""

    order: tuple[str, ...]
    configured: frozenset[str]
    asked: frozenset[str]
    rows: tuple[ProviderInfo, ...]
    failures: dict[str, str]


# ---------- the models in use ----------


def pin_model(app: App, role: ModelRole, provider: str, name: str) -> str:
    """A model of its own for `role` — any the picker lists of the kind
    the role asks, the writing one included — remembered as its provider
    lists it (`_listed`), as given where it has not listed it. The
    writing one is the model in use: the story is kept (compare models on
    one prompt: switch, then regenerate) and the model made current, what
    its saved settings had to be told joining the sentence
    (`App._make_current`); another role's stays when that one changes,
    but for an extraction model it becomes, saved apart no more
    (`settings.state.save`). Raises Refused for a provider that is not
    configured, a listed model not of the role's kind, and a pin that
    could not be saved."""
    pin = _MODEL_PINS[role]
    model = listed_model(app, provider, name, pin.kind)
    if app._model(role) == model:
        return pin.pinned_already.format(spec=model.spec)
    app._update_state_config(models={**app._state_config().models, role: model.spec})
    said = pin.pinned.format(spec=model.spec)
    return " ".join([said, *app._make_current()]) if role is ModelRole.WRITING else said


def unpin_model(app: App, role: ModelRole) -> str:
    """The model pinned for `role` forgotten: extraction asks the writing one
    again, dictation has none, nor have decisions. Raises Invalid for the
    writing one: a story always has one, so the way off it is another."""
    pin = _MODEL_PINS[role]
    if role is ModelRole.WRITING:
        raise Invalid(pin.unpinned_already)
    saved = app._state_config().models
    if role not in saved:
        return pin.unpinned_already
    app._update_state_config(
        models={held: spec for held, spec in saved.items() if held is not role}
    )
    return pin.unpinned


def listed_model(app: App, provider: str, name: str, kind: ModelKind) -> ModelRef:
    """The model a write names for a use of `kind`, as its provider lists
    it (`_listed`), as given where it has not listed it — what a pin and
    a story's own model are held to. Raises NotFound for a provider that
    is not configured, and Invalid for a listed model not of `kind`."""
    if provider not in app._providers.list():
        raise NotFound(f"Unknown provider {provider!r}.")
    found = _listed(app, provider, name)
    model = ModelRef(provider, found.name if found is not None else name)
    if found is not None and kind not in found.kinds:
        raise Invalid(_NOT_OF_KIND[kind].format(spec=model.spec))
    return model


def _listed(app: App, provider: str, model: str) -> ModelInfo | None:
    """`model`'s row as `provider` lists it — Ollama lists a bare name
    under its ":latest" tag: a local engine asked at once, as
    `App._make_current` asks it, anything else answering from what it
    last listed; None where it has not listed the model."""
    client = app._providers.get(provider)
    if client is None:
        return None
    if client.locality is Locality.LOCAL:
        with contextlib.suppress(Exception):
            return client.models.get(model)
        return None
    return client.models.cached(model)


# ---------- the listing ----------


def list_providers(app: App, *, scope: str = "", probe: bool = True) -> Listing:
    """Every provider in `scope` asked for its models — "" all of them,
    "local" all but the hosted catalogs, "cloud" the catalogs and the
    generic provider (whose url could point anywhere), a provider's name
    that one alone; a provider no section is written for has nothing to
    ask. `probe` False asks nobody: each configured provider's models as
    its last listing left them, in memory, where one did (`read_cached_info`).
    Raises NotFound for a name no provider answers to."""
    registry = app._providers
    configured = frozenset(registry.list())
    catalogs = {cls.id for cls in ALL_CLIENTS.values() if cls.locality is not Locality.LOCAL}
    everyone = set(ALL_CLIENTS) | configured
    if scope == "local":
        asked = everyone - catalogs
    elif scope == "cloud":
        asked = catalogs
    elif scope:
        asked = {scope} & everyone
        if not asked:
            raise NotFound(f"No provider is named {scope}.")
    else:
        asked = everyone
    if not probe:
        last = (registry.read_cached_info(name) for name in registry.list())
        return Listing(
            order=(*ALL_CLIENTS, *sorted(configured - set(ALL_CLIENTS))),
            configured=configured,
            asked=frozenset(),
            rows=tuple(info for info in last if info is not None),
            failures={},
        )
    answers = registry.map(registry.info, [name for name in registry.list() if name in asked])
    return Listing(
        order=(*ALL_CLIENTS, *sorted(configured - set(ALL_CLIENTS))),
        configured=configured,
        asked=frozenset(asked),
        rows=tuple(answer for answer in answers if isinstance(answer, ProviderInfo)),
        failures={
            answer.id: answer.message for answer in answers if isinstance(answer, ProviderFailure)
        },
    )


# ---------- a provider's own section ----------


def get_provider(app: App, name: str) -> tuple[ProviderConfig, bool]:
    """A provider's section as it stands — the one written, or the
    supported provider's default where none is yet — and whether one is
    written; nothing asked of its server. Raises NotFound for a name no
    supported provider answers to: a section is its provider's name."""
    cls = ALL_CLIENTS.get(name)
    if cls is None:
        raise NotFound(f"No supported provider is named {name}.")
    written = app._providers.configs.get(name)
    return (written if written is not None else cls.autoconfigure()), written is not None


def update_provider(
    app: App, name: str, *, url: str | None = None, api_key: str | None = None
) -> str:
    """A provider's url or api key saved, or forgotten where given as "":
    sealed (a key), written surgically into providers.toml in ONE write
    (a missing section is founded — how a cloud provider is added), live
    in the registry at once. None leaves a field as it is. Raises
    Refused for a name no supported provider answers to, nothing to
    change, a key that could not be sealed, and a write the file would
    not take — nothing changed, the registry included. Answers the
    sentence that says what was done."""
    given: tuple[tuple[ProviderField, str | None], ...] = (("url", url), ("api_key", api_key))
    fields = {attr: value.strip() for attr, value in given if value is not None}
    if not fields:
        raise Invalid("Nothing to change — send a url or an api_key.")
    get_provider(app, name)  # a name no provider answers to is refused before anything
    written = app._providers.configs.get(name)
    config = written if written is not None else ALL_CLIENTS[name].autoconfigure()
    edits = []
    said = []
    for attr, value in fields.items():
        word = attr.replace("_", " ")
        if not value:
            said.append(f"Cleared {word} for {name}.")
            if getattr(config, attr):
                edits.append(surgery.set_key(name, attr, f'{attr} = ""'))
                config = replace(config, **{attr: ""})
            continue
        said.append(f"Saved {word} for {name}.")
        if attr == "url":
            value = value.rstrip("/")
            if written is not None and written.url == value:
                continue  # the url as it stands: saved, with nothing to write
            line = f"url = {toml_scalar(value)}"
        else:
            try:
                sealed = seal(
                    value, key_file=app._paths.config_key_file, service=app._paths.keychain_service
                )
            except SealedError as e:
                raise Unavailable(f"Save failed: {e}") from e
            line = f"api_key = {toml_scalar(sealed)}"
        edits.append(surgery.set_key(name, attr, line))
        config = replace(config, **{attr: value})
    if edits:
        # A provider not in providers.toml yet gets its section written
        # first — how a cloud provider is added deliberately. One that
        # honours cache breakpoints is founded with the prompt_cache row,
        # the line the upgrade migration writes, so the setting is
        # visible however the section got there. The name is QUOTED, as
        # every other writer of this file quotes it: a section header
        # built by concatenation is a way to write any row anywhere in
        # the file, and this one takes its name from a request.
        block = f"[{toml_key(name)}]\nurl = {toml_scalar(config.url)}\n" + 'api_key = ""'
        engine = ALL_CLIENTS[name]
        if issubclass(engine, OpenAIClient) and engine.completion_class.can_mark_cache:
            block += "\n" + PROMPT_CACHE_ROW
        if not surgery.update_providers(
            app._paths.providers_file,
            app._paths.config_backups_dir,
            [surgery.ensure_section(name, block), *edits],
        ):
            saving = any(fields.values())
            raise Unavailable(
                "Not saved — providers.toml could not be written."
                if saving
                else "Not forgotten — providers.toml could not be written."
            )
        app._providers.update(config)
    return " ".join(said)


# ---------- the models a provider loads ----------

"""The integration sections: integrations.toml — the [NAME] tables and
their type. `IntegrationConfig` lives HERE (integration settings are
settings); the integrations package imports it, and nothing converts in
between. A section either holds its own rows, or holds subsections
alone, one per part of the integration — `[drawing.comfyui]`, an
engine's — each read and rendered as a section of its own."""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from otaku.formatting import toml_key, toml_scalar
from otaku.settings import read_settings
from otaku.settings.config import ConfigError


@dataclass(frozen=True)
class IntegrationConfig:
    """One integration as configured: a service otaku asks for something
    other than a completion, at its url ("" where its class fixes it),
    with its key; the section's other values as written, each read by
    its own integration (`values`); and its subsections by name, each
    configured as a section is (`subsections`)."""

    name: str
    url: str
    api_key: str = ""
    values: Mapping[str, str] = field(default_factory=dict)
    subsections: Mapping[str, "IntegrationConfig"] = field(default_factory=dict)


@dataclass(frozen=True)
class IntegrationSettings:
    """The integration settings as read: each integration's config by
    name."""

    integrations: dict[str, IntegrationConfig] = field(default_factory=dict)


def load(path: Path) -> IntegrationSettings:
    """The [NAME] sections; an empty file holds none. Raises ConfigError
    — the file is hand-edited, so errors must be human."""
    try:
        raw = tomllib.loads(read_settings(path))
    except FileNotFoundError as e:
        raise ConfigError(f"{path} does not exist") from e
    except UnicodeDecodeError as e:
        raise ConfigError(f"{path}: not valid UTF-8 — save the file as UTF-8") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: invalid TOML — {e}") from e
    configs = {
        str(name): _to_config(str(name), entry)
        for name, entry in raw.items()
        if isinstance(entry, dict)
    }
    return IntegrationSettings(configs)


def render(configs: dict[str, IntegrationConfig]) -> str:
    """integrations.toml text — one top-level [name] section per
    integration; what first run writes."""
    lines = [
        "# otaku integrations — one [name] section per service otaku asks for",
        "# something other than a completion. Api keys are stored sealed.",
    ]
    for config in configs.values():
        lines += ["", section_block(config)]
    return "\n".join(lines) + "\n"


def section_block(config: IntegrationConfig, parent: str = "") -> str:
    """One integration's section as the file renders it — the rows a
    launch founds it with, and a key save founds it with where a hand
    edit dropped it (`surgery.ensure_section`); a url row only where
    there is one, then the key and the values. A section holding
    subsections renders as them alone, each under `parent.name`."""
    header = f"{parent}{toml_key(config.name)}"
    if config.subsections:
        return "\n\n".join(section_block(sub, f"{header}.") for sub in config.subsections.values())
    rows = [f"[{header}]"]
    if config.url:
        rows.append(f"url = {toml_scalar(config.url)}")
    rows.append(f"api_key = {toml_scalar(config.api_key)}")
    rows += [f"{toml_key(key)} = {toml_scalar(value)}" for key, value in config.values.items()]
    return "\n".join(rows)


def leaf_sections(config: IntegrationConfig) -> dict[str, str]:
    """The sections a config renders as, by their dotted names: its own,
    or each of its subsections' — what a launch founds one by one, so an
    engine added to an integration later is founded in a file that has
    the others."""
    if not config.subsections:
        return {config.name: section_block(config)}
    return {
        f"{config.name}.{sub.name}": section_block(sub, f"{toml_key(config.name)}.")
        for sub in config.subsections.values()
    }


def _to_config(name: str, entry: dict[str, object]) -> IntegrationConfig:
    """One section as read: its own rows, and its tables as subsections."""
    return IntegrationConfig(
        name=name,
        url=str(entry.get("url", "")).rstrip("/"),
        api_key=str(entry.get("api_key", "")),
        values={
            str(key): str(value)
            for key, value in entry.items()
            if key not in ("url", "api_key") and not isinstance(value, dict | list)
        },
        subsections={
            str(key): _to_config(str(key), value)
            for key, value in entry.items()
            if isinstance(value, dict)
        },
    )

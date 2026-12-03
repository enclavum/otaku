"""The launch step over integrations.toml: every configurable
integration keeps a section — what first run writes, ensured thereafter,
so an integration the app learned after this install still shows where
its key goes; an integration of several parts keeps one per part, its
subsections (`[drawing.comfyui]`), each ensured alone. Present sections
are never touched; like every migration this converges, so a deleted
section returns."""

from pathlib import Path

from otaku.settings.integrations import IntegrationConfig, leaf_sections
from otaku.settings.migrations.surgery import ensure_section, update_settings_file


def ensure_integrations(
    path: Path, backups_dir: Path, defaults: dict[str, IntegrationConfig]
) -> None:
    changes = [
        ensure_section(name, block)
        for config in defaults.values()
        for name, block in leaf_sections(config).items()
    ]
    update_settings_file(path, backups_dir, changes)

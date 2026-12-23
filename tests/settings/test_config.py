"""The config surface's pure parts: `to_toml` renders a configuration
as the config.toml text, which above all must parse back as TOML with
every section present. (The old `serves` check moved to the launch —
scenario territory now.)"""

import tomllib

from otaku.settings.config import Config


class TestToToml:
    def test_the_states_tab_row_follows_the_thinking_row(self) -> None:
        rows = [row.split(" ")[0] for row in Config(show_states_tab=True).to_toml().splitlines()]
        assert rows.index("show_states_tab") == rows.index("show_thinking") + 1
        assert tomllib.loads(Config(show_states_tab=True).to_toml())["terminal"]["show_states_tab"]

    def test_renders_valid_toml_without_providers(self) -> None:
        parsed = tomllib.loads(Config().to_toml())
        assert "providers" not in parsed  # they live in providers.toml

    def test_every_section_is_present(self) -> None:
        parsed = tomllib.loads(Config().to_toml())
        sections = ("settings", "terminal", "context", "lore_extraction", "database", "encryption")
        for section in sections:
            assert section in parsed, section

    def test_values_roundtrip(self) -> None:
        parsed = tomllib.loads(Config().to_toml())
        assert parsed["lore_extraction"]["enabled"] is True
        assert parsed["lore_extraction"]["scene_min_chars"] == 6000
        assert parsed["terminal"]["dialogue_color"] == "auto"
        assert parsed["terminal"]["dialogue_bold"] is False
        assert parsed["terminal"]["wrap_mode"] == "off"  # the rows the terminal's unasked
        assert parsed["terminal"]["serve"] is False  # the chat serves nothing unasked
        assert parsed["terminal"]["show_thinking"] is False  # the thinking folded unasked
        assert parsed["terminal"]["show_states_tab"] is False  # the dossier's States tab hidden
        assert parsed["settings"]["check_updates"] is True  # on until turned off

"""The integration sections' pure part: `render` writes integrations.toml
— one top-level [name] section per integration — round-trip exact, and
`section_block` is the block a launch founds a missing section with: a
url row only where there is a url, the key, then the values. A section
of several parts renders as its subsections alone, each under its
parent's name (`[drawing.comfyui]`), and is founded one subsection at a
time (`leaf_sections`)."""

import tomllib

from otaku.settings.integrations import IntegrationConfig, leaf_sections, render, section_block


class TestRender:
    def test_one_top_level_section_per_integration(self) -> None:
        configs = {
            "web_search": IntegrationConfig("web_search", "", "sealed:k"),
            "proxy": IntegrationConfig("proxy", "https://x.test/api"),
        }
        parsed = tomllib.loads(render(configs))
        assert parsed == {
            "web_search": {"api_key": "sealed:k"},
            "proxy": {"url": "https://x.test/api", "api_key": ""},
        }

    def test_nothing_configured_renders_no_section(self) -> None:
        assert tomllib.loads(render({})) == {}

    def test_the_block_is_what_the_file_renders(self) -> None:
        keyless = IntegrationConfig("web_search", "")
        assert section_block(keyless) == '[web_search]\napi_key = ""'
        with_url = IntegrationConfig("proxy", "https://x.test/api", "sealed:k")
        assert (
            section_block(with_url) == '[proxy]\nurl = "https://x.test/api"\napi_key = "sealed:k"'
        )
        whole = render({"web_search": keyless, "proxy": with_url})
        assert section_block(keyless) in whole and section_block(with_url) in whole

    def test_a_value_with_a_quote_survives_the_round_trip(self) -> None:
        config = IntegrationConfig("proxy", 'https://x/"q"', 'k"1')
        assert tomllib.loads(render({"proxy": config}))["proxy"] == {
            "url": 'https://x/"q"',
            "api_key": 'k"1',
        }

    def test_a_sections_values_follow_its_key(self) -> None:
        config = IntegrationConfig("comfyui", "http://x", values={"workflow": "klein", "model": ""})
        assert section_block(config) == (
            '[comfyui]\nurl = "http://x"\napi_key = ""\nworkflow = "klein"\nmodel = ""'
        )


class TestSubsections:
    def test_a_section_of_parts_renders_as_its_subsections_alone(self) -> None:
        parsed = tomllib.loads(render({"drawing": DRAWING}))
        assert parsed == {
            "drawing": {
                "comfyui": {"url": "http://127.0.0.1:8188", "api_key": "", "workflow": "klein"},
                "other": {"api_key": "sealed:k"},
            }
        }

    def test_each_part_is_founded_alone_under_its_dotted_name(self) -> None:
        sections = leaf_sections(DRAWING)
        assert list(sections) == ["drawing.comfyui", "drawing.other"]
        assert sections["drawing.comfyui"].startswith("[drawing.comfyui]\n")
        assert tomllib.loads(sections["drawing.other"]) == {
            "drawing": {"other": {"api_key": "sealed:k"}}
        }

    def test_a_section_of_its_own_rows_is_founded_whole(self) -> None:
        keyless = IntegrationConfig("web_search", "")
        assert leaf_sections(keyless) == {"web_search": section_block(keyless)}


# A section of two parts: an engine with a url and a value, one with a key.
DRAWING = IntegrationConfig(
    "drawing",
    "",
    subsections={
        "comfyui": IntegrationConfig(
            "comfyui", "http://127.0.0.1:8188", values={"workflow": "klein"}
        ),
        "other": IntegrationConfig("other", "", "sealed:k"),
    },
)

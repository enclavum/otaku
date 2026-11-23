"""The launch's reading of the update check: the version found announced
is named on the banner only where it is later than this otaku, compared
number by number, a release later than its pre-releases (PEP 440's
`aN`, `bN`, `rcN`)."""

import pytest

from otaku.backend import launch


class TestNewerVersion:
    @pytest.fixture(autouse=True)
    def _running(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(launch, "__version__", "0.9.0")

    def test_a_later_version_is_named(self) -> None:
        assert launch._newer_version("0.9.1") == "0.9.1"
        assert launch._newer_version("1.0.0") == "1.0.0"

    def test_each_number_is_compared_as_a_number(self) -> None:
        assert launch._newer_version("0.10.0") == "0.10.0"

    def test_the_same_or_an_earlier_version_is_not(self) -> None:
        assert launch._newer_version("0.9.0") == ""
        assert launch._newer_version("0.8.9") == ""

    def test_a_pre_release_of_a_later_version_is_named(self) -> None:
        assert launch._newer_version("0.10.0rc1") == "0.10.0rc1"

    def test_a_pre_release_of_this_version_is_not(self) -> None:
        assert launch._newer_version("0.9.0rc1") == ""

    def test_a_release_is_named_to_its_pre_release(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(launch, "__version__", "0.11.0rc1")
        assert launch._newer_version("0.11.0") == "0.11.0"
        assert launch._newer_version("0.11.1") == "0.11.1"
        assert launch._newer_version("0.10.0") == ""

    def test_pre_releases_go_alpha_beta_rc_each_by_its_number(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(launch, "__version__", "0.11.0b2")
        assert launch._newer_version("0.11.0b3") == "0.11.0b3"
        assert launch._newer_version("0.11.0b10") == "0.11.0b10"
        assert launch._newer_version("0.11.0rc1") == "0.11.0rc1"
        assert launch._newer_version("0.11.0b2") == ""
        assert launch._newer_version("0.11.0b1") == ""
        assert launch._newer_version("0.11.0a9") == ""

    def test_nothing_known_or_spelled_otherwise_is_not(self) -> None:
        assert launch._newer_version("") == ""
        assert launch._newer_version("0.10.0-rc1") == ""
        assert launch._newer_version("0.10") == ""
        assert launch._newer_version("0.10.0.dev1") == ""

    def test_this_otaku_spelled_otherwise_names_nothing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(launch, "__version__", "0.11.0.dev1")
        assert launch._newer_version("1.0.0") == ""

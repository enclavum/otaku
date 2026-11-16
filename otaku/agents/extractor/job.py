"""What the extractor agent's runs take and give: the job
(`ExtractorJob`) and the settings a run runs under
(`ExtractionSettings`), and the result (`ExtractorResult`) with its
status and what the run wrote (`ExtractorReport`).
"""

from __future__ import annotations

import enum
from collections.abc import Hashable
from dataclasses import dataclass, field

from otaku.agents.base.job import AgentJobResult


@dataclass(frozen=True)
class ExtractorJob:
    """One pass to run: the story to extract from, the model extraction
    asks — its provider and its name, the engine's row asked for once it
    is loaded — and how. The settings ride the job, so the agent reads no
    settings files."""

    provider: str
    model: str
    force: bool  # the manual close: gate and settle margin dropped
    story_id: int
    settings: ExtractionSettings

    @property
    def key(self) -> tuple[Hashable, ...]:
        """One pass per story: the newest covers the whole unextracted tail."""
        return (self.story_id,)

    @property
    def label(self) -> str:
        return f"story {self.story_id}"


@dataclass(frozen=True)
class ExtractionSettings:
    """What one pass runs under — the templates and the gates, bundled
    so they travel together (a job's field, a pass's argument)."""

    extract_template: str
    scene_history_template: str
    journal_history_template: str
    settle: int
    min_chars: int
    min_messages: int


class ExtractorStatus(enum.Enum):
    """How an extractor run ended."""

    NO_STORY = "nothing to extract from"
    TOO_SHORT = "not enough new play yet"
    CANCELLED = "cancelled"
    FAILED = "extraction failed"  # didn't parse, or the request errored
    CLOSED = "scene closed"


@dataclass
class ExtractorReport:
    """What one pass wrote — every counter the callers report from."""

    scenes: int = 0
    journals: int = 0  # journal entries written
    histories: int = 0  # character history rollups rebuilt
    scene_histories: int = 0  # story-so-far rollups rebuilt
    characters: list[str] = field(default_factory=list)  # new cast members
    attributed: int = 0  # messages given a speaker by the extraction
    skipped: int = 0  # malformed extraction items dropped
    last_scene_title: str = ""  # the newest closed scene's title, for the report


@dataclass(frozen=True)
class ExtractorResult(AgentJobResult):
    """What an extractor run returns: how it ended (`status`), what it
    wrote, and whether it asked its model, which may have pushed the
    turns' out of an engine's memory; a crash's error is the exception's
    type."""

    status: ExtractorStatus
    report: ExtractorReport
    asked: bool = False

    @property
    def failed(self) -> bool:
        return self.status is ExtractorStatus.FAILED

    @property
    def cancelled(self) -> bool:
        return self.status is ExtractorStatus.CANCELLED

    @property
    def summary(self) -> str:
        """The status, a closed pass's counts, a crash's type."""
        report = self.report
        if self.status is ExtractorStatus.CLOSED:
            return (
                f"{self.status.value} — {report.scenes} scene(s), {report.journals} journal "
                f"entries, {report.histories} history rollup(s)"
            )
        return f"{self.status.value} ({self.error})" if self.error else self.status.value

"""The extractor agent (`Extractor`) takes a story's job once the reader
has gone quiet, or at once for a forced close, and runs it as one run
(`ExtractorRun`). A user call on its engine stops the pass at its next
piece and puts the job back: a pass is self-healing — each scene it
closes commits on its own, the next pass plans the whole unextracted
tail again, and the histories catch up wherever one is missing — so a
stopped pass loses only the step in flight.
"""

from dataclasses import replace

from otaku.agents.base.agent import Agent, AgentPolicy
from otaku.agents.base.run import AgentRunContext
from otaku.agents.extractor.job import (
    ExtractorJob,
    ExtractorReport,
    ExtractorResult,
    ExtractorStatus,
)
from otaku.agents.extractor.run import ExtractorRun
from otaku.providers import ProviderError


class Extractor(Agent):
    """The extractor agent: a story's pass once the reader has been quiet
    for `idle_seconds` — at once for a forced close."""

    name = "extractor"
    job_type = ExtractorJob

    def __init__(self, *, idle_seconds: float) -> None:
        self.policy = AgentPolicy(priority=3, idle_seconds=idle_seconds)

    def run(self, job: ExtractorJob, context: AgentRunContext) -> ExtractorResult:
        """One pass. A failed one's reason — the last line it showed — is
        the agent's error."""
        client = context.providers.get(job.provider)
        if client is None:
            raise ProviderError(f"Unknown provider {job.provider!r}.")
        said = ""

        def progress(line: str) -> None:
            nonlocal said
            said = line or said
            context.say(line)

        extraction = ExtractorRun(
            context.store,
            client,
            job.model,
            job.story_id,
            settings=job.settings,
            cancel=context.cancelled,
            progress=progress,
            log=context.log,
        )
        result = extraction.run(force=job.force)
        if result.failed:
            context.fail(said)
        return result

    def crashed(self, job: ExtractorJob, error: str) -> ExtractorResult:
        return ExtractorResult(ExtractorStatus.FAILED, ExtractorReport(), error=error)

    def dropped(self, job: ExtractorJob) -> ExtractorResult:
        return ExtractorResult(ExtractorStatus.CANCELLED, ExtractorReport())

    def merged(self, older: ExtractorJob, newer: ExtractorJob) -> ExtractorJob:
        """A pass replacing a forced one is forced too: the reader asked for
        it, and a turn's pass must not turn it into one that waits."""
        return replace(newer, force=True) if older.force else newer

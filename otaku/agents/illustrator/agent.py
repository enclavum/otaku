"""The illustrator agent (`Illustrator`) runs the prompt job, what to
draw (`IllustratorPromptRun`), then the one drawing made of it
(`IllustratorDrawRun`), one job each, after the other agents' due jobs —
unless the reader asked for it, which submits them prioritized
(`AgentRunner.submit`). A user call on the prompt job's engine makes it
give way, and the job is put back; a drawing asks no provider's
engine."""

from otaku.agents.base.agent import Agent, AgentPolicy
from otaku.agents.base.run import AgentRunContext
from otaku.agents.illustrator.job import (
    IllustratorBaseJob,
    IllustratorDrawJob,
    IllustratorPromptJob,
    IllustratorResult,
    IllustratorStatus,
)
from otaku.agents.illustrator.run import IllustratorDrawRun, IllustratorPromptRun
from otaku.logging import LogLevel


class Illustrator(Agent):
    """The illustrator agent: what to draw, then the drawing. A prompt job
    that failed, found no room or its model not loaded, or not found — a
    story's own whose provider is gone — and a drawing that failed leave
    the agent's error."""

    name = "illustrator"
    job_type = IllustratorBaseJob
    policy = AgentPolicy(priority=4)

    def run(self, job: IllustratorBaseJob, context: AgentRunContext) -> IllustratorResult:
        """One prompt job or one drawing, said on the status line while it
        runs."""
        if isinstance(job, IllustratorPromptJob):
            return self._run_prompt_job(job, context)
        assert isinstance(job, IllustratorDrawJob)  # the agent's two kinds of job
        return self._run_draw_job(job, context)

    def _run_prompt_job(
        self, job: IllustratorPromptJob, context: AgentRunContext
    ) -> IllustratorResult:
        """What to draw, asked of the job's model — skipped where its
        provider is gone."""
        client = context.providers.get_openai_client(job.provider)
        if client is None:
            spec = f"{job.provider}/{job.model}"
            context.log(f"skipped (story {job.story_id}): {spec} is not found", LogLevel.WARNING)
            context.fail(f"illustrator skipped: {spec} is not found")
            return IllustratorResult(IllustratorStatus.NOT_FOUND)
        context.say("deciding what to draw…")
        result = IllustratorPromptRun(
            context.store, client, job, cancel=context.cancelled, log=context.log
        ).run()
        if result.status is IllustratorStatus.FAILED:
            context.fail(f"illustrator failed ({result.error})")
        elif result.status is IllustratorStatus.NO_ROOM:
            context.fail("illustrator skipped: the story fills the context")
        elif result.status is IllustratorStatus.NOT_LOADED:
            context.fail(f"illustrator skipped: {job.model} is not loaded")
        return result

    def _run_draw_job(self, job: IllustratorDrawJob, context: AgentRunContext) -> IllustratorResult:
        """One drawing, by the job's engine."""
        context.say("drawing…")
        result = IllustratorDrawRun(
            job, cancel=context.cancelled, log=context.log, say=context.say
        ).run()
        if result.status is IllustratorStatus.FAILED:
            context.fail(f"illustrator failed ({result.error})")
        return result

    def crashed(self, job: IllustratorBaseJob, error: str) -> IllustratorResult:
        return IllustratorResult(IllustratorStatus.FAILED, error=error)

    def dropped(self, job: IllustratorBaseJob) -> IllustratorResult:
        return IllustratorResult(IllustratorStatus.CANCELLED)

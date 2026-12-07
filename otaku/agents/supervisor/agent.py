"""The supervisor agent (`Supervisor`) takes a landing's job at once and
runs it as one run (`SupervisorRun`), first of all the agents' due jobs:
a review reading the whole story goes on from the prompt the engine
holds right after the turn. A user call on its engine makes the review
give way, and the job is put back.
"""

from otaku.agents.base.agent import Agent, AgentPolicy
from otaku.agents.base.run import AgentRunContext
from otaku.agents.supervisor.job import (
    SupervisorJob,
    SupervisorResult,
    SupervisorStatus,
)
from otaku.agents.supervisor.run import SupervisorRun
from otaku.logging import LogLevel


class Supervisor(Agent):
    """The supervisor agent: a landing's review at once, ahead of the other
    agents' jobs. A review that failed, found no room or its model not
    loaded, or not found — a story's own whose provider is gone — leaves
    the agent's error, the last two said in the agents log."""

    name = "supervisor"
    job_type = SupervisorJob
    policy = AgentPolicy(priority=1)

    def run(self, job: SupervisorJob, context: AgentRunContext) -> SupervisorResult:
        """One review, said on the status line while it runs."""
        client = context.providers.get_openai_client(job.provider)
        if client is None:
            spec = f"{job.provider}/{job.model}"
            context.log(f"skipped (story {job.story_id}): {spec} is not found", LogLevel.WARNING)
            context.fail(f"supervisor skipped: {spec} is not found")
            return SupervisorResult(SupervisorStatus.NOT_FOUND)
        context.say("tracking the story state…")
        result = SupervisorRun(
            context.store, client, job, cancel=context.cancelled, log=context.log
        ).run()
        if result.status is SupervisorStatus.FAILED:
            context.fail(f"supervisor failed ({result.error})")
        elif result.status is SupervisorStatus.NO_ROOM:
            context.fail("supervisor skipped: the story fills the context")
        elif result.status is SupervisorStatus.NOT_LOADED:
            context.fail(f"supervisor skipped: {job.model} is not loaded")
        return result

    def crashed(self, job: SupervisorJob, error: str) -> SupervisorResult:
        return SupervisorResult(SupervisorStatus.FAILED, error=error)

    def dropped(self, job: SupervisorJob) -> SupervisorResult:
        return SupervisorResult(SupervisorStatus.CANCELLED)

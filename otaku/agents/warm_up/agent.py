"""The warm-up agent (`WarmUp`) makes the engine hold the next turn's
prompt where the prompt it holds is about to go stale — after a pass
closed a scene, or asked a model other than the turns', which may have
pushed the turns' model out of memory on one engine; at the end of a
turn whose next request summarizes a scene the one just sent did not.
The backend submits the job where it sees the cause: at a turn's end,
and after a pass's (`backend.story.agents`). It runs at once, behind the
supervisor's call — which goes on from the prompt the engine holds now —
and a turn's start cancels it, as a user call on its engine does: a
low-priority job, never put back."""

from otaku.agents.base.agent import Agent, AgentPolicy
from otaku.agents.base.run import AgentRunContext
from otaku.agents.warm_up.job import WarmUpJob, WarmUpResult, WarmUpStatus
from otaku.agents.warm_up.run import WarmUpRun
from otaku.providers import ProviderError


class WarmUp(Agent):
    """The warm-up agent: one story's next request read into the engine's
    cache. A failed warm-up's reason is the agent's error."""

    name = "warm-up"
    job_type = WarmUpJob
    policy = AgentPolicy(priority=2, resumable=False)

    def run(self, job: WarmUpJob, context: AgentRunContext) -> WarmUpResult:
        client = context.providers.get_openai_client(job.provider)
        if client is None:
            raise ProviderError(f"Unknown provider {job.provider!r}.")
        result = WarmUpRun(
            context.store,
            client,
            job,
            cancel=context.cancelled,
            say=context.say,
            log=context.log,
        ).run()
        if result.failed:
            context.fail(f"warm-up failed ({result.error})")
        return result

    def crashed(self, job: WarmUpJob, error: str) -> WarmUpResult:
        return WarmUpResult(WarmUpStatus.FAILED, error=error)

    def dropped(self, job: WarmUpJob) -> WarmUpResult:
        return WarmUpResult(WarmUpStatus.CANCELLED)

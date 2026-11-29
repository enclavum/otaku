---
paths:
  - "otaku/agents/**/*"
  - "otaku/backend/story/agents.py"
  - "otaku/backend/launch.py"
  - "otaku/backend/story/play.py"
  - "otaku/backend/library/cards/services.py"
---

# The background agents

How the parts meet is the package's docstring (`otaku/agents/__init__.py`),
in one sentence a line: keep it true when a part changes.

The runner (`agents.runner.AgentRunner`) names no agent. An agent is a
class (`agents.base.agent.Agent`) declaring its name, the job it takes and how
the runner treats its jobs (`AgentPolicy`: its priority, whether a user
call stops it, and whether a stopped one is put back or goes — the
warm-up goes);
it runs a job with what the runner hands it (`AgentRunContext`),
returns a result (`AgentJobResult`), which also stands for a crash and a
dropped job. No agent names another's job. A job says what a newer one
replaces it by and what orders it (`key`), and its agent what the newer
one keeps of it (`Agent.merged`: a pass replacing a forced one is
forced); one due at once makes its replacement due at once. A new agent is a subclass, a
subpackage (`job`, `agent`, `run`) and a registration at launch; a rule
one agent alone needs lives in its class, never as a field or a branch
of the runner's. Jobs run one at a time: a machine serves one request at
a time.

The app holds the runner (`App._agents_runner`), and nothing in the backend
touches an agent itself. What the agents do is decided in ONE place, the
story's orchestrator (`backend.story.agents.AgentOrchestrator`), whose
docstring is the decision table: its story hooks (`on_…`), called once
something has happened — a turn begun or ended, an undo or a revert, a
deletion, a write changing what the next request reads; its agent timers, one per agent that defers, each started
whenever one of that agent's jobs is deferred — submitted so, or put
back so by the runner after a user call — and releasing that agent's
alone once its time is up — the user gone idle, a review's
delay over (whoever defers a job releases it); its direct agent calls, a service asking an agent to act now
— a forced extraction pass, a forced review, the author's answer to a
review's question; and its agent hooks, what follows a job's end, one
agent triggering another, as a pass triggers the warm-up. Every job it submits has its
end posted to the app's thread, never waited on by the agents', and
what follows is built from the story as it stands then. What it
remembers this launch the app keeps for it (`App._slot`), so it is
made where it is used, over the app.

The warm-up has ONE rule (`AgentOrchestrator._warm_up_decision`): the
story's next request, as a turn would send it, is warmed where it first
differs from what its engine last read more than `_WARM_UP_DEPTH` (20)
turns before its end — a nearer change the next turn reads again
itself. What an engine last read is kept by provider (`LastPlayRequests`): a
turn and a warm-up write it; anything else read there — a review of the
last messages, a pass, dictation, a card from pictures, a model loaded
or unloaded — leaves it unknown, which counts as differing from the
start. The rule is asked at a turn's end — at the end of the review
that follows it, where one does, since that review reads on the same
engine — at a pass's or a review's end, and by `on_request_changed`
for the story the engine last served.

The user's own calls come first: the reader's turn, a card from
pictures and dictation each run inside `AgentRunner.give_way`,
which starts no agent job on their engine and stops one running there,
the job put back. A new user call takes the same scope.

Every job's life goes to the agents log (`logging.AgentsLog`, read with
`otaku logs agents`), written by the runner alike for every agent —
submitted, replaced, released, started, preempted, put back, finished
with the result's `summary`, crashed — and an agent's own
details beside it through `AgentRunContext.log`, the runner writing the
agent's name in its own column: an agent never writes its own start or
end. Beside them, under its own name, the orchestrator writes what it
decided: each job it submits and the reason it was asked for — so every
submission names one — what follows an end or that nothing does, and
why, and the jobs it cancels or drops (`AgentRunner.note`). Ids, counts and type names, never story text. A line's level is
INFO for the normal course, WARNING for something gone wrong but
handled, ERROR for a failure; a run's end takes its result's
(`AgentJobResult.level`), and an agent's detail the one it passes
(`AgentRunContext.log`). The system log is the app's own unattended
work, not the agents'.

Every job has a future (`AgentJobFuture`, a `concurrent.futures.Future`
whose `cancel` stops a running job too), and every future ends with a
result, never an exception. The runner keeps the newest future per
agent and story; the backend reads them from it and keeps none — the
supervisor's last job is the one thing it remembers, kept by the
orchestrator as the job ends. A turn's jobs are submitted together at
its end (`AgentOrchestrator.on_turn_ended`).

An agent's NAME is the agent (`extractor`, `supervisor`): its status,
its futures and its log lines go by it, and so do the classes the
runner deals with (`ExtractorJob`, `ExtractorRun`, `ExtractorResult`).
What it does keeps the process's word: the extraction model role, an
extraction pass, the extraction settings.

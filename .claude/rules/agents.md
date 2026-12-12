---
paths:
  - "otaku/agents/**/*"
  - "otaku/backend/story/agents/*.py"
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
dropped job. No agent names another's job. A job is a frozen dataclass
on `AgentJob` (`agents.base.job`), which holds what the runner reads of
every job — its story and the engine it asks — and an agent's job that
is a story completion is one on `AgentStoryCompletionJob`
(`agents.completion`), which holds what the completion reads of it. A
job says what a newer one
replaces it by and what orders it (`key`), and its agent what the newer
one keeps of it (`Agent.merged`: a pass replacing a forced one is
forced); one due at once makes its replacement due at once. A new agent is a subclass, a
subpackage (`job`, `agent`, `run`) and a registration at launch; a rule
one agent alone needs lives in its class, never as a field or a branch
of the runner's. Jobs run one at a time: a machine serves one request at
a time.

The app holds the runner (`App._agents_runner`), and nothing in the backend
touches an agent itself. What the agents do is decided in ONE place, the
story's orchestrator (`backend.story.agents.orchestrator.AgentOrchestrator`), whose
docstring is the decision table: its story hooks (`on_…`), called once
something has happened — a turn begun or ended, an undo or a revert, a
deletion, a write changing what the next request reads; its agent timers, one per agent that defers, each started
whenever one of that agent's jobs is deferred — submitted so, or put
back so by the runner after a user call — and releasing that agent's
alone once its time is up — the user gone idle, a review's
delay over (whoever defers a job releases it); its direct agent calls, a service asking an agent to act now
— a forced extraction pass, a forced review, the author's answer to a
review's question, a picture asked for, drawn again, drawn from a
`/draw` line, asked again where it failed or was stopped, or stopped;
and its agent hooks, what follows a job's end, one agent triggering another, as
a pass triggers the warm-up, or one agent's job its next, as the
illustrator's prompt job its drawing. Every job it submits has its
end posted to the app's thread, never waited on by the agents', and
what follows is built from the story as it stands then. What it
remembers this launch the app keeps for it (`App._slot`), so it is
made where it is used, over the app.

The orchestrator decides; the jobs it submits are built beside it, a
module per agent in its package (`backend.story.agents`: `extractor`,
`warm_up`, `supervisor`, `illustrator`) — what a job carries read from
the story as it stands, functions over the app — and what the two story
completions' jobs share in `completion`. The illustrator's module also
holds the work around its jobs: the drawing request made of a structured
prompt, a redraw's, and a drawing saved as an illustration.

A story completion — a review, the illustrator's prompt job — reads the
story FULL or SHORT, the way the orchestrator decides for each job
(`backend.story.agents.completion.choose_context_mode`; when, the
supervisor's rules say), and is asked through `AgentStoryCompletion`:
its prompt cut at its split marks, the messages there turns of their own
(`agents.completion.split_prompt`), composed as a turn composes them
(`compose_messages`). The illustrator's full read is the story's prompt
as its next turn would send it after the message pictured — what the
engine holds, read again — then its prompt; its short read a request of
its own: the premise and the cast, then the few messages before the one
pictured, from a player's line, that one last, at `{{*last_messages}}`
(`illustrator.run._SHORT_READ_MESSAGES`), then the rules. A full read
that no longer fits reads short instead, as a review does. Its answer is
held to the structured prompt's schema,
`agents/illustrator/format/schema.json`, every key required by code
(`prompt.build_response_schema`), an answer beside it (`example.jsonc`)
that changes with it. The page alone reaches the illustrator
(`api.stories.illustrator`, `api.stories.illustrations`, a message's
`illustrations`, `Story.can_draw`, `can_illustrate` and
`illustrate_issue`), drawing a message's picture as a plate
(`js/play/plates.js`); the terminal has no door to it. Its picture
button is always there: out of reach, saying why, where the story cannot
draw at all; able to, it pictures the newest reply where a model is in
use, and draws the words typed in the box whether or not one is.

The warm-up has ONE rule (`AgentOrchestrator._warm_up_decision`): the
story's next request, as a turn would send it, is warmed where it first
differs from what its engine last read more than `_WARM_UP_DEPTH` (20)
turns before its end — a nearer change the next turn reads again
itself. What an engine last read is kept by provider (`LastPlayRequests`): a
turn and a warm-up write it; anything else read there — a review or an
illustrator's prompt job of the last messages, a pass, dictation, a card
from pictures, a model loaded or unloaded — leaves it unknown, which counts as differing from the
start. The rule is asked at a turn's end — at the end of the review
that follows it, where one does, since that review reads on the same
engine — at a pass's or a review's end, and by `on_request_changed`
for the story the engine last served.

What the reader asks of an agent comes before what the orchestrator
asks itself: a job a direct agent call submits is PRIORITIZED
(`AgentRunner.submit(prioritized=True)`), running before every due job
that is not, and so is what its job is followed by of its own agent (an
illustrator's drawing after its prompt job) — never stopping a job
already running. Among the prioritized jobs, as among the
orchestrator's own, an agent's priority orders them.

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

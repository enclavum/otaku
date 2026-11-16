---
paths:
  - "otaku/agents/supervisor/**/*"
  - "otaku/agents/runner.py"
  - "otaku/store/ops/tracks.py"
  - "otaku/backend/story/play.py"
  - "otaku/backend/story/request.py"
  - "otaku/backend/story/supervisor/**/*"
  - "otaku/backend/story/agents.py"
  - "otaku/prompts/templates/prompt_supervisor_*.txt"
---

# The supervisor

The supervisor follows a story's state after each reply
(`agents.supervisor`), and leaves a track at a message (`store.tracks`):
what the model answered, and the state there. A track is the job's
artifact and nothing else: the job, its classes, its calls and its logs
say "supervisor", never "track" or "tracking".

## One request at a time

A machine serves ONE of otaku's requests at a time: a call that overlaps
the reader's turn costs the turn its cache, or the engine its memory. So
the supervisor's call runs on the agents' thread, one job at a time, the
first of the agents' due jobs (`AgentPolicy.priority`); the reader's
turn is a user call (`AgentRunner.give_way`), which makes a call on its
engine give way, waits for it to let go of the engine, and has the job
put back. A call gives way at a piece of its answer, never before the
first: an engine reading a prompt does not hear a hang-up until its
batch is read. Never a second request beside the story, and never a
slot pinned. A story's calls wait under the message each is about, and
run in the messages' order (`SupervisorJob.key`).

## Full: the play's own request, never assembled again

Under `SupervisorMode.FULL` the call is the request the play SENT, cut
where the state stands (`AssembledPrompt.cut_at`), and the question
as one message of its own: the state, the messages since it quoted, the
rules (`supervisor_full_prompt`) — every input of the chat template the
play's, its thinking level among them. Assembling the chain again gives
another text (a spent cue, a numbered injection) and a cold read.

An agent is optional: the play keeps NO room for its call. A call that
does not fit the context with its answer is skipped (`NO_ROOM`) rather
than sent — Ollama and KoboldCpp trim an over-long request silently, so
the answer would be over a story missing its start, and the play's
cache lost with it.

## The answer and the state

The model reports CHANGES against a record — who left, who joined — and
code makes the state of the two (`apply_answer`); a whole list is taken only
on a move and for a first record. No rule bound to a language: no word
list, nothing matched on the story's text but a name's case. Names in
the JSON, never row ids: a fork copies rows under new ids. A call covers
every message since the newest track on the chain, so a reply left
without one is caught up by the next call; a call that gave way or
failed stores nothing.

## The question to the author

Beside the state a call may ask the author ONE question (`question`),
never instead of the state. It stays open while the story's head is the
message it was asked at, in the launch that asked it
(`backend.story.supervisor.services`). An answer asks the supervisor again over
the SAME input — the job that last stored the story's track
(`AgentOrchestrator.last_supervisor_job`, kept as the job ends), every
answer so far beside it (`SupervisorJob.clarifications`, quoted as
clarification questions asked before) — and its track replaces the one that asked, the pairs stored in
its answer. Only that call carries them; at most three answers are
asked for over the same messages.

The author's own TASK — what else to keep track of, free text — is a
value of the story's setting, quoted in every call where it is set; the
answer's `task` says how it stands, kept in the state until a call says
otherwise.

## What a reader meets

The setting is the story's (`StorySettingSupervisor`, two values: its
`mode` — off, full, tail — and the author's `task`), its mode set in the
terminal by `/set supervisor`; neither Tools tab names it, and neither
frontend sets the task or answers a question yet. While a call runs, the terminal's status row
says "supervisor" in the cell a tool's call is named in
(`api.app.status`). A call that failed, or was skipped for want of room,
leaves the supervisor in `error` there, its message saying why, until
its next call — drawn by neither frontend yet. Each way of reading files
its requests and its usage under a purpose of its own
(`supervisor-full`, `supervisor-tail`).

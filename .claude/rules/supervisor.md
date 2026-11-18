---
paths:
  - "otaku/agents/supervisor/**/*"
  - "otaku/agents/runner.py"
  - "otaku/store/ops/states.py"
  - "otaku/backend/story/play.py"
  - "otaku/backend/story/request.py"
  - "otaku/backend/story/state/**/*"
  - "otaku/backend/story/agents.py"
  - "otaku/prompts/templates/prompt_supervisor_*.hbs"
---

# The supervisor

The supervisor tracks a story's state after each reply
(`agents.supervisor`), and leaves a state at a message (`store.states`):
the update the model reported, and the record it makes. A state is the
job's artifact and nothing else: the job, its classes, its calls and its
logs are named "supervisor", never after the state.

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

A review the reader forces at a message (`api.stories.review`,
`AgentOrchestrator.force_review`) has no play's request: it goes
on from the one the story's last call went on from where that one
reaches the state the call starts from — a message after its end and
before that state would be in neither the request nor the question —
and assembles the story up to the message otherwise; never a request
reaching past the message.

An agent is optional: the play keeps NO room for its call. A call that
does not fit the context with its answer is skipped (`NO_ROOM`) rather
than sent — Ollama and KoboldCpp trim an over-long request silently, so
the answer would be over a story missing its start, and the play's
cache lost with it.

## The response and the record

The model reports CHANGES against a record — who left, who joined — and
code makes the new record of the two (`apply_update`). What it writes is
most of a call's time, so a key requesting the change is optional, left
out where nothing changed, while one requested in full is required
(`scope_out`; the engine's strict mode only where every key is), and it
is shown the JSON unindented, a section a line (`response_json`): a
model answers in the layout it is shown. No rule bound to
a language: no word list, nothing matched on the story's text but a
name's case. Names in
the JSON, never row ids: a fork copies rows under new ids. A call covers
every message since the newest state on the chain, so a reply left
without one is caught up by the next call; a call that gave way or
failed stores nothing.

## The question to the author

Beside the state a call may ask the author ONE question (`question`),
never instead of the state. It stays open while the story's head is the
message it was asked at, in the launch that asked it
(`backend.story.state.services`). An answer asks the supervisor again over
the SAME input — the job that last stored the story's state
(`AgentOrchestrator.last_supervisor_job`, kept as the job ends), every
answer so far beside it (`SupervisorJob.clarifications`, quoted as
clarification questions asked before) — and its state replaces the one that asked, the pairs stored in
its update. Only that call carries them; at most three answers are
asked for over the same messages.

## The format

The state's one definition is `agents/supervisor/format/schema.json`:
its sections and keys, their types — a text's choices among them
(`enum`: the engine holds the model to them, and a reply's value off
the list reads as empty) — the scope of each (`in`, `out`,
`prompt`), what an `out` key requests (`change`, `full`), the words the
model reads for each, and what a frontend calls each section (its
`title`, never sent to an engine). Beside it, `example_in.json` (a record,
as `current_state` shows it) and `example_out.json` (a response, as the
model writes it) show both shapes to a reader: a change to the schema
updates both in the same change.

Every top-level object of the schema is a SECTION, and the schema is the
one place they are listed: every other list of them — the setting's
flags (`sections`), the response's schema and its example
(`response_json`), the `tracked` mapping the templates read — is derived
from it, never spelled again; `state.sections()` gives a frontend the
ones a story switches on or off. A call asks for, shows and injects the
sections the story follows alone (`StoryStateConfig`). `state` names no
section but in special cases, each its own function: the stage a call
asks for is made from who is on it (`_stage_schema`) — the whole of it
on an empty stage, a first call's among them, else who left, joined or
turned out to have a name, which move its characters (`_staged`), a
rename carrying the character's tracked items (`_renamed`) — and the two
TRACKERS' keys are made each call (`_tracker_properties`) — the story's
one per item the author lists, the characters' one per character on
stage holding those items; a tracker is followed while it lists items,
and has no flag. A character is named from the CAST where it can be
(`state.cast`, the rules' `cast`): the names the story knows by the
message — its cards' characters and the player each was brought in for
(`AgentOrchestrator._known_names`) — and whoever is on stage; one not named yet
goes by a short label until a rename gives its name.
The record holds every key, `out` ones included: a reader of a state
takes its record, never its update, which is kept for reference.

## The state in the request

Where the story has a supervisor, the request carries what of a reply's
record rides it — its `prompt` keys (`state.scope_prompt`), as
`supervisor_injection_prompt`'s `state`, beside `tracked` — right after
that reply, before the reader's line that
answered it (`request._supervisor_injection`): the reply the reader's
newest line answers, else the one before, three replies back at most —
none where none of them has a state, or none of its keys rides. A
turn's tool rows sit after the
reader's line, so they never move it.

## What a reader meets

The setting is the story's (`StorySettingSupervisor`: its `mode` — full
until the story says otherwise, tail, off — the author's items per
tracker, and a flag per other section, each labelled with its
section's title for a frontend to name it by). The terminal's Agents & Tools tab draws
it: its checkbox reads the whole story or nothing (full or off), the
sections' flags as checkboxes, and the two lists of items as texts read
and edited in place; the page's Tools tab does not name it yet, and
neither frontend answers a question yet. A story's state is read through
`api.stories.state` — the newest on its chain, or the one at a message —
and the terminal shows it, for now as YAML: Ctrl+K at the prompt opens
it in a box over the transcript, and the dossier's Messages tab shows
each message's under it, after a rule; `r` on a reply there runs the
supervisor at it, its dialog up until the call ends (Esc gives it up). While a call runs, the terminal's status row
says "supervisor" in the cell a tool's call is named in
(`api.app.status`). A call that failed, or was skipped for want of room,
leaves the supervisor in `error` there, its message saying why, until
its next call — drawn by neither frontend yet. Each way of reading files
its requests and its usage under a purpose of its own
(`supervisor-full`, `supervisor-tail`).

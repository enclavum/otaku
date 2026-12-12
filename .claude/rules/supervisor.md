---
paths:
  - "otaku/agents/supervisor/**/*"
  - "otaku/agents/runner.py"
  - "otaku/store/ops/states.py"
  - "otaku/backend/story/play.py"
  - "otaku/backend/story/request.py"
  - "otaku/backend/story/state/**/*"
  - "otaku/backend/story/agents/*.py"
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

## When a review is asked

A turn that ended clean asks for a review, a regenerate's too — never
one cut by the reader (Ctrl+C, Stop, a regenerate begun while it
streamed) or one that failed: the next turn's review covers what they
left, since a review covers every message since the newest state. The review waits `_SUPERVISOR_DELAY` (3 s) deferred in
the runner, released by the orchestrator's timer
(`AgentOrchestrator.on_supervisor_due`, `AgentRunner.release(agent)`) —
one timer for every story's review, started over by each. The story's
next turn, a regenerate's too, cancels its review not ended, waiting or
running (`on_turn_started`): the turn's own review covers both, so takes
regenerated one after another end in one review, of the take that
finished. An undo or a revert cancels it too, waiting or running
(`on_story_moved_back`): its state would stand at a message taken back.
A forced review
and the author's answer are due at once.

## Which way a review reads

A review builds its request itself, its context its own (`SupervisorRun`:
the story's prompt cut where its state stands and its messages placed in
the prompt at its split marks, or a request of its own of the last
messages), and is asked as every agent's completion about the story is
(`agents.completion`: `AgentContextMode`, `AgentStoryCompletion`); what
follows is how it reads.

Each job's way is decided by the orchestrator, never a setting
(`backend.story.agents.completion.choose_context_mode`): the story's LAST MESSAGES (`SHORT`)
where its supervisor has a model of its own, where the turns' model is
not served on this machine — the whole story sent again is billed
again, a server that cannot say counted so — and on the text wire,
whose one text has no message for the prompt; the WHOLE STORY (`FULL`)
otherwise.

## The prompt

Each way of reading has its template, `supervisor_full_prompt` and
`supervisor_short_prompt`, both including the rules
(`supervisor_rules_partial`, `{{> supervisor_rules}}`,
`templating.include`). The messages are never text in it: a template
holds a SPLIT MARK where they go (`{{*new_messages}}`, the short one's
`{{*preceding_messages}}` too), and the prompt is cut there
(`agents.completion.split_prompt`) — its texts go as the reader's injected turns, the
messages as turns of their own. A template that writes such a name as
a plain tag is refused (`prompts.load`).

## Full: the play's own request, never assembled again

Under `AgentContextMode.FULL` the call is the request the play SENT, cut
where the state stands (`AssembledPrompt.cut_at`), then the prompt, the
messages since the state at its split mark — those the request carried
as it carried them, the reply it never sent composed by the run as the
short read's are — every input of the chat template the play's, its thinking
level among them. The orchestrator hands the request over as it was
sent; reading it is the supervisor's.
Assembling the chain again gives another text (a spent cue, a numbered
injection) and a cold read.

A review the reader forces at a message (`api.stories.review`,
`AgentOrchestrator.force_review`) reads the story the way it is asked
to, else as the story's reviews do, cut to the window the last turn on
the model was, else the model's as last listed — never loading the
model to learn it. Reading the whole story, it goes on
from the request the play sends for the message — the story up to the
one before it, as it stands — never a request reaching past the
message, which carries the state just made at it. Reviews forced one after another
reuse the engine's cache by themselves: each request begins as the one
before it did, up to that one's cut.

## Short: a request of its own

Under `AgentContextMode.SHORT` the call is a request of its own, on the
story's model or the turns': the prompt, with the story's premise
(`SupervisorJob.premise`, the story's own text, never the injections
beside it in the play's system message — instructions to the narrator),
the few messages before the state as what it holds already (`supervisor.run._SHORT_READ_MESSAGES`, from the
first player's line among them, none at the story's start) and those
since it at their split marks, composed as a request composes them
(`assembler.wire_text`), tool rows and card rows left out. It runs at
that model's own thinking level, held to the turn's window only on the
turns' model. A review never loads a model: on a local engine not
running it, the call is skipped (`NOT_LOADED`), for loading it would
push the play's model out.

An agent is optional: the play keeps NO room for its call. A call that
does not fit the context with its answer is skipped (`NO_ROOM`) rather
than sent — Ollama and KoboldCpp trim an over-long request silently, so
the answer would be over a story missing its start, and the play's
cache lost with it. A review of the whole story stops fitting for good
once the story fills its window, so it reads the story's last messages
instead (`SupervisorRun.run`) — every job carries the premise for it —
and its result says so (`SupervisorResult.mode`): its engine then holds
something else, as after any review of the last messages.

## The response and the record

The model reports CHANGES against a record — who left, who joined — and
code makes the new record of the two (`apply_update`). A place opens on a
capital as it is saved — in the record a review makes and in the
author's edit alike (`_normalize_fields`) — the rest as written, so
every reader shows it so without a rule of its own. What it writes is
most of a call's time, so a key is optional, left out where nothing
changed, but what the code requires (`_is_required`; the schema file
says nothing of it; the engine's strict mode only where every key is):
who joined an empty stage, and a text the record holds EMPTY, shown as "[requested]"
until it is given (`_is_requested`) — a value never given has not
changed, so a model leaves it out for good — but the date, given only
where the story says it, and asked again, shown as it stands, once the
days roll past a date the code cannot move (`_is_date_stale`). A section is required while a key of its is.
A key the record shows and the reply may give
is a change, a blank keeping what stood; one only the reply holds is
its own, replacing what stood (`schema.merge_by_scope`). A "[requested]" written back
reads as nothing. It
is shown the JSON unindented, a section a line (`agents.schema.generate_schema_example`): a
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
its sections and keys, their types, the scope of each (`in`, `out`,
`prompt`), the words the model reads for each, and what a frontend calls each section (its
`title`, never sent to an engine). Beside it, four examples show the
shapes to a reader, each key with its description in a comment:
`example_in.jsonc` (a record, as `current_state` shows it),
`example_out.jsonc` (a response, as the model writes it),
`example_full.jsonc` (the record the response makes, as the states table
keeps it, `apply_update`'s) and `example_prompt.jsonc` (what the play's
context is told of it, `scope_prompt`'s) — the last two made by the code
from the first two. A change to the schema updates all four in the same
change.

Every top-level object of the schema is a SECTION, and the schema is the
one place they are listed: every other list of them — the setting's
flags (`sections`), the response's schema and its example
(`agents.schema.generate_schema_example`), the `tracked` mapping the templates read — is
derived from it, never spelled again; `state.sections()` gives a frontend
the ones a story switches on or off. The file is read and walked by
`schema`, which names no section; `state` holds the state's rules over
it. A call asks for, shows and injects the sections the story follows
alone (`StoryStateConfig`). `state` names no section but in special
cases, each its own function. WHO IS IN THE
SCENE is the characters section's keys (`in_scene`), each with their
items or `{}` — one list, never a second one in the stage: both models
read it there, the narrator and the supervisor alike, with no character
trackers too (`_add_everyone_present`), and so do both frontends. The stage holds
what moved it, as the reply reported it — who left, joined or was
renamed (`_stage_schema`, `_move_scene`), only the moves made: a leave
of someone not there, a join of someone there or a name reported both
ways moves no one, and is not kept. One who left is taken
out with their items, one who joined comes in with none, their items
then requested; on an empty stage, a first call's among them, the reply
names everyone there in `joined`, required then. The conversation names
only someone in the scene before the reply or after it; any other name
— nobody, a group, someone elsewhere — is emptied (`_drop_absent_names`). Character trackers so
need the stage followed. The two TRACKERS' keys are made each call
(`_tracker_properties`) — the world's one per item the author lists, the
characters' one per character in the scene holding those items; a
tracker is followed while it lists items, and has no flag. A
record holds the items the author lists as it is made (`_drop_unlisted`): one
no longer listed leaves the states made after, never those before. The
review that makes the first of them is still shown it, with its value —
the world's, and an on-stage character's (`scope_in`, `_add_unlisted`) —
beside the items now listed, which it is asked for: an item the author
rewords starts from what it held, judged again under its new words. The
DAYS are counted by code: the model says how many days rolled over
(`setting.days_rolled_over`, none where it leaves them out), never which
day it is; the record's
days passed since the story began (`setting.days_passed`, 0 at its
start, the record's alone — no scope: shown to neither model, drawn by
the frontends) move on by them
(`_count_days`), and so does its DATE (`setting.date`, free text,
`_move_date`) — but where the reply gives a date, which stands as
written, already the new day's. A date is read in ONE place
(`_date_after`), which knows the standard library's forms it lists
(`_DATE_FORMS`), writing a date back as it was written: a date in a form
it does not know is kept as written, never refused, and stays where it
is. Both frontends draw the day as
"Day N", N the days passed and one; the terminal's state box shows the
date as well, the page none. The time of day
is the model's words, four suggested (`setting.time`). A
character is named from the CAST where it can be (`state.cast`, the
rules' `cast`): the names the story knows by the message — its cards'
characters, the player each was brought in for, and every character its
lore follows through a scene the chain has ended
(`backend.story.agents.completion.list_known_names`), so one who left keeps their name
when they come back — and whoever is in the scene. One
whose name the story has not given yet goes by a description the model
makes up, a name like any other to the code: tracked, and once named,
renamed (`stage.renamed`, an open map shown empty — the name under the
description, written only for a rename, one of no one in the scene
ignored), their entry and its items carried to the name (`_move_characters`).
The record holds every key, `out` ones included: a reader of a state
takes its record, never its update, which is kept for reference as the
model said it, its empty values left out (`schema.prune`).

## The author's edits

The author edits a state through its OVERRIDES (`states.overrides`): a
partial record, each value laid on the record's (a list whole). A
write is a merge patch on them, merged by the backend for
both frontends (`api.stories.messages.state.overrides`, `state.merge_overrides`,
RFC 7396): only what changes is sent, `null` takes one edit back, and
their delete takes every edit back — the edits of the state the
message's read answers, wherever it was made. They are never merged into the stored
record: every reader lays them on as it reads
(`state.apply_overrides`) — the interface's `record`, the request's
injection, the record a review starts from, which bakes them into the
record it makes. A review at the same message again replaces the update
and the record and keeps them; a fork copies them; the states after an
edited one are never made again.

## The state in the request

Where the story has a supervisor, the request carries what of a reply's
record rides it — its `prompt` keys that hold something
(`state.scope_prompt`), as
`state_framing`'s `state`, and listed as facts for `{{#each}}` to walk
(`state.facts_of`): `scene_facts`, the setting's, `world_facts`, the world
trackers' items, and `character_facts`, everyone in the scene with their items, if any — the world's and the characters' items' names'
first letter lowercase — beside `tracked` —
before the reader's newest line, at depth 1
(`StorySettingSupervisor.injection`) — the state, then the line that
moves it: the state of the reply that line answers, else of the one
before, three replies back at most — none where none of them has a
state, or none of its keys rides. A turn's tool rows sit after the
reader's line, so they never move it; a review of the whole story cuts
at the line, so it carries it, as it carries every injection before the
line. The page's Tools tab draws it on that rung of its ladder
(`tools.js`'s `_STATE_PLACE`), while the supervisor is on.

## What a reader meets

The setting is the story's (`StorySettingSupervisor`: its switch, on
until the story says otherwise; its `model`, a spec held to what a pin
is — `listed_model` — "" for the one that wrote the reply; the
author's items per tracker; and a flag per other section, each labelled
with its section's title for a frontend to name it by). Both tabs draw
it alike — the terminal's Agents & Tools, the page's Agents: its switch,
its caption naming the sections followed, which neither offers to
change, and the two lists of items as texts read and edited in place,
comma-separated (the backend parts them by commas or lines). Its model
is neither tab's: it
is set in either model picker — the page's Supervisor role, the
terminal's `s` — while a story is held.
The full state's "configure" opens that tab; on the page its last line's
"regenerate" runs a review at the message the state shown was made at,
as the story's reviews read, and reads the state again once it ends.
Neither frontend answers a question yet. A story's state is read as it stands
(`api.stories.state`) or as it stood at a message, the newest on the
chain up to it (`api.stories.messages.state`) — with the portrait of the card each character
on its stage is linked to (`portraits`), and edited there. The page
shows the state at the lowest message on screen, following the reader's
scroll (`js/play/state.js`): a line under the running head, and the full
state unfolding from it, where the author edits it. The terminal shows
it too, in a box — Ctrl+K at the prompt opens it over the transcript,
at the newest message; `k` in the dossier's messages tab, over the list,
at the message picked — Shift+↑/↓ stepping to the message before or
after, the box showing the state as it stood there (`StateBox`) and the
list's selection moving with it; laid out as the page's full state — the same sections, the
same marks, an edited value saying "edited" — every value edited where
it stands (Enter) and an edit taken back (`r`; on the page "revert",
offered while the value is open for editing),
both frontends writing the same merge patch (`screens.state`). Neither
takes a character off the stage. The dossier's States tab — there only
while `[terminal] show_states_tab` is on — shows, reply by reply, the record a review there started from, the update it
reported and the record it made, side by side, laid out by the
state schema (`api.state_schema`, its outline); `g` on a reply there runs
a review at it — reading the whole story or its last messages as its
dialog's method says, and, ticked to go on, one at every reply after it
in turn, the cursor and the columns moving onto each reply once its
state is made. The dialog closes as the run starts, the help row
showing the backend's sentence meanwhile, or why the run stopped; Esc
gives the run up, the dossier staying. What the dialog was set to is
kept while otaku runs.
While a call runs, it says so (`AgentRunContext.say`, the Agents tab's
status), but a status line draws only the extractor's line, a pass
running long (`api.app.status`): the terminal's status row names the
agents at work in the cell a tool's call is named in and shows the
extractor's line alone; the page's status line says which agent is
running ("Supervisor is running", the extractor with its line), else the
extractor's line, held or failed, and asks every second for a while
after a landing and as long as an agent runs. A call that failed, or was skipped for want of room or of its model — a
story's own whose provider is gone, said in the agents log —
leaves the supervisor in `error` there, its message saying why, until
its next call — drawn by neither frontend yet. Each way of reading files
its requests and its usage under a purpose of its own
(`supervisor-full`, `supervisor-short`).

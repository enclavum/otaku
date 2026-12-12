# Vocabulary (WIP)

The architecture in short phrases, each part in its settled word. Code,
comments and docs use these words; a change that adds or renames a term
updates this file in the same commit.

## The app

- otaku is an app with two frontends, the terminal and the page. Each
  reaches it through its own door (`terminal.api`, `web.api`) over one
  interface (`backend.api`).
- A frontend calls resources and nothing else. A resource answers with a
  representation (a schema); the rules are its services'.
- The app holds no story. Each frontend holds the story it plays, and
  names the head it last saw on every write that moves it.
- A picture's face is a square around its main face, found by the page —
  the one frontend that shows pictures.

## The story

- A story's messages form a tree; its chain runs from the first message
  to its head.
- A regenerate makes the standing reply a sibling; a fork copies the
  story, from its head or one of its messages, into a new story.
- A story has settings. A setting has a switch and values; a value has a
  name and a label.
- The guide is a reply's paragraph that is `[[guide]]` alone: each
  frontend draws its own guide there, in its medium's words.

## The agents

- The orchestrator decides which agents act on a story's event, and
  submits a job for each to the runner. The runner gives each job to its
  agent, one at a time.
- An agent runs a job and returns a result. Every job's life goes to the
  agents log.
- A user call comes first: the runner gives way, stopping an agent's job
  on its engine and putting it back.
- A job the reader asks for — through a direct agent call — is
  prioritized: it runs before every other due job, whatever its agent's
  priority; prioritized jobs run in their agents' order.
- The orchestrator's hooks are called once something has happened — a
  story hook for the story (a turn ended, an undo), an agent hook for a
  job's end; its direct agent calls are a service asking an agent to act
  now.
- A job may be deferred: it waits until its agent's timer releases it. A
  pass a landed reply asks for is deferred until the user is idle; a
  turn's review, for its delay.
- The extractor agent extracts the story's lore; one act of extraction is
  a pass.
- The supervisor agent tracks the story's state; one act of tracking is a
  review.
- The illustrator agent draws the story when the reader asks; one act
  of it is a prompt job, what to draw, then the drawing made of it.
- The warm-up agent warms the engine's cache for the story's next
  request; one act of it is a warm-up. It is sent where that request
  differs far back from what the engine last read — what it holds.
- An agent's story completion asks the model about the story, the
  agent's prompt after it, the answer held to a schema. It reads the
  story full — the whole of it, as the play sends it — or short — its
  last messages, in a request of its own. A review and a prompt job are
  story completions; a warm-up and a pass are not.

## The state

- The story's state is a record per message, made of sections: the
  schema's top-level objects.
- A review sends the record as it stood and the messages since. The
  model answers with an update, and the update applied gives the new
  record.
- An update reports a key the record shows as a change, leaving it out
  where nothing changed; a value the record has never held is shown as
  "[requested]", for the update to give. The days rolled over are the
  update's; the days passed are the record's, counted from them.
- A review may ask the author one question; the author's answer asks for
  the review again.
- The author's edits of a state are its overrides, laid on its record
  wherever it is read; the next review starts from the record they
  make.
- A state is laid out by the state schema's outline: its sections
  and their keys, by name.

## The illustrations

- An engine draws a picture for a request; what it hands back is a
  drawing. A provider draws through its client's drawing half, which
  says what each of its drawing models takes. A drawing model is what a
  provider draws with — a model, or a ComfyUI workflow — listed by its
  provider as a model of the drawing kind and named by its spec, the
  provider and its own name for it (`comfyui/portrait.json`): a
  story's, else the illustration role's, the one kept for every story
  that names none; a card portrait's, the portraits role's, else the
  illustration role's.
- The illustrator's prompt job returns a structured prompt: the picture
  in words, its caption, and who is in frame.
  The drawing made of it is sent as a drawing request: a positive and a
  negative prompt, a seed, a shape, and the reference pictures sent
  along.
- A drawing attached to a story is an illustration. Each is of one
  subject: a message, a character (its portrait) or a place. It keeps
  its drawing request as sent, and its prompt response: what the prompt
  job returned for it.
- A redraw sends the drawing request again with a new seed, and adds an
  illustration of the same subject. One of a subject's illustrations is
  selected: the one it shows.
- A picture's shape is wide, square or tall. A message's illustrations
  share one, the shape its first was drawn in; a message with none yet is
  drawn in the story's shape, its illustrator setting's.
- The page sets a message's selected illustration after its reply as a
  plate, as a book sets one; the terminal shows none.
- A `/draw` line is a picture asked in the reader's own words: a message
  no model reads, its illustration drawn without a prompt job.
- Every request an integration sends, and the response to it, goes to
  the integrations log, beside the models' request log.

## The context

- The context keeps the opening and the recent tail verbatim, with scene
  summaries in between.
- An injection is text the context carries besides the story. A tool
  call is an `otk-` block the model writes in its reply.
- Every text otaku sends a model is a template in prompts.toml: a
  prompt asks, a framing frames, a header heads, and a partial is a part
  other templates include by name (`{{> supervisor_rules}}`). A split
  mark is where a template is cut for what is no text
  (`{{*new_messages}}`).

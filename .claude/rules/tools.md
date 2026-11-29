---
paths:
  - "otaku/context/tools.py"
  - "otaku/context/injections.py"
  - "otaku/context/assembler.py"
  - "otaku/backend/story/tools.py"
  - "otaku/backend/story/play.py"
  - "otaku/backend/story/messages/*.py"
  - "otaku/backend/story/settings/*.py"
  - "otaku/web/api/story/messages.py"
  - "otaku/prompts/**/*"
  - "otaku/terminal/tty/render.py"
  - "otaku/terminal/chat/stream.py"
  - "otaku/web/static/js/play/transcript.js"
  - "tests/context/test_assembler.py"
  - "tests/context/test_tools.py"
  - "docs/tools_design.md"
---

# Tools and injections

## Tool calls

A model uses a tool by writing a TOOL CALL in its reply, an `otk-NAME`
fenced block (`context.tools`). otaku owns the convention, never the
API's `tools` field, so it works on every engine (`docs/tools_design.md`
is the decision and the engine facts behind it). The grammar lives in
`context` because the agents and the assembler read it below the
backend.

A tool that is OFF does not exist for the model: its prompt is not
injected, its calls are left off the wire (past ones included), the
reply does not stop at one, otaku neither poses nor runs it, and neither
frontend draws it — the reader sees what the model reads.

## The tools

The tools are `backend.story.tools`'. "Answer" is the question
tool's word alone: the user's. A tool otaku runs is handed the whole app
(`run(app)`), so a tool to come finds what it needs.

One pattern names every tool, telling the tool in general from one use
of it. What is ONE call is singular — the block, the tool's tag (the
word after `otk-`), the class, whose instance is one call
(`otk-question`, `Tool.tag` `question`, `ToolQuestion`); what names the
tool in general is plural — its name, which its setting is stored under
and the interface names it by, its label, its injection and its prompt
key (`Tool.name` `questions`, Questions, "questions",
`tool_questions_prompt`); an uncountable one reads the same in both
(`otk-web-search`, `web_search`, Web search). The notes follow the
pattern in everything but their switch's label, which keeps what they
shipped with (Allow assistant notes). A reminder, which is no tool, is
one text: singular (`story_reminder`, `shared_reminder`).

All of that but the switch's label is the TOOL's: its setting takes the
name it is stored under, what it injects as named (the tool's label,
lowercase) and its prompt's key (`Tool.prompt_name`) from it.

## The play

The play's events are `play`'s own, told as the interface's by
`as_events` (`backend.story.messages`); the wire names them the same
in snake case (`web.api.story.messages.event`: `user_message`, …). A
reply cut at the length limit keeps its call open.

## How the frontends draw a call

Both frontends draw a tool message as its `tool_label` alone — the result
is the model's to read, not the story's: the page's hover hint and the
same text under the label when the reader opens the block, nowhere in
the terminal. A call otaku runs is the call's `status` while it runs —
the terminal's line, rewritten to the turn's label as that lands; the
page's status row, the page drawing the call itself as nothing.

Both frontends draw what the `Story` says: the question it stands on
(`Story.question`) and the tools whose calls are shown (`shown_tools`),
and nothing for any other — the notes with their display switch off
included. `ToolQuestion._OPTION`'s rule is copied in the page as
`readAsk`, for a question still streaming.

## Injections

An `Injection` is text the context carries besides the story
(`context.injections`). `assemble_story` is ONE function, the store
reads included, so its unit tests hand it a stand-in store. An injection
at the "system" position costs the prompt cache nothing; a numbered one
moves with the end, and the cache mark sits above it
(`assembler`, `providers.openai.requests`).

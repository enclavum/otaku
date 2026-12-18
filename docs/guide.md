# otaku — guide

This is a quick guide for the web interface. If you want to play in the terminal, refer to the [terminal guide](terminal_guide.md).

The guide is not exhaustive and highlights only important aspects of how otaku works. In case you have questions, you can create [an issue on GitHub](https://github.com/enclavum/otaku/issues) or send an email to [support@otaku.sh](mailto:support@otaku.sh).

## Playing a story

### Stories

Your plays are organized as stories; you can see the list of your stories in the Stories window. Each story may have a premise (world info or notes for the model) that goes to the system message. As you play the story, you'll be able to see the messages in it on the Messages tab.

You can fork a story into a new one from any message — all messages before will be copied into the new story. You can also resume a story from an earlier message, creating an alternative history in the same story. Messages are never deleted; if you resume from an older message, or regenerate, or make an undo, you can find the discarded messages with the switch below the transcript.

### Tools

If you observe that the model keeps forgetting an instruction or a standing fact, you can write it in the story reminder (aka Author's notes) on the Tools tab; it will be injected in the context tail. To make the model keep track of changing facts, set up trackers in the [supervisor agent](#supervisor-agent) instead.

You can give a hint to the model on how to play with either the `/ooc` or the `/cue` command in the prompt box — either at the beginning of the prompt or at the end of your turn. The `/ooc` stays in history; the `/cue` is only visible to the model during its next turn.

If the selected model supports vision, you can attach pictures to your turns. The pictures stay in the context until the message they are attached to goes to a summary.

### Canvas mode

You can write your story directly in the transcript instead of sending a prompt like in a chat. To do that, click the Canvas icon, the leftmost in the layout line. The story reads as one text, but under the hood it is still a chat, only displayed differently.

After you press Enter, the model continues the story; press Ctrl+Enter (⌘+Enter on a Mac) if you want to add a new paragraph. On a touch screen, Enter starts a new paragraph, and the Send button continues the story. You can also press Enter without typing anything, and the model will continue the story on its own.

## Character cards and story cast

### Characters library

Character cards are not required to play in otaku — you can just start a new story, tell the model which characters you and it are playing, and let it go; later the [extractor agent](#extractor-agent) will automatically find all your story characters.

However, if you prefer playing using cards, you can import them into the Characters library. If you open the library, you'll find the import button. In the import window, you can paste links from the supported websites, or choose your local files with cards. In the same import window, you can preview the characters and choose which to import.

After cards are imported, you can open them, edit the fields if needed, and also generate a new portrait from the card's text (see the [Illustrator agent](#illustrator-agent)), or vice versa — generate a new card text based on the card portrait.

To play with a card, you can open it and click the play button, or you can select multiple cards and start a story with them all. If cards have portraits, you can choose whether the model will see them, if it has vision — a model that sees a character's portrait may play the character better. You can also add a new card to an existing story by clicking the "Invite character" button in the story cast.

### Story cast

Once you've started a story, you'll be able to see its cast in the Cast window. If you started the story from cards, you'll see the characters as cast members immediately. If you didn't use cards, then you'll need to wait for another [extractor agent](#extractor-agent) run for your character to appear in the cast.

Each cast member has its own memories, per scene, that are created and updated by the same extractor agent.

### Linking story cast to the library

Cast members extracted by the [extractor agent](#extractor-agent) can be promoted to character cards. This will allow reusing the character in another story and adding a portrait to them that can be used by the [illustrator agent](#illustrator-agent) when drawing story illustrations.

To create a character card from a standalone cast member, open the Characters library, find the cast member on the right side and drag it

## Agents

### Supervisor agent

The supervisor is triggered automatically after each model reply. Its task is to track the current story state — location, time, who's joined, who's left, etc., as well as your custom trackers — this way, keeping **short-term memory** for the model. To configure your trackers, open the Agents / Supervisor tab and add what you want to track there. Trackers can be either related to the world (e.g. weather or a map location) or tracked for each character (e.g. health). There is no option to configure the format of the trackers, so you can just set e.g. "health (0-100)" — in a human- and LLM-readable form.

You can view the state collected by the supervisor in the panel at the top of the transcript. In its collapsed form, it displays only the location, time and portraits of the characters present in the current scene. If you click the panel, it expands and shows more information, including your custom trackers.

The main point of collecting the state is to **inject it back into the story context**, to make sure the model stays on track with the details you need. To see what is injected, open the Context window, scroll all the way down, where you'll see the "supervisor injection" — this will also help you better understand how to set up your trackers.

### Illustrator agent

Unlike the others, the illustrator runs only on demand, due to the time it takes to generate pictures locally, or possible costs incurred when using cloud APIs.

#### Configuration

To start using the illustrator, you have to enter your local drawing backend URL, or cloud API key(s) in the Settings tab on the Models window. The illustrator supports 4 backends:

- ComfyUI,
- OpenRouter,
- Stable Diffusion ("SD WebUI"): AUTOMATIC1111, Forge, SD.Next, stable-diffusion.cpp,
- any provider through the OpenAI images API ("generic provider").

For all providers except ComfyUI, you choose a model, while for ComfyUI you choose a workflow. In the models list, otaku displays the list of workflows you have saved in ComfyUI; you choose one and nothing else is needed (no export, import, etc.).

#### Illustrating the story

When all is set up correctly, you can see the illustration button to the left of the Send button. Otaku draws in three shapes: wide (16:9), square and portrait (3:4). You can choose between them by right-clicking the illustrator button, or with a long press on mobile.

With an empty prompt, click the button. First, the illustrator will call the story model to write a prompt for the drawing model based on the current scene in the story, then the prompt is sent to the drawing engine. The image being generated will be displayed in progress if the chosen backend and model support it.

If characters in your story are linked to the Characters library and have a portrait, the portrait(s) will be sent to the drawing model to ensure you can recognize your characters — again, if the model supports it.

You can redraw the generated picture by clicking the redraw button, or click the edit button in the top right corner of the picture, edit the prompt and generate a new picture with your edits. With multiple pictures generated, you can browse between them, and otaku remembers which one you stopped at, to show it when you open the story next time. No pictures are deleted automatically. You can only redraw a picture in the same aspect as the existing one.

To ensure consistent style and policies across all illustrations in your story, open the Agents / Illustrator tab and enter a prompt addon (will be appended to all prompts sent to the model) and a negative prompt.

#### Adding a picture from a prompt

If you write something in the prompt box and click the illustrator button, otaku will send your prompt (plus the prompt addon and the negative prompt from the story settings) to the drawing engine. This way, the picture will not be based on the story and won't include your character portraits.

#### Creating character portraits

Finally, you can generate a portrait in a character card based on the card description. Choose a character in the library and click the "Portrait from card" button.

### Extractor agent

The extractor serves three purposes:

- Create summaries from older story messages, forming **long-term memory**.
- Find and extract characters in the story that have not been introduced with a character card. Character cards are not required in otaku to play, and such characters can later be promoted to character cards.
- For all characters, the extractor also creates character memories, as summaries from each character's point of view.

The summaries are used to compact the story context. You can find the exact mechanism in the context [design document](context_design.md), but in short, otaku replaces middle messages in the story with summaries. Pinned messages and character cards added to the story are never summarized to preserve details. Otaku also keeps some messages at the start and at the end to maintain prose.

An extractor run is heavy and takes a long time, so it triggers once you are idle for some time.

### Warm-up agent

The warm-up agent kicks in once it detects that your next turn won't be able to use the model's KV cache, meaning the answer will take a lot of time. It usually happens when a new summary is automatically inserted in the middle of the context as the story grows. To help with that, the agent sends the newly constructed context to the LLM while you are composing your next turn. This warms up the cache and the answer to your turn will become fast.

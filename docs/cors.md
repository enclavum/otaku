# Connecting to your local backends from https://play.otaku.sh

**Note**: the settings below are not needed if you run otaku
[installed](../README.md#how-to-install) or in [Docker](../README.md#docker-version).

The app can connect to your local backends, but some of them need one additional setting turned
on: [CORS](https://en.wikipedia.org/wiki/Cross-origin_resource_sharing).

[play.otaku.sh](https://play.otaku.sh) runs the app entirely in your browser, so its requests to
a local backend come from a web page, not from a program on your machine. A browser lets a page
reach a server only when the server allows that page's address; this permission is called
CORS.

## What each backend needs

### llama.cpp, KoboldCpp, oMLX

Nothing needed: they work with the default settings.

### Ollama

Set `OLLAMA_ORIGINS=https://play.otaku.sh`, then restart Ollama:

- Windows: a user environment variable of that name and value.
- macOS: `launchctl setenv OLLAMA_ORIGINS "https://play.otaku.sh"`.
- Linux: `Environment="OLLAMA_ORIGINS=https://play.otaku.sh"` in its service
  (`systemctl edit ollama`).

### LM Studio

Turn on "Enable CORS" in the server settings, or start the server with `lms server start --cors`.

### Unsloth

Nothing needed for `unsloth studio` and `unsloth run`. In Unsloth Desktop: Settings →
Remote & LAN → "Browser access (CORS)", add `https://play.otaku.sh`.

### ComfyUI

Start it with `--enable-cors-header https://play.otaku.sh`. In the desktop app: Settings →
Server-Config → Network → "Enable CORS header".

### stable-diffusion.cpp

Start `sd-server` with `--cors-origins https://play.otaku.sh`.

### AUTOMATIC1111, Forge

Start them with `--api --cors-allow-origins=https://play.otaku.sh`.

## Browser notes and limitations

### Chrome

The first time, Chrome asks whether the app may reach devices on your local network: allow it.

### Safari

Safari cannot reach a backend on plain HTTP at all; use another browser.

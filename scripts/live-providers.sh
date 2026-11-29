#!/usr/bin/env bash
# Launch the local engines the live smokes (scenarios/live) need.
#
#   llama-server  :8080   (brew install llama.cpp)
#   llama-server  :8081   (a second one, for the decision model)
#   koboldcpp     :5001   (the official standalone binary on PATH)
#   LM Studio     :1234   (started if down — headless when Settings →
#                          Developer → Local LLM Service is enabled,
#                          otherwise this boots the app window. On exit
#                          the server stops and, when the wake brought
#                          the service up, the menu-bar resident quits
#                          too; anything already running stays untouched)
#
# Ollama (:11434) and oMLX (:8000) are assumed to be running already,
# each with a model loaded. A reasoning model that sees — Gemma 4 E4B
# Q4_0 (~4.6 GB) with its projector (~560 MB) — is downloaded on first
# use into $OTAKU_LIVE_MODELS_DIR (default ~/models/otaku-live) and
# shared by llama-server and koboldcpp: the thinking smokes need a
# model with a switch, the image smoke one that takes a photo. The
# dictation smokes take one path each: llama-server writes down through
# that model, whose projector hears; koboldcpp through Whisper —
# whisper.cpp's base.en, q5_1 (~60 MB), downloaded beside it. The
# decision smoke asks a small decision model — Laya, Q8_0 (~450 MB),
# the smallest that answers its questions beyond doubt, downloaded
# beside them — on a llama-server of its own, since a single one holds
# one model; its port is the higher of the two, because otaku finds
# llama.cpp on the lowest port a llama-server was launched with.
# Ollama and oMLX answer theirs with whichever decision model each
# already serves.
# Ctrl+C stops everything this script started.

set -euo pipefail

MODELS_DIR="${OTAKU_LIVE_MODELS_DIR:-$HOME/models/otaku-live}"
GGUF="$MODELS_DIR/gemma-4-E4B-it-Q4_0.gguf"
MMPROJ="$MODELS_DIR/mmproj-gemma-4-E4B-it-Q8_0.gguf"
WHISPER="$MODELS_DIR/ggml-base.en-q5_1.bin"
DECISION="$MODELS_DIR/Laya-Q8_0.gguf"
REPO_URL="https://huggingface.co/ggml-org/gemma-4-E4B-it-GGUF/resolve/main"
WHISPER_URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/main"
DECISION_URL="https://huggingface.co/ggml-org/Laya-GGUF/resolve/main"

# fetch FILE URL: downloaded into place on first use
fetch() {
    if [ ! -f "$1" ]; then
        echo "downloading $(basename "$1") into $MODELS_DIR ..."
        curl -L --fail -o "$1.part" "$2"
        mv "$1.part" "$1"
    fi
}

mkdir -p "$MODELS_DIR"
fetch "$GGUF" "$REPO_URL/$(basename "$GGUF")"
fetch "$MMPROJ" "$REPO_URL/$(basename "$MMPROJ")"
fetch "$WHISPER" "$WHISPER_URL/$(basename "$WHISPER")"
fetch "$DECISION" "$DECISION_URL/$(basename "$DECISION")"

pids=()
started_lms=""
lms_was_down=""
cleanup() {
    [ "${#pids[@]}" -gt 0 ] && kill "${pids[@]}" 2>/dev/null || true
    # `lms server start` detaches — a pid kill never reaches it. Stop it
    # only when this run started it; a server found running is not ours.
    if [ -n "$started_lms" ]; then
        lms server stop >/dev/null 2>&1 || true
        # The wake also left the service resident in the menu bar — quit
        # it only when it was not running before this script. The polite
        # AppleEvent is ignored by the headless service (osascript still
        # reports success), so TERM the process directly; its helpers and
        # the menu-bar icon go with it.
        if [ -n "$lms_was_down" ]; then
            pkill -f "LM Studio.*--run-as-service" 2>/dev/null || true
        fi
    fi
}
trap cleanup EXIT INT TERM

echo "llama-server on :8080 (log: /tmp/otaku-live-llamacpp.log)"
llama-server -m "$GGUF" --mmproj "$MMPROJ" -c 8192 --jinja --host 127.0.0.1 --port 8080 \
    >/tmp/otaku-live-llamacpp.log 2>&1 &
pids+=($!)

echo "llama-server on :8081, the decision model (log: /tmp/otaku-live-llamacpp-decision.log)"
llama-server -m "$DECISION" --host 127.0.0.1 --port 8081 \
    >/tmp/otaku-live-llamacpp-decision.log 2>&1 &
pids+=($!)

echo "koboldcpp on :5001 (log: /tmp/otaku-live-koboldcpp.log)"
koboldcpp --model "$GGUF" --mmproj "$MMPROJ" --whispermodel "$WHISPER" --host 127.0.0.1 \
    --port 5001 --contextsize 8192 --quiet >/tmp/otaku-live-koboldcpp.log 2>&1 &
pids+=($!)

if command -v lms >/dev/null 2>&1; then
    if lms server status 2>/dev/null | grep -q "is running on port"; then
        echo "LM Studio server is up (chats auto-load its model)"
    else
        pgrep -qf "MacOS/LM Studio" || lms_was_down=1
        echo "LM Studio: starting the server (stopped again on exit)"
        if lms server start; then
            started_lms=1
        else
            echo "  could not start — its smokes will skip"
        fi
    fi
    if curl -s -m 3 http://127.0.0.1:1234/v1/models 2>/dev/null | grep -q "API token is required"; then
        echo "  LM Studio requires an API token (its 0.4.16+ default): disable the"
        echo "  requirement in the app's Developer settings, or create a token there —"
        echo "  export it as LMSTUDIO_API_KEY for the live smokes, and set it as"
        echo "  LM Studio's api key in otaku's model picker for interactive use."
    fi
else
    echo "LM Studio: no lms CLI on PATH — its smokes will skip"
fi

echo "ollama (:11434) and omlx (:8000) are assumed up, models loaded."
echo "run: pytest scenarios/live -m live    ·    Ctrl+C stops the engines"
wait

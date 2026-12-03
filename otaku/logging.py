"""Day-rotated logs under one directory — the home folder's `logs`
unless another is handed in — a file a day: `RequestLog`
(every request sent to a model and the answer that came back, paired by
id — the timings and token counts on a plaintext envelope, the bodies
sealed with the session's cipher, so the log protects what the database
protects), `IntegrationsLog` (every request an integration sends a
service, as sent, and the response that came back, paired and sealed
alike — the status and the seconds on the envelope), `SystemLog` (the
app's own unattended work) and `AgentsLog` (the background agents'
jobs) — both content-free: ids and counts,
never story text — and `ErrorLog` (contained crashes' tracebacks, never
their locals: the file sits in plain text beside a possibly-encrypted
database). All best-effort: a failed write warns on stderr once — the one
sanctioned stderr voice below cli — and blocks nothing. Each reads itself
back for `otaku logs` as lines (`render`, `follow`).

Every log stamps local time to the second (`2026-11-11 07:57:50`). A
line of the agents or the system log reads
`<time> - <source> - <LEVEL> - <message>`, the source an agent's name,
`orchestrator` or `system`, padded so a day's lines stand in columns; a
crash, and a request `otaku logs` shows, open under a rule.
"""

import base64
import contextlib
import enum
import json
import os
import secrets
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from datetime import datetime, timedelta
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from otaku import home_folder
from otaku.encryption import Cipher, PlainCipher
from otaku.formatting import decode_text, printable

if TYPE_CHECKING:  # a signature's type alone: reading a log loads no provider
    from otaku.providers import Stats

__all__ = [
    "AgentsLog",
    "DailyLog",
    "ErrorLog",
    "IntegrationsLog",
    "LogLevel",
    "RequestLog",
    "SystemLog",
]


class LogLevel(enum.Enum):
    """How much a line of the agents or the system log matters: the
    normal course (INFO), something gone wrong but handled, the work
    going on (WARNING), a failure (ERROR). `name` is the word a line
    carries."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


# What opens a crash in the error log, and a request and the summary as
# `otaku logs` shows them: a rule, a blank line, then the header.
_RULE = "=" * 120
# A request or an answer whose body the cipher cannot open.
_UNREADABLE = "  <unreadable: wrong key or corrupted>"
# How much of a log file is read at a time from its end, and how often a
# followed log is looked at again.
_BLOCK = 1 << 16
_FOLLOW_SECONDS = 0.5
# What the agents log's source is padded to: the longest one, the
# orchestrator — longer than any agent's name to come ("illustrator") —
# and the level likewise, so every day's columns line up.
_SOURCE_WIDTH = len("orchestrator")
_LEVEL_WIDTH = max(len(level.name) for level in LogLevel)

# A request-log line as parsed, or its body opened.
_Json = dict[str, object]


class DailyLog:
    """The base every log shares: a `<name>-YYYYMMDD<suffix>` file a
    day, written under one lock and pruned to the days kept, and read
    back an entry at a time — from its end, or as it grows."""

    # Its files' prefix, and `otaku logs`' word for it.
    name: ClassVar[str]
    _suffix: ClassVar[str] = ".log"

    def __init__(self, directory: Path | None = None, *, keep_days: int | None = None) -> None:
        self._dir = logs_dir() if directory is None else directory
        # `[logs] days`: 0 writes nothing; None — a log only read, or one
        # written where config.toml could not be read — prunes nothing.
        self._keep_days = keep_days
        self._lock = threading.Lock()  # appends come from the agents' and the REPL's threads
        self._warned = False

    def render(self, count: int | None) -> list[str]:
        """The newest `count` entries (every one for None), oldest first,
        as `otaku logs` shows them, a line each."""
        entries = list(islice(self._entries(), count))
        return [line for entry in reversed(entries) for line in entry]

    def follow(self) -> Iterator[str]:
        """The lines written from now on, as they are written: today's
        file followed from its end, and the next day's from its start
        once the day turns. Never ends — its reader stops it."""
        day = _today()
        path = self._path(day)
        offset, pending = (path.stat().st_size if path.exists() else 0), b""
        while True:
            path = self._path(day)
            if path.exists():
                with path.open("rb") as f:
                    f.seek(offset)
                    chunk = f.read()
                offset += len(chunk)
                *complete, pending = (pending + chunk).split(b"\n")
                yield from map(_line, complete)
            if _today() != day:
                day, offset, pending = _today(), 0, b""
            else:
                time.sleep(_FOLLOW_SECONDS)

    def prune(self) -> int:
        """Delete the day files older than the days kept, today the first
        of them — every one at 0; how many went."""
        if self._keep_days is None:
            return 0
        now = datetime.now().astimezone()
        first_kept = (now - timedelta(days=self._keep_days - 1)).strftime("%Y%m%d")
        pruned = 0
        for day in self._days():
            if day < first_kept:
                with contextlib.suppress(OSError):
                    self._path(day).unlink()
                    pruned += 1
        return pruned

    def _entries(self) -> Iterator[list[str]]:
        """The log's entries, newest first, each its lines in order: a
        line each, where a log groups none."""
        for line in self._newest_lines():
            yield [line]

    def _newest_lines(self) -> Iterator[str]:
        """Every line of the log, newest first — each day's file read from
        its end a block at a time, so a reader after the newest few never
        reads the rest."""
        for day in reversed(self._days()):
            yield from _backward(self._path(day))

    def _days(self) -> list[str]:
        """The days the log holds, oldest first, as their files name them."""
        prefix = f"{self.name}-"
        found = sorted(self._dir.glob(f"{prefix}????????{self._suffix}"))
        return [path.name[len(prefix) : -len(self._suffix)] for path in found]

    def _path(self, day: str) -> Path:
        return self._dir / f"{self.name}-{day}{self._suffix}"

    def _append(self, entry: str) -> Path:
        """Append one `entry` to today's file under the lock, its line end
        added, unless the log is off; warn on stderr once per instance when
        the write fails, naming which log it was — several of these run at
        once. Returns the day's path."""
        path = self._path(_today())
        if self._keep_days == 0:
            return path
        try:
            with self._lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as f:
                    f.write(entry + "\n")
        except OSError as e:
            if not self._warned:
                self._warned = True
                print(f"otaku: {self.name} logging failed: {e}", file=sys.stderr)
        return path


class ErrorLog(DailyLog):
    name = "error"

    def record(self, context: str, exc: BaseException) -> Path:
        """Append one crash under a rule: the time and `context`, then the
        traceback, a blank line after it. Returns the day's file, for the
        on-screen notice; never raises."""
        body = "".join(traceback.format_exception(exc))
        return self._append(f"{_RULE}\n\n{_timestamp()} {context}\n{body}")

    def _entries(self) -> Iterator[list[str]]:
        """A crash each, from its rule to the blank line after it; the
        lines before the oldest rule, crashes written before they opened
        under one, come as one entry."""
        crash: list[str] = []
        for line in self._newest_lines():
            crash.append(line)
            if line == _RULE:
                yield crash[::-1]
                crash = []
        if crash:
            yield crash[::-1]


class SystemLog(DailyLog):
    name = "system"

    def record(self, action: str, level: LogLevel = LogLevel.INFO) -> None:
        """Append one action line, its source `system` — work done or
        declined with the reason, never scheduling noise. Never raises."""
        self._append(f"{_timestamp()} - system - {level.name:<{_LEVEL_WIDTH}} - {action}")


class AgentsLog(DailyLog):
    name = "agents"

    def __init__(
        self,
        directory: Path | None = None,
        *,
        keep_days: int | None = None,
        agent: str | None = None,
    ) -> None:
        """`agent` narrows what is read back (`render`, `follow`) to the
        lines under that source; every one is written."""
        super().__init__(directory, keep_days=keep_days)
        self._agent = agent

    def record(self, source: str, message: str, level: LogLevel = LogLevel.INFO) -> None:
        """Append one line under `source`: an agent's name — a job's life,
        written alike for every agent by the runner, or the agent's own
        detail — or the orchestrator, for what it decided. Never raises."""
        self._append(
            f"{_timestamp()} - {source:<{_SOURCE_WIDTH}} - {level.name:<{_LEVEL_WIDTH}} - {message}"
        )

    def follow(self) -> Iterator[str]:
        return filter(self._is_read, super().follow())

    def _entries(self) -> Iterator[list[str]]:
        for line in filter(self._is_read, self._newest_lines()):
            yield [line]

    def _is_read(self, line: str) -> bool:
        """Whether `line` is read back: every one, or the named agent's alone."""
        if self._agent is None:
            return True
        columns = line.split(" - ", 2)
        return len(columns) == 3 and columns[1].rstrip() == self._agent


class _SealedLog(DailyLog):
    """A log of JSON lines, each a plaintext envelope and a body sealed
    with the session's cipher — readable inline JSON under the plain
    cipher — what the request log and the integrations log share."""

    _suffix = ".jsonl"

    def __init__(self, directory: Path, cipher: Cipher, *, keep_days: int | None = None) -> None:
        """The envelope is plaintext; the body is sealed with `cipher`."""
        super().__init__(directory, keep_days=keep_days)
        self._cipher = cipher

    def _append_entry(self, envelope: _Json, body: _Json) -> None:
        """One line: the plaintext envelope stamped, the body riding it
        sealed — inline JSON under the plain cipher."""
        entry: _Json = {"ts": _timestamp(), **envelope}
        if isinstance(self._cipher, PlainCipher):
            entry["body"] = body
        else:
            sealed = self._cipher.seal(json.dumps(body, ensure_ascii=False).encode("utf-8"))
            entry["body_sealed"] = base64.b64encode(sealed).decode()
        self._append(json.dumps(entry, ensure_ascii=False))

    def _open(self, raw: _Json) -> _Json | None:
        """A parsed line's body, opened with the session cipher — None
        when it cannot be read back (wrong key, corrupt line)."""
        body = raw.get("body")
        if isinstance(body, dict):
            return body
        sealed = raw.get("body_sealed")
        if not isinstance(sealed, str):
            return None
        try:
            opened = json.loads(self._cipher.unseal(base64.b64decode(sealed)).decode("utf-8"))
        except Exception:
            return None
        return opened if isinstance(opened, dict) else None

    def _pair_requests(self, reply_kind: str) -> Iterator[tuple[_Json, _Json | None]]:
        """Each request with what came back for it (the line of
        `reply_kind`) where one was recorded, newest first — read from the
        end, a reply comes before its request."""
        replies: dict[str, _Json] = {}
        for line in self._newest_lines():
            raw = self._parsed(line)
            if raw is None:
                continue
            request_id = str(raw.get("request_id", ""))
            if raw.get("kind") == reply_kind:
                replies.setdefault(request_id, raw)
            else:
                yield raw, replies.pop(request_id, None) if request_id else None

    @staticmethod
    def _parsed(line: str) -> _Json | None:
        """One line of the log as JSON — None for a corrupt one."""
        try:
            raw = json.loads(line)
        except json.JSONDecodeError:
            return None
        return raw if isinstance(raw, dict) else None

    @staticmethod
    def _tag(raw: _Json) -> str:
        """A request's id as its rows show it, pairing a reply to it."""
        return f"  #{raw['request_id']}" if raw.get("request_id") else ""

    @staticmethod
    def _number(raw: _Json, name: str) -> float | None:
        """An envelope number — None where it is missing, or a hand edit
        or corruption put something else there."""
        value = raw.get(name)
        return float(value) if isinstance(value, int | float) else None


class RequestLog(_SealedLog):
    name = "requests"

    def record_request(self, provider: str, purpose: str, body: _Json) -> str:
        """Append one request, BEFORE it is sent — a crash mid-stream
        must not unrecord what left the machine, its pictures elided to
        their size (`elide_pictures`). Returns the request id the answer
        is later filed under. Best-effort; never fails the request."""
        request_id = secrets.token_hex(4)
        envelope: _Json = {"provider": provider, "purpose": purpose, "request_id": request_id}
        self._append_entry(envelope, self.elide_pictures(body))
        return request_id

    def record_response(
        self,
        provider: str,
        purpose: str,
        request_id: str,
        *,
        status: str,
        stats: "Stats",
        text: str,
        reasoning: str = "",
    ) -> None:
        """Append what a request's stream came to: the status — "ok",
        "cancelled" or "failed: <the provider's sentence>" — the timings
        and token counts on the envelope, the answer's text (and reasoning,
        when the model sent any) sealed like a request body. Written however
        the stream ended — a cancelled or failed one records what had
        arrived. Best-effort; never raises."""
        first = stats.first_token_seconds
        known: _Json = {
            "first_token_seconds": None if first is None else round(first, 2),
            "finish_reason": stats.finish_reason or None,
            "prompt_tokens": stats.prompt_tokens,
            "completion_tokens": stats.completion_tokens,
            "cached_tokens": stats.cached_tokens,
        }
        envelope: _Json = {
            "provider": provider,
            "purpose": purpose,
            "kind": "answer",
            "request_id": request_id,
            "status": status,
            "seconds": round(stats.total_seconds, 2),
            **{name: value for name, value in known.items() if value is not None},
        }
        body: _Json = {"text": text, **({"reasoning": reasoning} if reasoning else {})}
        self._append_entry(envelope, body)

    def render(self, count: int | None) -> list[str]:
        """The newest `count` requests (every one for None), oldest first,
        each with its answer where one was recorded, and a summary after
        them — read from the log's end and a body opened only where it is
        shown, so a day of long prompts costs nothing it does not show.
        Display goes through `formatting.printable`; the log stores every
        byte."""
        shown = list(islice(self._requests(), count))[::-1]
        lines: list[str] = []
        for request, answer in shown:
            lines += self._request_lines(request)
            if answer is not None:
                lines += self._answer_lines(answer)
        return [*lines, *self._summary_lines(shown)]

    def follow(self) -> Iterator[str]:
        """New requests and answers as they are written, each as `render`
        shows it."""
        for line in super().follow():
            raw = self._parsed(line)
            if raw is not None:
                is_answer = raw.get("kind") == "answer"
                yield from self._answer_lines(raw) if is_answer else self._request_lines(raw)

    @staticmethod
    def elide_pictures(body: _Json) -> _Json:
        """The request with each picture's bytes replaced by a note of
        their size, the rest untouched: the log keeps what the model was
        TOLD, and a picture is half a megabyte of base64 per turn it
        rides — a day of them would be a day of megabytes nobody reads.
        Pure; a body without messages, or with plain-string ones, comes
        back as it is."""
        messages = body.get("messages")
        if not isinstance(messages, list):
            return body
        kept: list[object] = []
        for message in messages:
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, list):
                kept.append(message)
                continue
            parts: list[object] = []
            for part in content:
                url = part.get("image_url", {}).get("url") if isinstance(part, dict) else None
                if isinstance(url, str) and url.startswith("data:"):
                    head, _, data = url.partition(",")
                    note = f"{head},<{len(data):,} chars elided>"
                    parts.append({**part, "image_url": {**part["image_url"], "url": note}})
                else:
                    parts.append(part)
            kept.append({**message, "content": parts})
        return {**body, "messages": kept}

    @staticmethod
    def parts_text(content: list[object]) -> str:
        """A parts-form message as one line: its text parts as they are,
        and a picture as a mark naming its type and how much rode — from
        the elided note a logged request carries, or the data itself in a
        line written before pictures were elided. The prompt-cache markers
        are not per part; they show in the request's own row."""
        out: list[str] = []
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "image_url":
                url = str(part.get("image_url", {}).get("url", ""))
                head, _, data = url.partition(",")
                media_type = head.removeprefix("data:").partition(";")[0] or "picture"
                size = (
                    data.strip("<>").removesuffix(" chars elided")
                    if data.startswith("<")
                    else f"{len(data):,}"
                )
                out.append(f"[picture {media_type}, {size} chars]")
            else:
                out.append(str(part.get("text", "")))
        return " ".join(piece for piece in out if piece)

    def _requests(self) -> Iterator[tuple[_Json, _Json | None]]:
        """Each request with its answer where one was recorded, newest
        first."""
        return self._pair_requests("answer")

    def _request_lines(self, raw: _Json) -> list[str]:
        """One request: under a rule, its header row, the non-message
        fields as one JSON row, then each message after a blank line —
        the record is the JSON as sent; this is only how it reads."""
        ts, provider, purpose = (raw.get(key, "?") for key in ("ts", "provider", "purpose"))
        out = [_RULE, "", f"{ts}  {provider}  [{purpose}]{self._tag(raw)}"]
        body = self._open(raw)
        if body is None:
            return [*out, _UNREADABLE, ""]
        meta = {key: value for key, value in body.items() if key != "messages"}
        out.append(f"  {printable(json.dumps(meta, ensure_ascii=False))}")
        messages = body.get("messages")
        for message in messages if isinstance(messages, list) else []:
            if isinstance(message, dict):
                content = message.get("content")
                text = self.parts_text(content) if isinstance(content, list) else content
                out += ["", f"  [{message.get('role')}] {printable(str(text))}"]
        return [*out, ""]

    def _answer_lines(self, raw: _Json) -> list[str]:
        """One answer: what the stream came to on its header row, then the
        text (and reasoning) that arrived."""
        seconds, first, prompt, cached, reply = (
            self._number(raw, name)
            for name in (
                "seconds",
                "first_token_seconds",
                "prompt_tokens",
                "cached_tokens",
                "completion_tokens",
            )
        )
        account = [str(raw.get("status") or "?")]
        if seconds is not None:
            account.append(f"total {seconds:.1f}s")
        if first is not None:
            account.append(f"first token {first:.1f}s")
        if prompt is not None:
            account.append(
                f"prompt {prompt:,.0f}{f' (cached {cached:,.0f})' if cached else ''} tok"
            )
        if reply is not None:
            account.append(f"reply {reply:,.0f} tok")
        head = f"--- {raw.get('ts', '?')}  answer  [{raw.get('purpose', '?')}]{self._tag(raw)}"
        out = [f"{head}  {' · '.join(account)}"]
        body = self._open(raw)
        if body is None:
            return [*out, _UNREADABLE, ""]
        if body.get("reasoning"):
            out.append(f"  [reasoning] {printable(str(body['reasoning']))}")
        return [*out, f"  [assistant] {printable(str(body.get('text', '')))}", ""]

    def _summary_lines(self, shown: list[tuple[_Json, _Json | None]]) -> list[str]:
        """The requests shown in numbers, per purpose, off their answers'
        envelopes — nothing sealed rides there, so it reads without the
        key."""
        if not shown:
            return []
        names = ("seconds", "prompt_tokens", "cached_tokens", "completion_tokens")
        totals: dict[str, list[float]] = {}
        for _, answer in shown:
            if answer is not None:
                purpose = str(answer.get("purpose", "?"))
                numbers = [1.0, *(self._number(answer, name) or 0.0 for name in names)]
                totals[purpose] = [
                    a + b for a, b in zip(totals.get(purpose, [0.0] * 5), numbers, strict=True)
                ]
        out = [_RULE, "", "summary"]
        width = max(map(len, totals), default=0)
        for purpose, (answered, seconds, prompt, cached, reply) in sorted(totals.items()):
            cached_note = f" (cached {cached:,.0f})" if cached else ""
            out.append(
                f"  {purpose:<{width}}  {answered:.0f} answered · {seconds:.1f}s"
                f" · prompt {prompt:,.0f}{cached_note} → reply {reply:,.0f} tok"
            )
        unanswered = sum(answer is None for _, answer in shown)
        if unanswered:
            out.append(f"  {unanswered} request(s) without a recorded answer")
        return out


class IntegrationsLog(_SealedLog):
    """Every request an integration sends a service, written before it
    goes — its method, url and body as sent, never its headers, which
    carry a key — and the response that came back, paired by id: under
    the integration (`web_search`, `drawing`) and, for a drawing, its
    engine (`drawing_engine`: `comfyui`); the status and the seconds on
    the response's envelope."""

    name = "integrations"

    def record_request(self, integration: str, request: _Json, *, drawing_engine: str = "") -> str:
        """Append one request, BEFORE it is sent. Returns the request id
        the response is later filed under. Best-effort; never fails the
        request."""
        request_id = secrets.token_hex(4)
        envelope: _Json = {**self._source(integration, drawing_engine), "request_id": request_id}
        self._append_entry(envelope, request)
        return request_id

    def record_response(
        self,
        integration: str,
        request_id: str,
        *,
        status: str,
        seconds: float,
        response: _Json,
        drawing_engine: str = "",
    ) -> None:
        """Append what came back for a request: the status — "ok" or
        "failed: <why>" — and the seconds on the envelope, the response
        sealed like the request: its HTTP status and its JSON, or a file's
        type and size. Best-effort; never raises."""
        envelope: _Json = {
            **self._source(integration, drawing_engine),
            "kind": "response",
            "request_id": request_id,
            "status": status,
            "seconds": round(seconds, 2),
        }
        self._append_entry(envelope, response)

    def render(self, count: int | None) -> list[str]:
        """The newest `count` requests (every one for None), oldest first,
        each with its response where one was recorded."""
        shown = list(islice(self._pair_requests("response"), count))[::-1]
        lines: list[str] = []
        for request, response in shown:
            lines += self._request_lines(request)
            if response is not None:
                lines += self._response_lines(response)
        return lines

    def follow(self) -> Iterator[str]:
        """New requests and responses as they are written, each as
        `render` shows it."""
        for line in super().follow():
            raw = self._parsed(line)
            if raw is not None:
                is_response = raw.get("kind") == "response"
                yield from self._response_lines(raw) if is_response else self._request_lines(raw)

    @staticmethod
    def _source(integration: str, drawing_engine: str) -> _Json:
        """Who a line is of: the integration, and a drawing's engine."""
        return {
            "integration": integration,
            **({"drawing_engine": drawing_engine} if drawing_engine else {}),
        }

    def _request_lines(self, raw: _Json) -> list[str]:
        """One request: under a rule, its header row, then the request as
        sent, as one JSON row."""
        source = "/".join(
            str(raw[key]) for key in ("integration", "drawing_engine") if raw.get(key)
        )
        out = [_RULE, "", f"{raw.get('ts', '?')}  {source or '?'}{self._tag(raw)}"]
        body = self._open(raw)
        if body is None:
            return [*out, _UNREADABLE, ""]
        return [*out, f"  {printable(json.dumps(body, ensure_ascii=False))}", ""]

    def _response_lines(self, raw: _Json) -> list[str]:
        """One response: its status and seconds on its header row, then the
        response as one JSON row."""
        seconds = self._number(raw, "seconds")
        account = [str(raw.get("status") or "?")]
        if seconds is not None:
            account.append(f"total {seconds:.1f}s")
        head = f"--- {raw.get('ts', '?')}  response{self._tag(raw)}  {' · '.join(account)}"
        body = self._open(raw)
        if body is None:
            return [head, _UNREADABLE, ""]
        return [head, f"  {printable(json.dumps(body, ensure_ascii=False))}", ""]


def logs_dir(home: Path | None = None) -> Path:
    """Where the home folder `home` keeps its logs, otaku's own
    (`otaku.home_folder`) by default."""
    return home_folder(home) / "logs"


def _timestamp() -> str:
    """Now as every log writes it: local time, to the second."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    """Today as a day's file is named: YYYYMMDD, local time."""
    return datetime.now().astimezone().strftime("%Y%m%d")


def _backward(path: Path) -> Iterator[str]:
    """The lines of `path`, last first, read from its end a block at a
    time — the file's own final line end ending no line."""
    with path.open("rb") as f:
        end = f.seek(0, os.SEEK_END)
        f.seek(max(0, end - 1))
        if f.read(1) == b"\n":
            end -= 1
        pending = b""
        while end > 0:
            start = max(0, end - _BLOCK)
            f.seek(start)
            pieces = (f.read(end - start) + pending).split(b"\n")
            # A block's first piece may begin in the block before it.
            pending = pieces.pop(0) if start else b""
            end = start
            yield from map(_line, reversed(pieces))


def _line(piece: bytes) -> str:
    """One line of a log file as text, whatever wrote it."""
    return decode_text(piece.rstrip(b"\r"))

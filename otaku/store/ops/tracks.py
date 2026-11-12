"""The supervisor's tracks: what it tracked at each message — what the
model answered about it and the story's state there (`store.schema.Track`).

Derived, as the lore is, and current the same way: a track whose message
was undone away is left out, and stands again once its message does.
Both texts are JSON objects the store keeps whole and never reads into;
a state is written as given, or as a merge of some of its keys
(`update_state`) that keeps every other.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from otaku.store.database import Database
from otaku.store.schema import Track


class TrackOps:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        story_id: int,
        message_id: int,
        *,
        answer: Mapping[str, Any] | None = None,
        state: Mapping[str, Any],
        provider: str | None = None,
        model: str | None = None,
    ) -> int:
        """The message's track, and who made it. A message has one: the
        track it already had is replaced, its id kept."""
        now = self._db.now()
        sealed_answer = self._db.seal_opt(None if answer is None else _dump(answer))
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "INSERT INTO tracks (story_id, message_id, answer, state, provider, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (message_id) DO UPDATE SET answer = excluded.answer, state = excluded.state, provider = excluded.provider, model = excluded.model, updated_at = excluded.updated_at",
                (story_id, message_id, sealed_answer, self._db.seal(_dump(state)), provider, model, now, now),
            )
            row = conn.execute(
                "SELECT id FROM tracks WHERE message_id = ?",
                (message_id,),
            ).fetchone()
            # fmt: on
        return int(row[0])

    def get(self, message_id: int) -> Track | None:
        """The track at `message_id`; None for a message not tracked."""
        # fmt: off
        row = self._db.conn.execute(
            "SELECT id, message_id, answer, state, provider, model, updated_at FROM tracks WHERE message_id = ?",
            (message_id,),
        ).fetchone()
        # fmt: on
        return self._track(row) if row else None

    def update_state(self, message_id: int, values: Mapping[str, Any]) -> None:
        """`values` merged into the state at `message_id`: each of its
        keys replaced, every other kept — the reader's fix, which leaves
        what the model answered as it was. Raises ValueError for a
        message not tracked."""
        with self._db.conn as conn:
            # fmt: off
            row = conn.execute(
                "SELECT state FROM tracks WHERE message_id = ?",
                (message_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"no track at message {message_id}")
            state = {**_load(self._db.unseal(row[0])), **values}
            conn.execute(
                "UPDATE tracks SET state = ?, updated_at = ? WHERE message_id = ?",
                (self._db.seal(_dump(state)), self._db.now(), message_id),
            )
            # fmt: on

    def get_latest(self, story_id: int, message_ids: Sequence[int]) -> Track | None:
        """The newest track among `message_ids` (the story's messages as
        of now) — the story's state as it stands, that one alone
        decrypted. A track whose message was undone away is left out,
        as a scene is; None where none of them was tracked."""
        current = set(message_ids)
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT message_id FROM tracks WHERE story_id = ? ORDER BY message_id DESC",
            (story_id,),
        ).fetchall()
        # fmt: on
        newest = next((int(tracked) for (tracked,) in rows if tracked in current), None)
        return self.get(newest) if newest is not None else None

    def _track(self, row: Sequence[Any]) -> Track:
        """A row as `get` selects it, unsealed."""
        track_id, message_id, answer, state, provider, model, updated_at = row
        return Track(
            id=int(track_id),
            message_id=int(message_id),
            answer=None if answer is None else _load(self._db.unseal(answer)),
            state=_load(self._db.unseal(state)),
            provider=provider,
            model=model,
            updated_at=updated_at,
        )


def _dump(value: Mapping[str, Any]) -> str:
    """A JSON object as the column's text."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _load(text: str) -> dict[str, Any]:
    """The column's text read back; a text that is no JSON object reads
    as an empty one."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}

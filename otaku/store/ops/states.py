"""The story's states: the supervisor's at each message — the update the
model reported about it and the record of the story's state it makes —
and the author's edits to lay on that record (`store.schema.State`).

Derived, as the lore is, and current the same way: a state whose message
was undone away is left out, and stands again once its message does.
The three texts are JSON objects the store keeps whole, as given, and
never reads into: a review replaces the update and the record and keeps
the edits. `update` is a word of SQL's own, so every statement quotes
the column.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from otaku.store.database import Database
from otaku.store.schema import State


class StateOps:
    def __init__(self, db: Database) -> None:
        self._db = db

    def get(self, message_id: int) -> State | None:
        """The state at `message_id`; None for a message with none."""
        # fmt: off
        row = self._db.conn.execute(
            'SELECT id, message_id, "update", record, overrides, provider, model, updated_at FROM states WHERE message_id = ?',
            (message_id,),
        ).fetchone()
        # fmt: on
        return self._state(row) if row else None

    def set(
        self,
        story_id: int,
        message_id: int,
        *,
        update: Mapping[str, Any] | None = None,
        record: Mapping[str, Any],
        provider: str | None = None,
        model: str | None = None,
    ) -> int:
        """The message's state, and who made it. A message has one: the
        state it already had is replaced, its id kept."""
        now = self._db.now()
        sealed_update = self._db.seal_opt(None if update is None else _dump(update))
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                'INSERT INTO states (story_id, message_id, "update", record, provider, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) '
                'ON CONFLICT (message_id) DO UPDATE SET "update" = excluded."update", record = excluded.record, provider = excluded.provider, model = excluded.model, updated_at = excluded.updated_at',
                (story_id, message_id, sealed_update, self._db.seal(_dump(record)), provider, model, now, now),
            )
            row = conn.execute(
                "SELECT id FROM states WHERE message_id = ?",
                (message_id,),
            ).fetchone()
            # fmt: on
        return int(row[0])

    def set_overrides(self, message_id: int, overrides: Mapping[str, Any]) -> bool:
        """The author's edits of the state at `message_id`, replacing the
        ones it had — none for an empty object. False where the message
        has no state."""
        sealed = self._db.seal(_dump(overrides)) if overrides else None
        with self._db.conn as conn:
            # fmt: off
            changed = conn.execute(
                "UPDATE states SET overrides = ?, updated_at = ? WHERE message_id = ?",
                (sealed, self._db.now(), message_id),
            ).rowcount
            # fmt: on
        return changed > 0

    def get_latest(self, story_id: int, message_ids: Sequence[int]) -> State | None:
        """The newest state among `message_ids` (the story's messages as
        of now) — the story's state as it stands, that one alone
        decrypted. A state whose message was undone away is left out, as
        a scene is; None where none of them has one."""
        current = set(message_ids)
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT message_id FROM states WHERE story_id = ? ORDER BY message_id DESC",
            (story_id,),
        ).fetchall()
        # fmt: on
        newest = next((int(message_id) for (message_id,) in rows if message_id in current), None)
        return self.get(newest) if newest is not None else None

    def _state(self, row: Sequence[Any]) -> State:
        """A row as `get` selects it, unsealed."""
        state_id, message_id, update, record, overrides, provider, model, updated_at = row
        return State(
            id=int(state_id),
            message_id=int(message_id),
            update=None if update is None else _load(self._db.unseal(update)),
            record=_load(self._db.unseal(record)),
            overrides={} if overrides is None else _load(self._db.unseal(overrides)),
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

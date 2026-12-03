"""A story's illustrations (`store.schema.Illustration`) — a drawing once
attached to a story — each of one SUBJECT: a message, a character's
portrait (by the character) or a place (by its name, sealed) — the last
two the story's own, kept for likeness.

A subject's illustrations are kept, a redraw adding one: one of them is
SELECTED, what the subject shows — a new one as it lands, another once
the reader steps to it, a neighbour once the selected one is deleted
(the one before, else after) — so a reload shows the one the reader
left. An index holds one selected per message and per character; a
place's name is sealed, so its one is held here. An illustration whose
message was undone away is the caller's to leave out, as a state is; a
portrait goes with its character, and a character merged into another
hands its portraits over (`store.characters.merge`). The two texts are
JSON objects the store keeps whole, as given, and reads into for one
thing alone: the pictures the drawing request sent along, by file name
(`references`), kept in the folder while a redraw may send them again.
The picture is a file in the folder (`store.files`), named by plain
columns.
"""

import builtins
import json
from collections.abc import Mapping, Sequence
from sqlite3 import Connection
from typing import Any

from otaku.store.database import Database
from otaku.store.pictures import Attachment
from otaku.store.schema import Illustration


class IllustrationOps:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        story_id: int,
        *,
        message_id: int | None = None,
        character_id: int | None = None,
        place_name: str | None = None,
        prompt_response: Mapping[str, Any],
        drawing_request: Mapping[str, Any],
        picture: Attachment,
        provider: str | None = None,
        model: str | None = None,
    ) -> int:
        """An illustration of one subject — the message, the character's
        portrait or the place — and who drew it: selected, the subject's
        one selected before it no longer; its id. Raises ValueError where
        not exactly one subject is named."""
        if (message_id is not None) + (character_id is not None) + (place_name is not None) != 1:
            raise ValueError("an illustration is of exactly one subject")
        now = self._db.now()
        with self._db.conn as conn:
            self._deselect(
                conn, self._subject_ids(conn, story_id, message_id, character_id, place_name), now
            )
            # fmt: off
            cur = conn.execute(
                "INSERT INTO illustrations (story_id, message_id, character_id, place_name, prompt_response, drawing_request, file, width, height, size, selected, provider, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
                (story_id, message_id, character_id, self._db.seal_opt(place_name), self._db.seal(_dump(prompt_response)), self._db.seal(_dump(drawing_request)), picture.file, picture.width, picture.height, picture.size, provider, model, now, now),
            )
            # fmt: on
        return int(cur.lastrowid or 0)

    def get(self, illustration_id: int) -> Illustration | None:
        """The illustration `illustration_id`; None for none."""
        # fmt: off
        row = self._db.conn.execute(
            "SELECT id, message_id, character_id, place_name, prompt_response, drawing_request, file, width, height, size, selected, provider, model, updated_at FROM illustrations WHERE id = ?",
            (illustration_id,),
        ).fetchone()
        # fmt: on
        return self._illustration(row) if row else None

    def list(self, story_id: int) -> builtins.list[Illustration]:
        """Every illustration of the story, of every subject — messages' on any
        branch, callers intersecting with the chain — oldest first."""
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT id, message_id, character_id, place_name, prompt_response, drawing_request, file, width, height, size, selected, provider, model, updated_at FROM illustrations WHERE story_id = ? ORDER BY id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [self._illustration(row) for row in rows]

    def delete(self, illustration_id: int) -> bool:
        """Remove the illustration; its file goes with the next sweep
        (`Store.sweep_files`). Where it was the selected one, its
        subject's illustration before it is selected, else the one after.
        False where there was none."""
        now = self._db.now()
        with self._db.conn as conn:
            subject = self._subject_of(conn, illustration_id)
            if subject is None:
                return False
            siblings = self._subject_ids(conn, *subject)
            # fmt: off
            selected = conn.execute(
                "SELECT selected FROM illustrations WHERE id = ?",
                (illustration_id,),
            ).fetchone()[0]
            conn.execute(
                "DELETE FROM illustrations WHERE id = ?",
                (illustration_id,),
            )
            # fmt: on
            if selected:
                before = [i for i in siblings if i < illustration_id]
                after = [i for i in siblings if i > illustration_id]
                neighbour = max(before) if before else min(after) if after else None
                if neighbour is not None:
                    self._select(conn, neighbour, now)
        return True

    def get_selected(
        self,
        story_id: int,
        *,
        message_id: int | None = None,
        character_id: int | None = None,
        place_name: str | None = None,
    ) -> Illustration | None:
        """The illustration the one subject named shows; None for a subject with
        none."""
        ids = self._subject_ids(self._db.conn, story_id, message_id, character_id, place_name)
        if not ids:
            return None
        placeholders = ", ".join("?" * len(ids))
        # fmt: off
        row = self._db.conn.execute(
            f"SELECT id, message_id, character_id, place_name, prompt_response, drawing_request, file, width, height, size, selected, provider, model, updated_at FROM illustrations WHERE id IN ({placeholders}) AND selected = 1",
            ids,
        ).fetchone()
        # fmt: on
        return self._illustration(row) if row else None

    def set_selected(self, illustration_id: int) -> bool:
        """Select the illustration — what its subject shows from now on, the one
        selected before it no longer. False where there is none."""
        now = self._db.now()
        with self._db.conn as conn:
            subject = self._subject_of(conn, illustration_id)
            if subject is None:
                return False
            others = [i for i in self._subject_ids(conn, *subject) if i != illustration_id]
            self._deselect(conn, others, now)
            self._select(conn, illustration_id, now)
        return True

    def get_file_names(self) -> builtins.set[str]:
        """Every file name an illustration carries, of any story: its
        picture, and the pictures its drawing request sent along — a
        place's, a portrait — kept while a redraw may send them again."""
        # fmt: off
        rows = self._db.conn.execute("SELECT file, drawing_request FROM illustrations").fetchall()
        # fmt: on
        names: builtins.set[str] = set()
        for file, drawing_request in rows:
            names.add(str(file))
            references = _load(self._db.unseal(drawing_request)).get("references")
            if isinstance(references, builtins.list):
                names.update(name for name in references if isinstance(name, str))
        return names

    def _subject_of(
        self, conn: Connection, illustration_id: int
    ) -> tuple[int, int | None, int | None, str | None] | None:
        """The illustration's story and subject, its place name unsealed;
        None for no illustration."""
        # fmt: off
        row = conn.execute(
            "SELECT story_id, message_id, character_id, place_name FROM illustrations WHERE id = ?",
            (illustration_id,),
        ).fetchone()
        # fmt: on
        if row is None:
            return None
        story_id, message_id, character_id, place_name = row
        return story_id, message_id, character_id, self._db.unseal_opt(place_name)

    def _subject_ids(
        self,
        conn: Connection,
        story_id: int,
        message_id: int | None,
        character_id: int | None,
        place_name: str | None,
    ) -> builtins.list[int]:
        """The ids of the one subject's illustrations, oldest first — a place's
        found by unsealing the story's place names."""
        # fmt: off
        if message_id is not None:
            rows = conn.execute("SELECT id FROM illustrations WHERE message_id = ? ORDER BY id", (message_id,)).fetchall()
            return [int(row[0]) for row in rows]
        if character_id is not None:
            rows = conn.execute("SELECT id FROM illustrations WHERE character_id = ? ORDER BY id", (character_id,)).fetchall()
            return [int(row[0]) for row in rows]
        rows = conn.execute(
            "SELECT id, place_name FROM illustrations WHERE story_id = ? AND place_name IS NOT NULL ORDER BY id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [int(i) for i, sealed in rows if self._db.unseal(sealed) == place_name]

    def _deselect(self, conn: Connection, ids: Sequence[int], now: str) -> None:
        """No illustration among `ids` selected."""
        if ids:
            placeholders = ", ".join("?" * len(ids))
            # fmt: off
            conn.execute(
                f"UPDATE illustrations SET selected = 0, updated_at = ? WHERE id IN ({placeholders}) AND selected = 1",
                (now, *ids),
            )
            # fmt: on

    def _select(self, conn: Connection, illustration_id: int, now: str) -> None:
        """The illustration selected; its subject's others already not."""
        # fmt: off
        conn.execute(
            "UPDATE illustrations SET selected = 1, updated_at = ? WHERE id = ? AND selected = 0",
            (now, illustration_id),
        )
        # fmt: on

    def _illustration(self, row: Sequence[Any]) -> Illustration:
        """A row as the reads select it, unsealed."""
        illustration_id, message_id, character_id, place_name, prompt_response, drawing_request = (
            row[:6]
        )
        file, width, height, size, selected, provider, model, updated_at = row[6:]
        return Illustration(
            id=int(illustration_id),
            message_id=message_id,
            character_id=character_id,
            place_name=self._db.unseal_opt(place_name),
            prompt_response=_load(self._db.unseal(prompt_response)),
            drawing_request=_load(self._db.unseal(drawing_request)),
            picture=Attachment(str(file), int(width), int(height), int(size)),
            selected=bool(selected),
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

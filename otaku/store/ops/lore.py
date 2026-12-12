"""The derivative memory: scenes, cast, journals — one ops class per
table.

Everything here is distilled from the source by lore extraction and can
be rebuilt from it. The write disciplines are part of the data model
(see `store.schema`); each edit writer below carries its own
invalidation, so correcting a per-scene record nulls the rollups
composed from it and the next pass rebuilds them.
"""

# Deferred annotations: the ops classes define `list` methods, which
# would otherwise shadow the builtin inside later annotations.
from __future__ import annotations

import builtins
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from otaku.store.database import Database
from otaku.store.schema import Character, Journal, Scene

# A character row's columns, as `CharacterOps._character` reads them,
# and a row's journal count beside them (`idx_journals_rollup` serves it).
_CHARACTER_COLUMNS = "c.id, c.name, c.aliases, c.description, c.profile, c.updated_at, c.provider, c.model, c.card_id"
_JOURNAL_COUNT = (
    "(SELECT COUNT(*) FROM journals j WHERE j.story_id = c.story_id AND j.character_id = c.id)"
)


class SceneOps:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        story_id: int,
        *,
        start_message_id: int,
        end_message_id: int,
        title: str | None = None,
        summary: str | None = None,
        history: str | None = None,
        provider: str | None = None,
        model: str | None = None,
    ) -> int:
        """One INSERT writes the whole scene, and who made it."""
        now = self._db.now()
        with self._db.conn as conn:
            # fmt: off
            cur = conn.execute(
                "INSERT INTO scenes (story_id, start_message_id, end_message_id, title, summary, history, created_at, updated_at, provider, model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (story_id, start_message_id, end_message_id, self._db.seal_opt(title), self._db.seal_opt(summary), self._db.seal_opt(history), now, now, provider, model),
            )
            # fmt: on
        return int(cur.lastrowid or 0)

    def list(self, story_id: int) -> builtins.list[Scene]:
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT id, start_message_id, end_message_id, title, summary, history, updated_at, provider, model FROM scenes WHERE story_id = ? ORDER BY id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [
            Scene(
                id=int(scene_id),
                start_message_id=int(start_message_id),
                end_message_id=int(end_message_id),
                title=self._db.unseal(title),
                summary=self._db.unseal(summary),
                history=self._db.unseal(history),
                updated_at=str(updated_at),
                provider=provider,
                model=model,
            )
            for scene_id, start_message_id, end_message_id, title, summary, history, updated_at, provider, model in rows
        ]

    def update(
        self, scene_id: int, *, title: str | None = None, summary: str | None = None
    ) -> None:
        """The author's correction of a scene. None leaves a field as it is;
        "" clears it. Editing the summary nulls the history rollups at or
        after this scene — they were composed from the old text — and the
        next pass rebuilds them from the corrected record."""
        row = self._db.conn.execute(
            "SELECT story_id FROM scenes WHERE id = ?", (scene_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"no scene {scene_id}")
        story_id = int(row[0])
        now = self._db.now()
        with self._db.conn as conn:
            # fmt: off
            if title is not None:
                conn.execute(
                    "UPDATE scenes SET title = ?, updated_at = ? WHERE id = ?",
                    (self._db.seal_opt(title or None), now, scene_id),
                )
            if summary is not None:
                conn.execute(
                    "UPDATE scenes SET summary = ?, updated_at = ? WHERE id = ?",
                    (self._db.seal_opt(summary or None), now, scene_id),
                )
                conn.execute(
                    "UPDATE scenes SET history = NULL, updated_at = ? WHERE story_id = ? AND id >= ?",
                    (now, story_id, scene_id),
                )
            # fmt: on

    # ---------- getters and setters ----------

    def get_current(self, story_id: int, message_ids: builtins.list[int]) -> builtins.list[Scene]:
        """The scenes of the story's current timeline: those whose end lies
        among `message_ids` (the story's messages as of now). A scene whose
        end was undone away describes a rewound continuation — it is left
        out everywhere. Decrypts every scene; callers needing only
        boundaries want `get_current_ends`."""
        current = set(message_ids)
        return [s for s in self.list(story_id) if s.end_message_id in current]

    def get_current_ends(
        self, story_id: int, message_ids: builtins.list[int]
    ) -> builtins.list[int]:
        """The end message of each current scene, oldest first — the same
        rule as `get_current` with nothing decrypted."""
        current = set(message_ids)
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT end_message_id FROM scenes WHERE story_id = ? ORDER BY id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [int(end_message_id) for (end_message_id,) in rows if end_message_id in current]

    def get_story_so_far(self, story_id: int, message_ids: builtins.list[int]) -> str:
        """The story so far: the newest history rollup among current scenes."""
        for scene in reversed(self.get_current(story_id, message_ids)):
            if scene.history:
                return scene.history
        return ""

    def get_rollups_due(self, story_id: int, message_ids: builtins.list[int]) -> builtins.list[int]:
        """The scenes the next story-so-far rollups belong on: every
        current scene whose history is missing, oldest first — freshly
        closed, invalidated by a summary edit (which nulls the edited
        scene's and every later one's), or lost to a failed pass. All of
        them, so the arc exists on every scene once a pass has caught
        up. Id-only; nothing is decrypted."""
        current = set(message_ids)
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT id, end_message_id, history IS NULL FROM scenes WHERE story_id = ? ORDER BY id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [
            int(scene_id)
            for scene_id, end_message_id, missing in rows
            if end_message_id in current and missing
        ]

    def set_history(self, scene_id: int, history: str) -> None:
        """Attach a freshly composed story-so-far rollup to the scene it was
        generated at."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE scenes SET history = ?, updated_at = ? WHERE id = ?",
                (self._db.seal(history), self._db.now(), scene_id),
            )
            # fmt: on


class CharacterOps:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        story_id: int,
        name: str,
        *,
        aliases: tuple[str, ...] = (),
        description: str | None = None,
        profile: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        card_id: int | None = None,
    ) -> int:
        now = self._db.now()
        sealed_aliases = self._db.seal_opt(json.dumps(list(aliases)) if aliases else None)
        with self._db.conn as conn:
            # fmt: off
            cur = conn.execute(
                "INSERT INTO characters (story_id, name, aliases, description, profile, created_at, updated_at, provider, model, card_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (story_id, self._db.seal(name), sealed_aliases, self._db.seal_opt(description), self._db.seal_opt(profile), now, now, provider, model, card_id),
            )
            # fmt: on
        return int(cur.lastrowid or 0)

    def list(self, story_id: int) -> builtins.list[Character]:
        # fmt: off
        rows = self._db.conn.execute(
            f"SELECT {_CHARACTER_COLUMNS} FROM characters c WHERE c.story_id = ? ORDER BY c.id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [self._character(row) for row in rows]

    def update(
        self,
        character_id: int,
        *,
        aliases: tuple[str, ...] = (),
        description: str | None = None,
        profile: str | None = None,
    ) -> None:
        """Fill in details for a character created bare (a speaker label
        creates the row before the extraction's own entry arrives). Strictly
        additive: aliases merge, an existing description or profile is never
        overwritten."""
        row = self._db.conn.execute(
            "SELECT aliases, description, profile FROM characters WHERE id = ?", (character_id,)
        ).fetchone()
        if row is None:
            return
        merged = list(dict.fromkeys([*self._decode_aliases(row[0]), *aliases]))
        sealed_aliases = self._db.seal_opt(json.dumps(merged) if merged else None)
        kept_description = row[1] if row[1] is not None else self._db.seal_opt(description)
        kept_profile = row[2] if row[2] is not None else self._db.seal_opt(profile)
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE characters SET aliases = ?, description = ?, profile = ?, updated_at = ? WHERE id = ?",
                (sealed_aliases, kept_description, kept_profile, self._db.now(), character_id),
            )
            # fmt: on

    # ---------- getters and setters ----------

    def delete(self, character_id: int) -> None:
        """Remove a cast row, its journals and portraits CASCADING away
        with it — a portrait's file at the next sweep. The
        rows it spoke lose the name with the link: a deleted character
        spoke nothing, and a label kept would bring them back through an
        export and its import."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE messages SET speaker = NULL, speaker_id = NULL WHERE speaker_id = ?",
                (character_id,),
            )
            conn.execute(
                "DELETE FROM characters WHERE id = ?", (character_id,)
            )
            # fmt: on

    def set_description(self, character_id: int, description: str) -> None:
        """The author's correction — unlike `update`, this replaces the
        existing text; "" clears it."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE characters SET description = ?, updated_at = ? WHERE id = ?",
                (self._db.seal_opt(description or None), self._db.now(), character_id),
            )
            # fmt: on

    def set_profile(self, character_id: int, profile: str) -> None:
        """The author's correction of an imported card's profile — replaces
        the text, and the wire follows: the card row composes its block
        from this profile at every request, so the correction reaches the
        next one (and the next import's persona default)."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE characters SET profile = ?, updated_at = ? WHERE id = ?",
                (self._db.seal_opt(profile or None), self._db.now(), character_id),
            )
            # fmt: on

    def set_card_id(
        self, character_id: int, card_id: int | None, *, copies: Sequence[int] = ()
    ) -> None:
        """Link a cast row to a library card, or unlink it with None —
        nothing else on either row changes: the character keeps its own
        copy of whatever it holds — and `copies`, rows in other stories,
        with it in one transaction. One link per card in a story: a
        second raises `sqlite3.IntegrityError` (the unique index)."""
        now = self._db.now()
        with self._db.conn as conn:
            # fmt: off
            conn.executemany(
                "UPDATE characters SET card_id = ?, updated_at = ? WHERE id = ?",
                [(card_id, now, row) for row in (character_id, *copies)],
            )
            # fmt: on

    def get_link_counts(self) -> dict[int, int]:
        """How many story characters each linked card has, by the card's
        id; a card with none is absent."""
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT card_id, COUNT(*) FROM characters WHERE card_id IS NOT NULL GROUP BY card_id",
        ).fetchall()
        # fmt: on
        return {int(card_id): int(count) for card_id, count in rows}

    # ---------- across the stories ----------

    def list_linked(self, card_id: int) -> builtins.list[CastListing]:
        """Every story's character linked to a library card, by story and
        then appearance."""
        # fmt: off
        rows = self._db.conn.execute(
            f"SELECT c.story_id, {_JOURNAL_COUNT}, {_CHARACTER_COLUMNS} FROM characters c WHERE c.card_id = ? ORDER BY c.story_id, c.id",
            (card_id,),
        ).fetchall()
        # fmt: on
        return [CastListing(int(row[0]), self._character(row[2:]), int(row[1])) for row in rows]

    def list_unlinked(self) -> builtins.list[CastListing]:
        """Every story's character no library card claims, by story and then
        appearance."""
        # fmt: off
        rows = self._db.conn.execute(
            f"SELECT c.story_id, {_JOURNAL_COUNT}, {_CHARACTER_COLUMNS} FROM characters c WHERE c.card_id IS NULL ORDER BY c.story_id, c.id",
        ).fetchall()
        # fmt: on
        return [CastListing(int(row[0]), self._character(row[2:]), int(row[1])) for row in rows]

    # ---------- resolution and shaping ----------

    def find(self, story_id: int, name: str) -> Character | None:
        """Resolve a name or alias, case-insensitively — the one owner of
        name resolution."""
        wanted = name.strip().casefold()
        for character in self.list(story_id):
            if character.name.casefold() == wanted:
                return character
            if any(alias.casefold() == wanted for alias in character.aliases):
                return character
        return None

    def merge(self, story_id: int, source_id: int, target_id: int) -> None:
        """Fold a duplicate into the real one: every reference — message
        speakers, journal rows, portraits — moves to the target (its
        selected portrait staying the one selected, where it has one), the source's name and
        aliases join the target's aliases, and the source row is deleted.
        Where both wrote a journal row for the same scene, the target's row
        wins and the source's is dropped. The merged memory is a new
        memory: every history rollup composed before the merge covered
        only one side, so they all reset and the next pass rebuilds from
        the union of entries. The target keeps its library link; an
        unlinked target takes the source's. Merging a character into
        itself is refused — the reference moves and dedup below would
        otherwise delete it."""
        if source_id == target_id:
            raise ValueError("a character cannot be merged into itself")
        # fmt: off
        rows = {
            int(character_id): (name, aliases, card_id)
            for character_id, name, aliases, card_id in self._db.conn.execute(
                "SELECT id, name, aliases, card_id FROM characters WHERE story_id = ? AND id IN (?, ?)",
                (story_id, source_id, target_id),
            )
        }
        # fmt: on
        if source_id not in rows or target_id not in rows:
            raise ValueError("both characters must exist in this story")
        source_name = self._db.unseal(rows[source_id][0])
        merged = list(
            dict.fromkeys(
                [
                    *self._decode_aliases(rows[target_id][1]),
                    source_name,
                    *self._decode_aliases(rows[source_id][1]),
                ]
            )
        )
        now = self._db.now()
        card_id = rows[target_id][2] if rows[target_id][2] is not None else rows[source_id][2]
        with self._db.conn as conn:
            # fmt: off
            # The source lets go of its link first: one link per card in a story.
            conn.execute(
                "UPDATE characters SET card_id = NULL WHERE id = ?",
                (source_id,),
            )
            conn.execute(
                "UPDATE characters SET aliases = ?, card_id = ?, updated_at = ? WHERE id = ?",
                (self._db.seal(json.dumps(merged)), card_id, now, target_id),
            )
            conn.execute(
                "UPDATE messages SET speaker_id = ? WHERE speaker_id = ?",
                (target_id, source_id),
            )
            conn.execute(
                "DELETE FROM journals WHERE character_id = ? AND scene_id IN (SELECT scene_id FROM journals WHERE character_id = ?)",
                (source_id, target_id),
            )
            conn.execute(
                "UPDATE journals SET character_id = ?, updated_at = ? WHERE character_id = ?",
                (target_id, now, source_id),
            )
            conn.execute(
                "UPDATE journals SET history = NULL, updated_at = ? WHERE character_id = ?",
                (now, target_id),
            )
            # The source's portraits become the target's. A character shows
            # one portrait, so where the target already shows one, the
            # source's stops being shown before it moves.
            target_portrait = conn.execute(
                "SELECT id FROM illustrations WHERE character_id = ? AND selected = 1",
                (target_id,),
            ).fetchone()
            if target_portrait is not None:
                conn.execute(
                    "UPDATE illustrations SET selected = 0, updated_at = ? WHERE character_id = ? AND selected = 1",
                    (now, source_id),
                )
            conn.execute(
                "UPDATE illustrations SET character_id = ?, updated_at = ? WHERE character_id = ?",
                (target_id, now, source_id),
            )
            conn.execute(
                "DELETE FROM characters WHERE id = ?",
                (source_id,),
            )
            # fmt: on

    def _character(self, row: Sequence[Any]) -> Character:
        """A row read by `_CHARACTER_COLUMNS`, unsealed."""
        character_id, name, aliases, description, profile, updated_at, provider, model, card_id = (
            row
        )
        return Character(
            id=int(character_id),
            name=self._db.unseal(name),
            aliases=self._decode_aliases(aliases),
            description=self._db.unseal(description),
            profile=self._db.unseal_opt(profile),
            updated_at=str(updated_at),
            provider=provider,
            model=model,
            card_id=card_id,
        )

    def _decode_aliases(self, sealed: bytes | None) -> tuple[str, ...]:
        raw = self._db.unseal(sealed)
        if not raw:
            return ()
        try:
            return tuple(str(alias) for alias in json.loads(raw))
        except (json.JSONDecodeError, TypeError):
            return ()


@dataclass(frozen=True)
class CastListing:
    """A story's character as a list across the stories shows it: the
    story it is in, the character, and how many journal rows it has —
    every one, on any of the story's timelines."""

    story_id: int
    character: Character
    journal_count: int


@dataclass(frozen=True)
class CharacterMemory:
    """A character's memory as of now — an aggregate over their journal
    rows: the latest history rollup, the entries written after it (which it
    does not cover), and their latest state. Together, the whole story as
    they know it, with no gap and no overlap."""

    history: str = ""
    entries: tuple[str, ...] = ()
    state: str = ""


class JournalOps:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        story_id: int,
        scene_id: int,
        character_id: int,
        *,
        entry: str,
        state: str,
        provider: str | None = None,
        model: str | None = None,
    ) -> int:
        """Append one character's record of one scene. `history` starts NULL;
        a rollup completes the row later. One row per (scene, character) —
        a second write for the same pair is a bug and fails loudly."""
        now = self._db.now()
        with self._db.conn as conn:
            # fmt: off
            cur = conn.execute(
                "INSERT INTO journals (story_id, scene_id, character_id, entry, state, created_at, updated_at, provider, model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (story_id, scene_id, character_id, self._db.seal(entry), self._db.seal(state), now, now, provider, model),
            )
            # fmt: on
        return int(cur.lastrowid or 0)

    def list(self, story_id: int) -> builtins.list[Journal]:
        """Every journal row of the story, oldest first."""
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT id, scene_id, character_id, entry, state, history, updated_at, provider, model FROM journals WHERE story_id = ? ORDER BY id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [
            Journal(
                id=int(journal_id),
                scene_id=int(scene_id),
                character_id=int(character_id),
                entry=self._db.unseal(entry),
                state=self._db.unseal(state),
                history=self._db.unseal(history),
                updated_at=str(updated_at),
                provider=provider,
                model=model,
            )
            for journal_id, scene_id, character_id, entry, state, history, updated_at, provider, model in rows
        ]

    # ---------- getters and setters ----------

    def get_current(
        self, story_id: int, message_ids: builtins.list[int]
    ) -> dict[int, CharacterMemory]:
        """Each character's memory as of now, keyed by character id —
        composed only from the current timeline's journal rows: a journal
        whose scene was undone away is left out, exactly as the scene is."""
        scene_ids = self._current_scene_ids(story_id, message_ids)
        if not scene_ids:
            return {}
        marks = ",".join("?" * len(scene_ids))
        # fmt: off
        states = {
            int(character_id): self._db.unseal(state)
            for character_id, state in self._db.conn.execute(
                f"SELECT character_id, state FROM journals WHERE id IN (SELECT MAX(id) FROM journals WHERE story_id = ? AND scene_id IN ({marks}) GROUP BY character_id)",
                (story_id, *scene_ids),
            )
        }
        # fmt: on
        if not states:
            return {}
        # fmt: off
        histories = {
            int(character_id): self._db.unseal(history)
            for character_id, history in self._db.conn.execute(
                f"SELECT character_id, history FROM journals WHERE id IN (SELECT MAX(id) FROM journals WHERE story_id = ? AND scene_id IN ({marks}) AND history IS NOT NULL GROUP BY character_id)",
                (story_id, *scene_ids),
            )
        }
        entries: dict[int, list[str]] = {}
        for character_id, entry in self._db.conn.execute(
            f"SELECT j.character_id, j.entry FROM journals j WHERE {_uncovered(marks)} ORDER BY j.id",
            (story_id, *scene_ids, *scene_ids),
        ):
            entries.setdefault(int(character_id), []).append(self._db.unseal(entry))
        # fmt: on
        return {
            character_id: CharacterMemory(
                history=histories.get(character_id, ""),
                entries=tuple(text for text in entries.get(character_id, ()) if text),
                state=state,
            )
            for character_id, state in states.items()
        }

    def get_rollups_due(
        self, story_id: int, message_ids: builtins.list[int]
    ) -> builtins.list[tuple[int, int]]:
        """(character id, journal row id) pairs the next history rollups
        belong on: each character whose NEWEST current-timeline journal row
        lacks a history — freshly written at a scene close, or invalidated
        by an entry edit. A character absent from the latest scenes has a
        rollup on their newest row already and is not due. Id-only;
        nothing is decrypted."""
        scene_ids = self._current_scene_ids(story_id, message_ids)
        if not scene_ids:
            return []
        marks = ",".join("?" * len(scene_ids))
        # fmt: off
        rows = self._db.conn.execute(
            f"SELECT character_id, id FROM journals WHERE story_id = ? AND history IS NULL AND id IN ("
            f"    SELECT MAX(id) FROM journals WHERE story_id = ? AND scene_id IN ({marks}) GROUP BY character_id) "
            f"ORDER BY character_id",
            (story_id, story_id, *scene_ids),
        ).fetchall()
        # fmt: on
        return [(int(character_id), int(journal_id)) for character_id, journal_id in rows]

    def get_entries(
        self, story_id: int, character_id: int, message_ids: builtins.list[int]
    ) -> builtins.list[str]:
        """Every entry this character wrote on the current timeline,
        oldest first — the whole input to a history rollup."""
        scene_ids = self._current_scene_ids(story_id, message_ids)
        if not scene_ids:
            return []
        marks = ",".join("?" * len(scene_ids))
        # fmt: off
        rows = self._db.conn.execute(
            f"SELECT entry FROM journals WHERE story_id = ? AND character_id = ? AND scene_id IN ({marks}) ORDER BY id",
            (story_id, character_id, *scene_ids),
        ).fetchall()
        # fmt: on
        return [text for (entry,) in rows if (text := self._db.unseal(entry))]

    def set_history(self, journal_id: int, history: str) -> None:
        """Attach a freshly composed rollup to the row it was generated at."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE journals SET history = ?, updated_at = ? WHERE id = ?",
                (self._db.seal(history), self._db.now(), journal_id),
            )
            # fmt: on

    def set_entry(self, journal_id: int, entry: str) -> None:
        """The author's correction of one entry. Entries are rollup inputs,
        so every history composed from the old text — this row's or a later
        one's — is nulled; the next pass rebuilds from the corrected record."""
        row = self._db.conn.execute(
            "SELECT story_id, character_id FROM journals WHERE id = ?", (journal_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"no journal row {journal_id}")
        story_id, character_id = int(row[0]), int(row[1])
        now = self._db.now()
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE journals SET entry = ?, updated_at = ? WHERE id = ?",
                (self._db.seal(entry), now, journal_id),
            )
            conn.execute(
                "UPDATE journals SET history = NULL, updated_at = ? WHERE story_id = ? AND character_id = ? AND id >= ?",
                (now, story_id, character_id, journal_id),
            )
            # fmt: on

    def _current_scene_ids(
        self, story_id: int, message_ids: builtins.list[int]
    ) -> builtins.list[int]:
        """Scene row ids of the current timeline — the scenes' own rule
        (end among the story's messages as of now), id-only, inherited by
        every journal reader so the two tables can never disagree."""
        current = set(message_ids)
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT id, end_message_id FROM scenes WHERE story_id = ? ORDER BY id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [int(scene_id) for scene_id, end_message_id in rows if end_message_id in current]


def _uncovered(marks: str) -> str:
    """The journal rows a character's current history rollup does not
    cover yet, within the current scenes (`marks` — their IN-list). One
    predicate shared by every reader, so they can never disagree about
    where the uncovered entries begin. Parameters: story id, then the
    scene ids twice (the row's own filter, the rollup subquery's)."""
    return (
        f"j.story_id = ? AND j.scene_id IN ({marks}) AND j.id > COALESCE((SELECT MAX(h.id) FROM journals h "
        f"WHERE h.story_id = j.story_id AND h.character_id = j.character_id "
        f"AND h.scene_id IN ({marks}) AND h.history IS NOT NULL), 0)"
    )

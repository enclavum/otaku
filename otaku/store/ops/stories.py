"""The source aggregate: stories and their message trees.

Message rows form a sibling tree via `parent_id`; the story's `head_id`
is the current position, and its messages — root to head — are what the
app sees. The API is explicit operations: `append` adds at the head,
undo is `set_head` (abandoned turns stay in the tree as siblings),
regenerate is a `set_head` + `append` that diverges into a sibling.

`fork` deep-copies a story through the cut — messages, surviving scenes,
their journals, and the cast, ids remapped, each character's library link
kept — so every story is fully self-contained. A picture is the one
thing not copied: the message names it and the files folder holds it
once (`store.pictures.Attachment`), so a fork shares it by reference, and
`Store.sweep_files` clears the folder after a delete.
"""

# Deferred annotations: the ops classes define `list` methods, which
# would otherwise shadow the builtin inside later annotations.
from __future__ import annotations

import builtins
import re
from collections.abc import Container, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from otaku.store.database import Database
from otaku.store.pictures import Attachment
from otaku.store.schema import Message, Story
from otaku.store.story import StoryMode, StorySettingDB

# The numbered suffix a fork's title carries — every one it has collected,
# so numbering works off the stem and the suffixes can never pile up
# ("The River - 3 - 3 - 2"). The group captures the last repetition, which
# is the number the title actually reads as.
_NUMBER_SUFFIX = re.compile(r"(?: - (\d+))+$")
# A message's word count, the rule schema step 14 counted the rows of its
# day by (`migrations.v14`, a frozen copy), so the two read alike.
# Chinese and Japanese leave no spaces between words, so each character
# there counts as one, as word processors count them: kana and the CJK
# ideographs. Korean spaces its words and is counted as they stand. A
# word is a run between spaces holding a letter or a digit, so a lone
# dash or asterisk counts as none.
_CHARACTER_WORDS = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f]"
)
_WORD_CHARACTER = re.compile(r"[^\W_]")


@dataclass(frozen=True)
class StoryListing:
    """One row of the story browser."""

    id: int
    title: str
    story_so_far: str  # the newest history rollup among current scenes
    first_user: str  # the first line played on the current chain: no card's or chapter's row
    model: str  # "provider/model" behind the newest reply
    updated_at: datetime
    message_count: int  # length of the current chain, not the tree
    word_count: int  # the current chain's words, as far as they are counted

    @property
    def label(self) -> str:
        """The row's display name — THE fallback rule, in its one home:
        title, else the newest story-so-far rollup, else the first line
        played; "" when nothing exists to name. `api.stories.get_story`
        reads it off `get_listing` for one story."""
        return self.title or self.story_so_far or self.first_user


class StaleHeadError(Exception):
    """A head move that named the head it expected, and found another:
    nothing was written, and `head` is where the head stands."""

    def __init__(self, head: int | None) -> None:
        super().__init__(f"the head moved to {head}")
        self.head = head


class StoryOps:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, title: str | None = None) -> int:
        """A new story. A title already taken is NUMBERED, the way a fork
        numbers its copy: a title is how a reader finds a story again,
        and two rows with one name are two rows nobody can tell apart —
        whether they came from the same document imported twice or from
        the same name typed twice."""
        if title:
            title = self._unique_title(title)
        now = self._db.now()
        with self._db.conn as conn:
            # fmt: off
            cur = conn.execute(
                "INSERT INTO stories (title, created_at, updated_at) VALUES (?, ?, ?)",
                (self._db.seal_opt(title), now, now),
            )
            # fmt: on
        return int(cur.lastrowid or 0)

    def get(self, story_id: int) -> Story | None:
        # fmt: off
        row = self._db.conn.execute(
            "SELECT id, title, system, head_id, forked_from_id, settings, forked_from_message_id FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()
        # fmt: on
        if row is None:
            return None
        return Story(
            id=int(row[0]),
            title=self._db.unseal(row[1]),
            system=self._db.unseal(row[2]),
            head_id=row[3],
            forked_from_id=row[4],
            forked_from_message_id=row[6],
            settings=StorySettingDB.from_json(self._db.unseal(row[5])),
        )

    def list(self) -> builtins.list[StoryListing]:
        """Every story, most recently played first. One flat read of the
        message trees serves every chain walk; per story, only the label
        fields decrypt — one rollup, one first message, the title."""
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT id, title, updated_at, head_id FROM stories",
        ).fetchall()
        # fmt: on
        listings = self._get_listings(rows)
        # Ties (same second) break toward the newer story, so the order is
        # deterministic however fast the stories were touched.
        return sorted(listings, key=lambda item: (item.updated_at, item.id), reverse=True)

    def set_title(self, story_id: int, title: str) -> None:
        """Deliberately does not bump updated_at: titling is metadata and
        must not reorder the story list."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE stories SET title = ? WHERE id = ?",
                (self._db.seal(title), story_id),
            )
            # fmt: on

    def delete(self, story_id: int) -> None:
        """The one destructive act, and it is the user's: drop a story and
        everything it owns — its pictures stay in the folder until
        `Store.sweep_files`. The story row references its own head
        message, so FK checks defer to commit."""
        self._db.conn.execute("PRAGMA defer_foreign_keys = ON")
        with self._db.conn as conn:
            conn.execute("DELETE FROM stories WHERE id = ?", (story_id,))

    # ---------- getters and setters ----------

    def exists(self, story_id: int) -> bool:
        row = self._db.conn.execute("SELECT 1 FROM stories WHERE id = ?", (story_id,)).fetchone()
        return row is not None

    def get_listing(self, story_id: int) -> StoryListing | None:
        """One story's row of the browser, by `list`'s own reading."""
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT id, title, updated_at, head_id FROM stories WHERE id = ?",
            (story_id,),
        ).fetchall()
        # fmt: on
        listings = self._get_listings(rows)
        return listings[0] if listings else None

    def get_system(self, story_id: int) -> str:
        row = self._db.conn.execute(
            "SELECT system FROM stories WHERE id = ?", (story_id,)
        ).fetchone()
        return self._db.unseal(row[0]) if row else ""

    def set_system(self, story_id: int, text: str) -> None:
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE stories SET system = ? WHERE id = ?",
                (self._db.seal(text), story_id),
            )
            # fmt: on

    def get_settings(self, story_id: int) -> tuple[StorySettingDB, ...]:
        """Every setting the story has stored, as the column records them
        (`store.story.StorySettingDB`); none for a story that stored none. Which
        settings there ARE, and their defaults, is the caller's business."""
        row = self._db.conn.execute(
            "SELECT settings FROM stories WHERE id = ?", (story_id,)
        ).fetchone()
        return StorySettingDB.from_json(self._db.unseal(row[0]) if row else "")

    def set_setting(self, story_id: int, setting_db: StorySettingDB) -> None:
        """Store one setting, merged into what the story holds: every key
        this build does not know is kept. Deliberately does not bump
        updated_at, as a title does not: a switch flipped must not reorder
        the story list."""
        with self._db.conn as conn:
            # fmt: off
            row = conn.execute(
                "SELECT settings FROM stories WHERE id = ?",
                (story_id,),
            ).fetchone()
            text = StorySettingDB.to_json([setting_db], self._db.unseal(row[0]) if row else "")
            conn.execute(
                "UPDATE stories SET settings = ? WHERE id = ?",
                (self._db.seal(text), story_id),
            )
            # fmt: on

    def get_head(self, story_id: int) -> int | None:
        row = self._db.conn.execute(
            "SELECT head_id FROM stories WHERE id = ?", (story_id,)
        ).fetchone()
        return row[0] if row else None

    def set_head(self, story_id: int, message_id: int | None, *, expected_head: int | None) -> None:
        """Undo's primitive: point the story at an earlier message (or None
        for an empty story), moved from `expected_head` in the same
        statement — StaleHeadError where the head stands elsewhere. The
        turns after it stay in the tree as siblings — nothing is deleted."""
        with self._db.conn as conn:
            # fmt: off
            moved = conn.execute(
                "UPDATE stories SET head_id = ?, updated_at = ? WHERE id = ? AND head_id IS ?",
                (message_id, self._db.now(), story_id, expected_head),
            )
            # fmt: on
            if moved.rowcount != 1:
                raise StaleHeadError(self.get_head(story_id))

    # ---------- the message tree ----------

    def append(self, story_id: int, message: Message, *, after: int | None) -> int:
        """Add one turn after `after` — the head the caller read, None for
        an empty story — and advance the head to it, moved from there in
        the same statement: a head another writer moved meanwhile is a
        StaleHeadError, and nothing is written. `message.id` is ignored;
        the assigned id is returned."""
        now = self._db.now()
        with self._db.conn as conn:
            parent = after
            # fmt: off
            cur = conn.execute(
                "INSERT INTO messages (story_id, parent_id, role, kind, speaker_id, speaker, body, template, provider, model, created_at, updated_at, attachments, mode, pinned, word_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (story_id, parent, message.role, message.kind, message.speaker_id, self._db.seal_opt(message.speaker), self._db.seal(message.body), self._db.seal_opt(message.template), message.provider, message.model, now, now, Attachment.to_json(message.attachments), message.mode.value, int(message.pinned), _count_words(message.body, message.kind)),
            )
            message_id = int(cur.lastrowid or 0)
            moved = conn.execute(
                "UPDATE stories SET head_id = ?, updated_at = ? WHERE id = ? AND head_id IS ?",
                (message_id, now, story_id, parent),
            )
            # fmt: on
            if moved.rowcount != 1:
                raise StaleHeadError(self.get_head(story_id))
        return message_id

    def get_messages(self, story_id: int) -> builtins.list[Message]:
        """The story as the app sees it: its messages, decrypted,
        root → head."""
        head = self.get_head(story_id)
        if head is None:
            return []
        # fmt: off
        rows = self._db.conn.execute(
            "WITH RECURSIVE chain(id, parent_id, depth) AS ("
            "    SELECT id, parent_id, 0 FROM messages WHERE id = ?"
            "    UNION ALL"
            "    SELECT m.id, m.parent_id, chain.depth + 1 FROM messages m JOIN chain ON m.id = chain.parent_id) "
            "SELECT m.id, m.role, m.kind, m.speaker_id, m.speaker, m.body, m.template, m.provider, m.model, m.attachments, m.mode, m.pinned "
            "FROM chain JOIN messages m ON m.id = chain.id ORDER BY chain.depth DESC",
            (head,),
        ).fetchall()
        # fmt: on
        messages = []
        chapter = 0
        for row in rows:
            chapter += row[2] == "chapter"
            messages.append(_read_message(self._db, row, chapter=chapter))
        return messages

    def get_discarded(self, story_id: int) -> builtins.list[tuple[int | None, Message]]:
        """Every message of the story off its current chain — what an undo,
        a regenerate or a head move left — each with its parent, decrypted,
        oldest first: by `created_at`, the order they are listed in alone,
        then by id."""
        # fmt: off
        rows = self._db.conn.execute(
            "WITH RECURSIVE chain(id, parent_id) AS ("
            "    SELECT id, parent_id FROM messages WHERE id = (SELECT head_id FROM stories WHERE id = ?)"
            "    UNION ALL"
            "    SELECT m.id, m.parent_id FROM messages m JOIN chain ON m.id = chain.parent_id) "
            "SELECT id, role, kind, speaker_id, speaker, body, template, provider, model, attachments, mode, pinned, parent_id FROM messages "
            "WHERE story_id = ? AND id NOT IN (SELECT id FROM chain) ORDER BY created_at, id",
            (story_id, story_id),
        ).fetchall()
        # fmt: on
        return [(row[12], _read_message(self._db, row[:12])) for row in rows]

    def get_messages_ids(self, story_id: int) -> builtins.list[int]:
        """Ids of the story's messages, root → head. Id-only — nothing is
        decrypted, so callers that need boundaries pay nothing."""
        return self._get_chain_ids(self.get_head(story_id))

    def get_texts(self) -> dict[int, str]:
        """Each story's full current-chain text, lowercased — the browser's
        content-filter index, built lazily on the first search keystroke
        (it decrypts every story)."""
        ids = [int(row[0]) for row in self._db.conn.execute("SELECT id FROM stories")]
        return {
            story_id: " ".join(m.body for m in self.get_messages(story_id)).lower()
            for story_id in ids
        }

    def fork(
        self,
        story_id: int,
        *,
        from_message_id: int | None = None,
        title: str | None = None,
    ) -> int:
        """A new story branched off at `from_message_id` (default: the head).
        A branch keeps its origin's premise and settings.
        An explicit `title` is used verbatim; otherwise the source's title
        gains a number ("<title> - N") — one that already carries a number
        is renumbered, never suffixed again — and an untitled source forks
        untitled. Deep copy through the cut: the message chain, the cast,
        the states at its messages and their illustrations, the story's
        portraits and places, every scene of that chain, and their
        journals — a branch is the story so far, memory included; a
        picture's file is shared by name. Extraction's settle margin has no
        business here: it exists because /undo and /regen can rewind the
        newest turns, and these scenes already cleared it in the source.
        A scene the copy later undoes past simply stops being current,
        exactly as in the story it came from. The story and the message it
        was cut at are recorded on the copy. Returns the new story id."""
        source = self.get(story_id)
        if source is None:
            raise ValueError(f"no story {story_id}")
        if from_message_id is not None:
            # fmt: off
            owner = self._db.conn.execute(
                "SELECT story_id FROM messages WHERE id = ?",
                (from_message_id,),
            ).fetchone()
            # fmt: on
            if owner is None or int(owner[0]) != story_id:
                raise ValueError(f"message {from_message_id} is not in story {story_id}")
        cut = from_message_id if from_message_id is not None else source.head_id
        chain = self._get_chain_ids(cut)
        copied = set(chain)
        if title is None:
            title = self._unique_title(source.title) if source.title else None
        now = self._db.now()

        with self._db.conn as conn:
            # fmt: off
            cur = conn.execute(
                "INSERT INTO stories (forked_from_id, forked_from_message_id, title, system, settings, created_at, updated_at) VALUES (?, ?, ?, ?, (SELECT settings FROM stories WHERE id = ?), ?, ?)",
                (story_id, cut, self._db.seal_opt(title or None), self._db.seal_opt(source.system or None), story_id, now, now),
            )
            new_story = int(cur.lastrowid or 0)

            character_map: dict[int, int] = {}
            rows = conn.execute(
                "SELECT id, name, aliases, description, profile, created_at, provider, model, card_id FROM characters WHERE story_id = ?",
                (story_id,),
            ).fetchall()
            for character_id, name, aliases, description, profile, created_at, provider, model, card_id in rows:
                cur = conn.execute(
                    "INSERT INTO characters (story_id, name, aliases, description, profile, created_at, updated_at, provider, model, card_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (new_story, name, aliases, description, profile, created_at, now, provider, model, card_id),
                )
                character_map[int(character_id)] = int(cur.lastrowid or 0)

            message_map: dict[int, int] = {}
            for message_id in chain:
                row = conn.execute(
                    "SELECT parent_id, role, kind, speaker_id, speaker, body, template, provider, model, created_at, attachments, mode, pinned, word_count FROM messages WHERE id = ?",
                    (message_id,),
                ).fetchone()
                parent_id, role, kind, speaker_id, speaker = row[:5]
                body, template, provider, model, created_at, attachments, mode, pinned, word_count = row[5:]
                cur = conn.execute(
                    "INSERT INTO messages (story_id, parent_id, role, kind, speaker_id, speaker, body, template, provider, model, created_at, updated_at, attachments, mode, pinned, word_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (new_story, message_map.get(parent_id), role, kind, character_map.get(speaker_id), speaker, body, template, provider, model, created_at, now, attachments, mode, pinned, word_count),
                )
                message_map[int(message_id)] = int(cur.lastrowid or 0)

            rows = conn.execute(
                'SELECT message_id, "update", record, overrides, provider, model, created_at FROM states WHERE story_id = ? ORDER BY id',
                (story_id,),
            ).fetchall()
            for message_id, update, record, overrides, provider, model, created_at in rows:
                if message_id not in copied:
                    continue
                conn.execute(
                    'INSERT INTO states (story_id, message_id, "update", record, overrides, provider, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (new_story, message_map[message_id], update, record, overrides, provider, model, created_at, now),
                )

            rows = conn.execute(
                "SELECT message_id, character_id, place_name, prompt_response, drawing_request, file, width, height, size, selected, provider, model, created_at FROM illustrations WHERE story_id = ? ORDER BY id",
                (story_id,),
            ).fetchall()
            for message_id, character_id, place_name, prompt_response, drawing_request, file, width, height, size, selected, provider, model, created_at in rows:
                if message_id is not None and message_id not in copied:
                    continue
                conn.execute(
                    "INSERT INTO illustrations (story_id, message_id, character_id, place_name, prompt_response, drawing_request, file, width, height, size, selected, provider, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (new_story, message_map.get(message_id), character_map.get(character_id), place_name, prompt_response, drawing_request, file, width, height, size, selected, provider, model, created_at, now),
                )

            scene_map: dict[int, int] = {}
            rows = conn.execute(
                "SELECT id, start_message_id, end_message_id, title, summary, history, created_at, provider, model FROM scenes WHERE story_id = ? ORDER BY id",
                (story_id,),
            ).fetchall()
            for scene_id, start_message_id, end_message_id, scene_title, summary, history, created_at, provider, model in rows:
                if start_message_id not in copied or end_message_id not in copied:
                    continue
                cur = conn.execute(
                    "INSERT INTO scenes (story_id, start_message_id, end_message_id, title, summary, history, created_at, updated_at, provider, model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (new_story, message_map[start_message_id], message_map[end_message_id], scene_title, summary, history, created_at, now, provider, model),
                )
                scene_map[int(scene_id)] = int(cur.lastrowid or 0)

            rows = conn.execute(
                "SELECT scene_id, character_id, entry, state, history, created_at, provider, model FROM journals WHERE story_id = ? ORDER BY id",
                (story_id,),
            ).fetchall()
            for scene_id, character_id, entry, state, history, created_at, provider, model in rows:
                if scene_id not in scene_map:
                    continue
                conn.execute(
                    "INSERT INTO journals (story_id, scene_id, character_id, entry, state, history, created_at, updated_at, provider, model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (new_story, scene_map[scene_id], character_map[character_id], entry, state, history, created_at, now, provider, model),
                )

            new_head = message_map.get(cut) if cut is not None else None
            conn.execute(
                "UPDATE stories SET head_id = ? WHERE id = ?",
                (new_head, new_story),
            )
            # fmt: on
        return new_story

    def get_family(self, story_id: int) -> builtins.list[int]:
        """Every other story a chain of forks joins this one to — the one
        it was forked from, its forks, theirs, and their siblings — by id.
        A deleted story still joins the forks made from it; the one it
        was forked from it no longer can, its row gone."""
        # fmt: off
        rows = self._db.conn.execute("SELECT id, forked_from_id FROM stories").fetchall()
        # fmt: on
        joined: dict[int, set[int]] = {}
        for member_id, forked_from_id in rows:
            if forked_from_id is not None:
                joined.setdefault(int(member_id), set()).add(int(forked_from_id))
                joined.setdefault(int(forked_from_id), set()).add(int(member_id))
        seen, waiting = {story_id}, [story_id]
        while waiting:
            for other in joined.get(waiting.pop(), set()) - seen:
                seen.add(other)
                waiting.append(other)
        stored = {int(member_id) for member_id, _ in rows}
        return sorted((seen & stored) - {story_id})

    # ---------- internals ----------

    def _unique_title(self, base: str) -> str:
        """`base` itself when no story has it, and the next fork number
        off it when one does — ONE numbering rule for every way a story
        is made, so a copy, a re-import and a second story of the same
        name are all named the same way. A fork always lands in the
        second case: its source is in the database holding that title.

        Titles only — the full listing would decrypt every story's
        labels just to number one of them."""
        # fmt: off
        rows = self._db.conn.execute("SELECT title FROM stories").fetchall()
        # fmt: on
        taken = {self._db.unseal(title) for (title,) in rows}
        return base if base not in taken else (unique_title(base, taken) or base)

    def _get_listings(self, rows: builtins.list[Any]) -> builtins.list[StoryListing]:
        """The browser rows of these stories (id, title, updated_at,
        head_id), in the order given."""
        tree = self._get_tree_rows([int(r[0]) for r in rows if r[3] is not None])
        chains: dict[int, set[int]] = {}
        lengths: dict[int, int] = {}
        words: dict[int, int] = {}
        first_user_ids: dict[int, int] = {}
        models: dict[int, str] = {}
        for story_row in rows:
            story_id = int(story_row[0])
            chain = chains[story_id] = set()
            words[story_id] = 0
            node = story_row[3]
            while node is not None and node in tree:  # head → root; finite via the parent CHECK
                chain.add(node)
                parent, role, kind, provider, model, word_count = tree[node]
                words[story_id] += word_count or 0  # uncounted: an encrypted row from before v14
                # a card's line, a chapter's heading and a /draw line are no
                # line played
                if role == "user" and kind not in ("card", "chapter", "draw"):
                    first_user_ids[story_id] = node  # last user seen = root-most
                if role == "assistant" and model and story_id not in models:
                    models[story_id] = f"{provider}/{model}" if provider else model
                node = parent
            lengths[story_id] = len(chain)

        first_users = self._get_bodies(first_user_ids)
        so_far = self._get_stories_so_far(chains)
        return [
            StoryListing(
                id=int(story_id),
                title=self._db.unseal(title),
                story_so_far=so_far.get(int(story_id), ""),
                first_user=first_users.get(int(story_id), ""),
                model=models.get(int(story_id), ""),
                updated_at=datetime.fromisoformat(updated_at),
                message_count=lengths[int(story_id)],
                word_count=words[int(story_id)],
            )
            for story_id, title, updated_at, _head in rows
        ]

    def _get_chain_ids(self, head_id: int | None) -> builtins.list[int]:
        """Walk the parent chain from a head; ids come back root → head."""
        if head_id is None:
            return []
        # fmt: off
        rows = self._db.conn.execute(
            "WITH RECURSIVE chain(id, parent_id, depth) AS ("
            "    SELECT id, parent_id, 0 FROM messages WHERE id = ?"
            "    UNION ALL"
            "    SELECT m.id, m.parent_id, chain.depth + 1 FROM messages m JOIN chain ON m.id = chain.parent_id) "
            "SELECT id FROM chain ORDER BY depth DESC",
            (head_id,),
        ).fetchall()
        # fmt: on
        return [int(row[0]) for row in rows]

    def _get_tree_rows(
        self, story_ids: builtins.list[int]
    ) -> dict[int, tuple[int | None, str, str, str | None, str | None, int | None]]:
        """id → (parent_id, role, kind, provider, model, word_count) for every
        message of these stories — the flat, nothing-decrypted read behind
        the chain walks."""
        if not story_ids:
            return {}
        placeholders = ",".join("?" * len(story_ids))
        # fmt: off
        rows = self._db.conn.execute(
            f"SELECT id, parent_id, role, kind, provider, model, word_count FROM messages WHERE story_id IN ({placeholders})",
            tuple(story_ids),
        ).fetchall()
        # fmt: on
        return {
            int(message_id): (parent_id, str(role), str(kind), provider, model, word_count)
            for message_id, parent_id, role, kind, provider, model, word_count in rows
        }

    def _get_bodies(self, wanted: dict[int, int]) -> dict[int, str]:
        """story id → decrypted body, for one chosen message per story."""
        if not wanted:
            return {}
        by_message = {message_id: story_id for story_id, message_id in wanted.items()}
        placeholders = ",".join("?" * len(by_message))
        # fmt: off
        rows = self._db.conn.execute(
            f"SELECT id, body FROM messages WHERE id IN ({placeholders})",
            tuple(by_message),
        ).fetchall()
        # fmt: on
        return {by_message[int(message_id)]: self._db.unseal(body) for message_id, body in rows}

    def _get_stories_so_far(self, chains: dict[int, set[int]]) -> dict[int, str]:
        """story id → its newest story-so-far rollup among current scenes
        (the `get_story_so_far` rule, across all stories, decrypting one
        per story)."""
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT story_id, end_message_id, history FROM scenes WHERE history IS NOT NULL ORDER BY id",
        ).fetchall()
        # fmt: on
        newest: dict[int, bytes] = {}
        for story_id, end_message_id, history in rows:  # id order — the last write wins
            if end_message_id in chains.get(int(story_id), ()):
                newest[int(story_id)] = history
        return {story_id: self._db.unseal(sealed) for story_id, sealed in newest.items()}


class MessagesOps:
    """Operations on individual messages, independent of any story's head."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def get(self, message_id: int) -> Message | None:
        """One message, decrypted — None for an id the tree does not hold."""
        # fmt: off
        row = self._db.conn.execute(
            "SELECT id, role, kind, speaker_id, speaker, body, template, provider, model, attachments, mode, pinned FROM messages WHERE id = ?",
            (message_id,),
        ).fetchone()
        # fmt: on
        return None if row is None else _read_message(self._db, row)

    def list(self, message_ids: Sequence[int]) -> builtins.list[Message]:
        """These messages, decrypted, in the order given — those the tree
        holds."""
        if not message_ids:
            return []
        placeholders = ",".join("?" * len(message_ids))
        # fmt: off
        rows = self._db.conn.execute(
            f"SELECT id, role, kind, speaker_id, speaker, body, template, provider, model, attachments, mode, pinned FROM messages WHERE id IN ({placeholders})",
            tuple(message_ids),
        ).fetchall()
        # fmt: on
        found = {int(row[0]): _read_message(self._db, row) for row in rows}
        return [found[mid] for mid in message_ids if mid in found]

    def update(self, message_id: int, body: str) -> None:
        """The author's correction of one message's text — the one deliberate
        rewrite of source prose, recounted. Derivatives built from the old
        text stay; they are corrected in the lore browser."""
        message = self.get(message_id)
        if message is None:
            return
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE messages SET body = ?, updated_at = ?, word_count = ? WHERE id = ?",
                (self._db.seal(body), self._db.now(), _count_words(body, message.kind), message_id),
            )
            # fmt: on

    def set_pinned(self, message_id: int, pinned: bool) -> None:
        """Pin a message, or unpin it: a pinned one is sent whole even
        where its scene is summarized."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE messages SET pinned = ?, updated_at = ? WHERE id = ?",
                (int(pinned), self._db.now(), message_id),
            )
            # fmt: on

    def set_speaker(self, message_id: int, character_id: int | None, name: str) -> None:
        """Attribute a line to a cast member. Fill-only: an existing
        attribution is never overwritten — the extraction labels lines, it
        does not override facts."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE messages SET speaker_id = ?, speaker = ?, updated_at = ? WHERE id = ? AND speaker IS NULL",
                (character_id, self._db.seal(name), self._db.now(), message_id),
            )
            # fmt: on

    def get_file_names(self) -> set[str]:
        """Every file name some message carries, on any branch of any
        story — abandoned siblings count: undo and regen delete nothing,
        and their turns stay reachable."""
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT DISTINCT json_extract(a.value, '$.file') FROM messages m, json_each(m.attachments) a WHERE m.attachments IS NOT NULL",
        ).fetchall()
        # fmt: on
        return {str(row[0]) for row in rows if row[0] is not None}

    def get_card_rows(
        self, story_id: int
    ) -> builtins.list[tuple[int, int | None, tuple[Attachment, ...]]]:
        """Each of a story's card rows, on any branch (callers intersect
        with the chain): its id, the character it brought in, and the
        pictures it carries. Plain columns — nothing is decrypted."""
        # fmt: off
        rows = self._db.conn.execute(
            "SELECT id, speaker_id, attachments FROM messages WHERE story_id = ? AND kind = 'card' ORDER BY id",
            (story_id,),
        ).fetchall()
        # fmt: on
        return [
            (
                int(message_id),
                int(speaker_id) if speaker_id is not None else None,
                Attachment.from_json(attachments),
            )
            for message_id, speaker_id, attachments in rows
        ]

    def set_attachments(self, message_id: int, attachments: Sequence[Attachment]) -> None:
        """The pictures on one message, replaced — the rows that name
        files already in the folder (`store.files`); the column is plain,
        as the rows carry none of the reader's words."""
        with self._db.conn as conn:
            # fmt: off
            conn.execute(
                "UPDATE messages SET attachments = ?, updated_at = ? WHERE id = ?",
                (Attachment.to_json(attachments), self._db.now(), message_id),
            )
            # fmt: on

    def get_chapter(self, message_id: int) -> int | None:
        """The chapter a message stands in, counted along its chain — 0
        before the first — or None for an id the tree does not hold:
        the walk to the root, nothing decrypted."""
        # fmt: off
        row = self._db.conn.execute(
            "WITH RECURSIVE chain(id, parent_id, kind) AS ("
            "    SELECT id, parent_id, kind FROM messages WHERE id = ?"
            "    UNION ALL"
            "    SELECT m.id, m.parent_id, m.kind FROM messages m JOIN chain ON m.id = chain.parent_id) "
            "SELECT COUNT(*), SUM(kind = 'chapter') FROM chain",
            (message_id,),
        ).fetchone()
        # fmt: on
        return int(row[1]) if row[0] else None

    def get_story_id(self, message_id: int) -> int | None:
        """The story a message is one of — None for an id the tree does not
        hold."""
        row = self._db.conn.execute(
            "SELECT story_id FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        return int(row[0]) if row else None

    def get_parent(self, message_id: int) -> int | None:
        """One message's parent in the tree. No feature reads this — it is
        the door the SUITE observes the sibling promise through ("nothing
        is deleted; undone turns stay in the tree"), which no other
        public surface can show."""
        row = self._db.conn.execute(
            "SELECT parent_id FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        return row[0] if row else None


def unique_title(base: str, taken: Container[str]) -> str | None:
    """The numbering RULE, over a set of titles the caller supplies: the
    first name not in `taken` of the form "<stem> - N", counting up FROM
    `base`'s own number. A module function because it is pure and the
    unit suite covers it here; the method of the same name reads the
    database and calls this.

    A numbered title is renumbered off its stem — never suffixed again
    ("The River - 3" forks to "- 4", never "- 3 - 2") and never below
    itself ("The River - 5" forks to "- 6" even while "- 4" stands free).
    An unnumbered title starts at 2, only a trailing " - <digits>" counts
    as numbering ("Chapter 7" forks to "Chapter 7 - 2"), and an untitled
    source forks untitled: "" in, None out.
    """
    if not base:
        return None
    numbered = _NUMBER_SUFFIX.search(base)
    stem = base[: numbered.start()] if numbered else base
    n = int(numbered.group(1)) + 1 if numbered else 2
    if not stem:  # a title that is nothing but a number keeps itself
        stem, n = base, 2
    while f"{stem} - {n}" in taken:
        n += 1
    return f"{stem} - {n}"


def _count_words(text: str, kind: str) -> int:
    """The words of a body as stored — each Chinese or Japanese character,
    then every run between spaces that holds a letter or a digit — and
    none in a tool's result or a /draw line."""
    if kind in ("tool", "draw"):
        return 0
    characters = len(_CHARACTER_WORDS.findall(text))
    rest = _CHARACTER_WORDS.sub(" ", text)
    return characters + sum(1 for run in rest.split() if _WORD_CHARACTER.search(run))


def _read_message(db: Database, row: Sequence[Any], *, chapter: int | None = None) -> Message:
    """One message row as the message reads select it — id, role, kind,
    speaker_id, speaker, body, template, provider, model, attachments,
    mode, pinned — decrypted, with the chapter it stands in where the read
    counted one along its chain."""
    message_id, role, kind, speaker_id, speaker, body = row[:6]
    template, provider, model, attachments, mode, pinned = row[6:]
    return Message(
        id=int(message_id),
        role=str(role),
        kind=str(kind),
        speaker_id=speaker_id,
        speaker=db.unseal_opt(speaker),
        body=db.unseal(body),
        template=db.unseal_opt(template),
        provider=provider,
        model=model,
        attachments=Attachment.from_json(attachments),
        mode=StoryMode.from_value(mode),
        pinned=bool(pinned),
        chapter=chapter,
    )

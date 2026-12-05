"""Schema step 17: what a version-16 database becomes.

One table arrives, `illustrations`: a story's illustrations, each of
one subject — a message, a character's portrait or a place — what the
prompt job returned for it, what was sent to the engine and the picture,
the one selected what its subject shows; read by its story, with an
index, and one selected per message and per character, each held by an
index. And a message may be of one kind more, `draw`: a `/draw` line,
which no model reads — the `messages` table's DDL rewritten in place, as
step 14 rewrote it, every row already admitted by the wider check. No
row is made or changed: a story played before has no picture until one
is drawn.
"""

import re
import sqlite3

# New in V17, as schema.py spells them: `sqlite_master` keeps a statement
# as written, and a migrated database must equal a fresh one.
_V17_ILLUSTRATIONS = """CREATE TABLE illustrations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    story_id        INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    message_id      INTEGER,                -- the message it pictures, or
    character_id    INTEGER,                -- the character it portrays, or
    place_name      BLOB,                   -- the place it shows, sealed
    prompt_response BLOB NOT NULL,          -- what the prompt job returned for it, as JSON, sealed
    drawing_request BLOB NOT NULL,          -- what was sent to the engine, its pictures by file name, as JSON, sealed
    file            TEXT NOT NULL,          -- the picture's name in the files folder
    width           INTEGER NOT NULL,
    height          INTEGER NOT NULL,
    size            INTEGER NOT NULL,
    selected        BOOLEAN NOT NULL DEFAULT 0 CHECK (selected IN (0,1)),  -- the one selected from its peers
    provider        TEXT,                   -- the engine that drew it
    model           TEXT,                   -- the workflow, or the engine's model
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    CHECK ((message_id IS NOT NULL) + (character_id IS NOT NULL) + (place_name IS NOT NULL) = 1),
    FOREIGN KEY (story_id, message_id)   REFERENCES messages(story_id, id)   ON DELETE CASCADE,
    FOREIGN KEY (story_id, character_id) REFERENCES characters(story_id, id) ON DELETE CASCADE
)"""

# The messages table as version 16 shipped it, and as this step leaves it:
# one kind more, `draw`.
_V16_MESSAGES = """CREATE TABLE messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    story_id    INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    parent_id   INTEGER,
    role        TEXT NOT NULL CHECK (role IN ('user','assistant','tool')),
    kind        TEXT NOT NULL DEFAULT 'dialogue' CHECK (kind IN ('dialogue','narration','ooc','card','tool','chapter')),
    speaker_id  INTEGER REFERENCES characters(id) ON DELETE SET NULL,  -- extracted automatically
    speaker     BLOB,                    -- extracted automatically; name-at-the-time snapshot
    body        BLOB NOT NULL,           -- exactly what was typed/generated
    template    BLOB,                    -- the template the turn was played with, filled at wire time
    provider    TEXT,                    -- who generated it: an engine, 'card', or a tool's name
    model       TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    attachments TEXT,                    -- the turn's pictures as a JSON list, see Attachment; NULL when none
    mode        TEXT NOT NULL DEFAULT 'chat' CHECK (mode IN ('story','chat')),  -- the mode it was written in
    pinned      BOOLEAN NOT NULL DEFAULT 0 CHECK (pinned IN (0,1)),  -- sent whole even where its scene is summarized
    word_count  INTEGER,                 -- NULL where it could not be counted
    UNIQUE (story_id, id),               -- composite-FK target: same-story references only
    FOREIGN KEY (story_id, parent_id) REFERENCES messages(story_id, id),
    CHECK (parent_id IS NULL OR parent_id < id)
)"""

_V17_MESSAGES = """CREATE TABLE messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    story_id    INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    parent_id   INTEGER,
    role        TEXT NOT NULL CHECK (role IN ('user','assistant','tool')),
    kind        TEXT NOT NULL DEFAULT 'dialogue' CHECK (kind IN ('dialogue','narration','ooc','card','tool','chapter','draw')),
    speaker_id  INTEGER REFERENCES characters(id) ON DELETE SET NULL,  -- extracted automatically
    speaker     BLOB,                    -- extracted automatically; name-at-the-time snapshot
    body        BLOB NOT NULL,           -- exactly what was typed/generated
    template    BLOB,                    -- the template the turn was played with, filled at wire time
    provider    TEXT,                    -- who generated it: an engine, 'card', or a tool's name
    model       TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    attachments TEXT,                    -- the turn's pictures as a JSON list, see Attachment; NULL when none
    mode        TEXT NOT NULL DEFAULT 'chat' CHECK (mode IN ('story','chat')),  -- the mode it was written in
    pinned      BOOLEAN NOT NULL DEFAULT 0 CHECK (pinned IN (0,1)),  -- sent whole even where its scene is summarized
    word_count  INTEGER,                 -- NULL where it could not be counted
    UNIQUE (story_id, id),               -- composite-FK target: same-story references only
    FOREIGN KEY (story_id, parent_id) REFERENCES messages(story_id, id),
    CHECK (parent_id IS NULL OR parent_id < id)
)"""

_V17_ILLUSTRATIONS_INDEX = "CREATE INDEX idx_illustrations_story ON illustrations (story_id)"
_V17_SELECTED_SCENE_INDEX = "CREATE UNIQUE INDEX idx_illustrations_selected_scene ON illustrations (message_id) WHERE selected = 1"
_V17_SELECTED_PORTRAIT_INDEX = "CREATE UNIQUE INDEX idx_illustrations_selected_portrait ON illustrations (character_id) WHERE selected = 1"


def to_17(conn: sqlite3.Connection) -> None:
    _rewrite(conn, "messages", _V16_MESSAGES, _V17_MESSAGES)
    conn.execute(_V17_ILLUSTRATIONS)
    conn.execute(_V17_ILLUSTRATIONS_INDEX)
    conn.execute(_V17_SELECTED_SCENE_INDEX)
    conn.execute(_V17_SELECTED_PORTRAIT_INDEX)


def _rewrite(conn: sqlite3.Connection, table: str, expect: str, write: str) -> None:
    """One table's stored DDL replaced under `writable_schema`, refused
    unless it matches what the step expects — a hand-edited schema is
    never guessed at — the schema cookie bumped, so the connection
    rereads what it wrote."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()
    if row is None or _normalized(row[0]) != _normalized(expect):
        raise sqlite3.DatabaseError(f"{table} DDL is not what schema version 16 shipped")
    conn.execute("PRAGMA writable_schema = ON")
    # fmt: off
    conn.execute(
        "UPDATE sqlite_master SET sql = ? WHERE type = 'table' AND name = ?", (write, table)
    )
    # fmt: on
    (cookie,) = conn.execute("PRAGMA schema_version").fetchone()
    conn.execute(f"PRAGMA schema_version = {int(cookie) + 1}")
    conn.execute("PRAGMA writable_schema = OFF")


def _normalized(sql: str) -> str:
    """DDL with every whitespace run collapsed — the comparison shape for
    preconditions, so an indentation difference never refuses a database
    the step could migrate."""
    return re.sub(r"\s+", " ", sql).strip()

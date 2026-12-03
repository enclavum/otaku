"""Schema step 17: what a version-16 database becomes.

One table arrives, `illustrations`: a story's illustrations, each of
one subject — a message, a character's portrait or a place — what the
prompt job returned for it, what was sent to the engine and the picture,
the one selected what its subject shows; read by its story, with an
index, and one selected per message and per character, each held by an
index. Nothing that exists is rewritten, and no row is made: a story
played before has no picture until one is drawn.
"""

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

_V17_ILLUSTRATIONS_INDEX = "CREATE INDEX idx_illustrations_story ON illustrations (story_id)"
_V17_SELECTED_SCENE_INDEX = "CREATE UNIQUE INDEX idx_illustrations_selected_scene ON illustrations (message_id) WHERE selected = 1"
_V17_SELECTED_PORTRAIT_INDEX = "CREATE UNIQUE INDEX idx_illustrations_selected_portrait ON illustrations (character_id) WHERE selected = 1"


def to_17(conn: sqlite3.Connection) -> None:
    conn.execute(_V17_ILLUSTRATIONS)
    conn.execute(_V17_ILLUSTRATIONS_INDEX)
    conn.execute(_V17_SELECTED_SCENE_INDEX)
    conn.execute(_V17_SELECTED_PORTRAIT_INDEX)
